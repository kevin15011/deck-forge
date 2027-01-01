"""Real worktree integrations, with the same offline peers as publication."""
import json

import github
from ledger import rows


def exercise(case, f, w, tick, path, work, target):
    home = f.repo.parent
    upstream = home / "upstream"
    if not upstream.exists():
        f.git("clone", "-q", ".", upstream)
    (home / ".gitconfig").write_text("[user]\n name = Test\n email = test@example.org\n")
    hooks = f.repo / ".git/hooks"
    hook = hooks / "pre-merge-commit"
    hook.write_text('#!/bin/sh\nprintf 1 >> "$HOME/merges"\n')
    hook.chmod(0o755)
    conflict = case in ("conflict", "repeat", "edit", "secret", "extra", "no-progress", "parents")
    initial = f.git("rev-parse", "HEAD")

    def git(*args):
        return f.git(*args, cwd=path).decode().strip()

    def info():
        return github.ok(w.peer.call("work.inspect", workId=work))

    def advance(index):
        file = upstream / ("a" if conflict else "remote")
        file.write_text(f"upstream {index}")
        if case == "ignored":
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

    count = dict(bound=4, repeat=3).get(case, 1)
    for index in range(count):
        prior = git("rev-parse", "HEAD")
        turns = len(w.deck.data["turns"])
        base = advance(index)
        data = dict(check="SUCCESS", mergeState="DIRTY" if conflict else "BEHIND", strict=not conflict)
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
                (path / "a").write_text("ghp_" + "SYNTHETIC" * 4 if case == "secret" else f"resolved {index}")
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
        if case in ("clean", "move", "conflict"):
            (home / "checks").write_text(json.dumps(dict(check="SUCCESS")))
            tick()
            assert rows(f, "select settling_until from delivery")[0][0]
            w.change("update delivery set settling_until=1")
            tick()
            assert w.state() == [("ready", 0)] and rows(f, "select clean_updates from delivery") == [(0,)]
