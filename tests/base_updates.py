"""Real worktree integrations, with the same offline peers as publication."""
import json

import github
from ledger import rows
from rpc import Peer


def exercise(case, f, w, tick, path, work, target):
    home = f.repo.parent
    upstream = home / "upstream"
    if not upstream.exists():
        f.git("clone", "-q", ".", upstream)
    (home / ".gitconfig").write_text("[user]\n name = Test\n email = test@example.org\n")
    hooks = f.repo / ".git/hooks"
    hook = hooks / "pre-merge-commit"
    hook.write_text('#!/bin/sh\nprintf 1 >> "$HOME/merges"\n')
    if case in ("environment", "fallback"):
        tools = home / "user tools"
        tools.mkdir()
        tool = tools / "user-merge-check"
        tool.write_text("""#!/bin/sh
set -eu
test "$SSH_AUTH_SOCK" = "$HOME/ssh-agent"
test "$GNUPGHOME" = "$HOME/gpg"
test "$DBUS_SESSION_BUS_ADDRESS" = "unix:path=$HOME/bus"
test "$XDG_RUNTIME_DIR" = "$HOME/runtime"
test -z "${GH_TOKEN+x}${GITHUB_TOKEN+x}${DECK_FORGE_USER_PATH+x}"
printf 1 >> "$HOME/merges"
""")
        tool.chmod(0o755)
        hook.write_text("#!/bin/sh\nexec user-merge-check\n")
        launch_path = f.env["PATH"]
        user_path = f"{tools}:/usr/bin:/bin"
        if case == "fallback":
            launch_path, user_path = f"{tools}:{launch_path}", ""
        w.peer.close()
        w.peer = Peer(f, w.binary, host=w.deck.data["host"], env=dict(
            PATH=launch_path, DECK_FORGE_USER_PATH=user_path, SSH_AUTH_SOCK=f"{home}/ssh-agent",
            GNUPGHOME=f"{home}/gpg", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/bus",
            XDG_RUNTIME_DIR=f"{home}/runtime", GH_TOKEN="fixture", GITHUB_TOKEN="fixture"))
        w.peer.start()
    hook.chmod(0o755)
    conflict = case in ("ours", "conflict", "repeat", "edit", "secret", "extra", "no-progress", "parents")
    initial = f.git("rev-parse", "HEAD")

    def git(*args):
        return f.git(*args, cwd=path).decode().strip()

    def info():
        return github.ok(w.peer.call("work.inspect", workId=work))

    def advance(index):
        file = upstream / ("a" if conflict else "remote")
        file.write_text(f"upstream {index}")
        if case in ("ignored", "copied"):
            (upstream / "secret").write_text("target")
            f.git("add", "-f", "secret", cwd=upstream)
        if not conflict:
            protected = upstream / ".github/workflows/check.yml"
            protected.parent.mkdir(parents=True, exist_ok=True)
            protected.write_text("ghp_" + "SYNTHETIC" * 4)
        f.git("add", ".", cwd=upstream)
        f.git("commit", "-qm", "advance", cwd=upstream)
        f.git("fetch", "-q", str(upstream), "main:main", cwd=home / "origin")
        base = f.git("rev-parse", "HEAD", cwd=upstream).decode().strip()
        (home / "base").write_text(base)
        (home / "target.cached").unlink(missing_ok=True)
        return base

    def crash(marker):
        marker.touch()
        try:
            tick()
        except AssertionError:
            assert w.peer.p.wait(timeout=5) == -9
        else:
            raise AssertionError((marker, info()))
        marker.unlink()
        w.peer = w.connect()

    def stopped(reason):
        assert w.state() == [("attention", 0)], info()
        assert rows(f, "select reason from work_items")[0][0].startswith(reason), info()
        assert target.read_text().strip() == prior
        assert f.git("rev-parse", "HEAD") == initial

    if case == "copied":
        (path / "secret").unlink()  # Leave room for the target's tracked copy.
    if case == "ready":
        (home / "checks").write_text(json.dumps(dict(check="SUCCESS", strict=True)))
        tick()
        w.change("update delivery set settling_until=1")
        tick()
        assert w.state() == [("ready", 0)]
    count = dict(bound=4, repeat=3).get(case, 1)
    for index in range(count):
        prior = git("rev-parse", "HEAD")
        turns = len(w.deck.data["turns"])
        base = advance(index)
        data = dict(check="SUCCESS", mergeState="DIRTY" if conflict else "BEHIND", strict=not conflict)
        if case == "blocked":
            data.update(mergeState="BLOCKED", decision="REVIEW_REQUIRED")
        if case == "ruleset":
            # The outdated base is the only explanation for BLOCKED.
            data.update(mergeState="BLOCKED", strict=False, rules=[
                dict(id="R_checks", kind="REQUIRED_STATUS_CHECKS", parameters=dict(
                    requiredStatusChecks=[dict(context="build", integrationId=None)],
                    strictRequiredStatusChecksPolicy=True))])
        if case == "clean":
            (home / "checks").write_text(json.dumps(dict(data, strict=False)))
            tick()
            assert git("rev-parse", "HEAD") == prior and target.read_text().strip() == prior
            assert not rows(f, "select 1 from attempts where kind='git.merge'")
        (home / "checks").write_text(json.dumps(data))
        if case == "dirty":
            (path / "a").write_text("person")
            tick()
            stopped("dirty_checkout")
            assert (path / "a").read_text() == "person"
            return
        tick()  # fetch the missing target
        if case == "ready":
            assert w.state() == [("monitoring", 0)], info()
            assert rows(f, "select settling_until,evidence_digest from delivery") == [(None, "")]
        if case == "blocked":
            w.change("update delivery set settling_until=1 where settling_until is not null")
        if case == "ignored":
            assert (path / "secret").read_text() == "ignored"
            tick()
            assert (path / "secret").read_text() == "ignored", "ignored work overwritten"
            return stopped("dirty_checkout")
        if case == "crash":
            crash(f.repo / ".git/before-merge")
            tick()  # settle an absent effect
            assert git("rev-parse", "HEAD") == prior
        if case in ("crash", "conflict", "edit"):
            crash(f.repo / ".git/before-git.merge")
            if case == "edit":
                (path / "a").write_text("person")
            tick()
        else:
            tick()
        if case == "edit":
            stopped("dirty_checkout")
            assert git("rev-parse", "MERGE_HEAD") == base
            assert (path / "a").read_text() == "person" and len(w.deck.data["turns"]) == turns
            return
        if case == "bound" and index == 3:
            stopped("base_update_limit")
            assert (home / "merges").read_text() == "111"
            return
        if case == "repeat" and index == 2:
            stopped("no_progress")
            assert info()["pr"]["correctionCount"] == 2 and len(w.deck.data["turns"]) == turns
            return
        if conflict:
            assert w.state() == [("fix_queued", 0)], info()
            assert git("rev-parse", "MERGE_HEAD") == base
            if case == "conflict":
                assert w.step(lose="session.send") is None
                assert rows(f, "select corrections from delivery") == [(0,)]
            tick()
            assert w.state() == [("fixing", 1)], info()
            assert info()["pr"]["detail"] == "resolving_conflicts"
            assert len(w.deck.data["sessions"]) == 1
            if case != "no-progress":
                (path / "a").write_text("ghp_" + "SYNTHETIC" * 4 if case == "secret" else "change" if case == "ours" else f"resolved {index}")
                git("commit", "-qam", "fix: resolve")
                if case == "extra":
                    git("commit", "--allow-empty", "-qm", "extra")
                if case == "parents":
                    wrong = git("commit-tree", "HEAD^{tree}", "-p", base, "-p", prior, "-m", "reversed")
                    git("update-ref", "HEAD", wrong)
            w.deck.data.update(phase="completed", stopped=True)
            tick()
            if case == "no-progress":
                return stopped("no_progress")
        assert w.state() == [("publishing", 0)], info()
        if case == "move":
            advance(2)
            tick()  # publication fetches the newer target before checking ancestry
        if case == "foreign":
            target.write_text(base + "\n")
            prior = base
        if case == "crash":
            crash(f.repo / ".git/before-git.push")
        tick()
        if case in ("parents", "extra", "secret", "foreign"):
            return stopped(dict(secret="secret_detected", foreign="remote_head_changed").get(case, "merge_commit"))
        assert target.read_text().strip() == git("rev-parse", "HEAD") != prior, info()
        assert git("show", "-s", "--format=%P") == f"{prior} {base}"
        assert len(w.deck.data["turns"]) == turns + int(conflict)
        assert f.git("rev-parse", "HEAD") == initial
        assert (home / "pushes").read_text() == "1" * (index + 2)
        assert rows(f, "select corrections,clean_updates,evidence_digest,settling_until from delivery") == [
            (index + 1 if conflict else 0, 0 if conflict else index + 1, "", None)]
        if not conflict:
            assert (home / "merges").read_text() == "1" * (index + 1)
        if case == "blocked":
            # A stale BEHIND remains a blocker after Git confirms the merge.
            (home / "checks").write_text(json.dumps(dict(data, mergeState="BEHIND")))
            tick()
            assert w.state() == [("monitoring", 0)] and info()["pr"]["detail"] == "updating_branch"
            assert (home / "merges").read_text() == "1" and (home / "pushes").read_text() == "11"
        if case in ("clean", "move", "conflict", "blocked"):
            (home / "checks").write_text(json.dumps(data if case == "blocked" else dict(check="SUCCESS")))
            tick()
            assert rows(f, "select settling_until from delivery")[0][0]
            w.change("update delivery set settling_until=1")
            tick()
            assert w.state() == [("ready", 0)] and rows(f, "select clean_updates from delivery") == [(0,)]
