"""Offline publication through the instrumented RPC driver and a bare remote."""
import concurrent.futures
import json
from pathlib import Path
import sys

import cli
import github
from ledger import rows
from workflow import Workflow, manual, claimed


def restart(f):
    w = claimed(f)
    tree, = f.cli("list")
    path = Path(tree["path"])
    (path / "a").write_text("preserve")
    f.git("commit", "-qam", "feat: first attempt", cwd=path)
    head = f.git("rev-parse", "HEAD", cwd=path)
    w.deck.data.update(phase="cancelled", stopped=True)
    w.step()
    assert rows(f, "select claim_state from issues") == [("released",)]
    old = rows(f, "select * from attempts order by operation_key")
    assert github.ok(github.scan(w.peer, "unchanged"))["queued"] == 0
    w.mode.write_text("reapprove")
    result = github.ok(github.scan(w.peer, "reapproved"))
    assert result["queued"] == 1, result
    w.step()
    assert len(w.decided) == 2 and w.decided[0]["workId"] != w.decided[1]["workId"]
    assert w.decided[0]["decisionId"] != w.decided[1]["decisionId"]
    for _ in range(5):
        w.step()
        if len(f.cli("list")) == 2:
            break
    second, = [t for t in f.cli("list") if t["id"] != tree["id"]]
    assert second["branch"] != tree["branch"] and second["path"] != tree["path"]
    for _ in range(4):
        if len(w.deck.data["turns"]) == 2:
            break
        w.step()
    assert w.deck.data["sessions"] == [tree["id"], second["id"]]
    next_path = Path(second["path"])
    (next_path / "a").write_text("new implementation")
    f.git("commit", "-qam", "feat: second attempt", cwd=next_path)
    new_head = f.git("rev-parse", "HEAD", cwd=next_path).decode().strip()
    w.deck.data.update(phase="completed", stopped=True)
    for _ in range(3):
        w.step()
    assert w.state() == [("detached", 0), ("monitoring", 0)], rows(f, "select state,reason from work_items")
    pr, = json.loads((f.repo.parent / "pr").read_text())
    assert pr["headRefName"] == tree["branch"] and pr["headRefOid"] == new_head
    assert not (f.repo.parent / "origin/refs/heads" / second["branch"]).exists()
    assert f.git("rev-parse", tree["branch"]) == head == f.git("rev-parse", "HEAD", cwd=path)
    assert rows(f, "select * from attempts where work_id='%s' order by operation_key" % tree["id"]) == old
    w.peer.close()


def reservation(f, case):
    w = claimed(f)
    home = f.repo.parent
    ref = home / "origin/refs/heads/deck/issue-1-forge"
    base = ref.read_text().strip()
    assert rows(f, "select claim_base,published_oid from issues join delivery using(work_id)") == [(base, "")]
    tree, = f.cli("list")
    path = Path(tree["path"])
    (path / "a").write_text("change")
    if case == "workflow":
        workflow = path / ".github/workflows/test.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("name: test")
        f.git("add", str(workflow), cwd=path)
    f.git("commit", "-qam", "feat: implement", cwd=path)
    head = f.git("rev-parse", "HEAD", cwd=path).decode().strip()
    w.deck.data.update(phase="cancelled" if case == "cancel" else "completed", stopped=True)
    w.step()
    if case == "hook":
        hook = f.repo / ".git/hooks/pre-push"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        w.step()
        info = github.ok(w.peer.call("work.inspect", workId=tree["id"]))
        assert info["reason"] == "hook_required", info
        f.git("fetch", "-q", str(path), f"HEAD:refs/heads/{tree['branch']}", cwd=home / "origin")
        w.step(op="work.resume", workId=tree["id"], expectedState="attention", observedDigest=info["observedDigest"])
    if case == "push-crash":
        kill = home / "kill"
        kill.write_text("push-effect")
        try:
            w.step()
        except AssertionError:
            assert w.peer.p.wait(timeout=5) == -9
        else:
            raise AssertionError("push did not run")
        kill.unlink()
        w.peer = w.connect()
        assert rows(f, "select published_oid from delivery") == [("",)]
    if case == "foreign":
        foreign = f.git("commit-tree", "HEAD^{tree}", "-p", base, "-m", "human", cwd=home / "origin").decode().strip()
        ref.write_text(foreign + "\n")
    elif case == "reassigned":
        w.mode.write_text("withdraw")
    for _ in range(4):
        w.change("update workflow set due=0")
        w.step()
    if case == "hook":
        assert w.state() == [("monitoring", 0)], rows(f, "select state,reason from work_items")
        assert not (home / "pushes").exists() and ref.read_text().strip() == head
        return w.peer.close()
    if case == "mention":
        w.mode.write_text("mention")
        w.change("update workflow set due=0")
        w.step()
        assert rows(f, "select reason from work_items") == [("review_mention",)]
        mark = home / "shared/started"
        original = mark.read_text()
        mark.write_text("E_foreign")
        github.error(w.peer.call("issue.approve", key="foreign", issueId="I_1", number=1, expectedRevision=2), "STALE")
        mark.write_text(original)
        github.ok(w.peer.call("issue.approve", key="own", issueId="I_1", number=1, expectedRevision=2))
        assert w.state() == [("monitoring", 0)]
        return w.peer.close()
    if case == "target":
        config = github.ok(w.peer.call("config.get"))["config"]
        for rev, name in [(2, "release"), (4, "main")]:
            github.ok(w.peer.call("config.set", key="config-"+name, expectedRevision=rev, config=dict(config, target=name)))
            github.ok(w.peer.call("enabled.set", key="enable-"+name, expectedRevision=rev+1, enabled=True))
            w.change("update workflow set due=0")
            w.step()
            info = github.ok(w.peer.call("work.inspect", workId=tree["id"]))
            assert w.state() == [("attention", 0)] and info["reason"] == "production_changed", info
        args = dict(workId=tree["id"], expectedState="attention", observedDigest=info["observedDigest"])
        github.error(w.peer.call("work.resume", key="stale", expectedRevision=6, **args), "STALE")
        args["observedDigest"] = github.ok(w.peer.call("work.inspect", workId=tree["id"]))["observedDigest"]
        w.step(op="work.resume", **args)
        w.step()
        assert w.state() == [("monitoring", 0)]
        assert ref.read_text().strip() == head and (home / "shared/started").exists()
        return w.peer.close()
    started = home / "shared/started"
    if case in ("cancel", "reassigned", "foreign"):
        assert not (home / "pushes").exists() and not (home / "pr").exists()
        if case == "foreign":
            assert ref.read_text().strip() == foreign
        else:
            assert not ref.exists() and not started.exists(), w.state()
    else:
        assert ref.read_text().strip() == head and started.exists(), w.state()
        assert (home / "pushes").read_text() == "1"
        assert w.state() == [("monitoring", 0)] and not w.pending()["items"], (w.state(), rows(f, "select reason from work_items"), rows(f, "select kind,outcome from attempts"))
        assert rows(f, "select published_oid,pr_id from delivery") == [(head, "PR_1")]
        assert json.loads(rows(f, "select expected from attempts where kind='git.push'")[0][0])["prior"] == base
        if case in ("workflow", "base"):
            from readiness import exercise_pr
            w.raw = True

            def tick():
                w.change("update workflow set due=0")
                return w.step()

            exercise_pr("evidence-review" if case == "workflow" else "evidence-base-clean", f, w, tick, None, path, tree["id"], ref)
            return w.peer.close()
        if case == "published-cancel":
            # The validation gate is closed. Model an already admitted correction.
            w.change("update work_items set state='fixing',previous='monitoring',reserved=1")
            w.change("update workflow set stopped=0")
            w.deck.data.update(phase="cancelled", stopped=True)
        elif case in ("published-loss", "push-crash"):
            w.mode.write_text("withdraw")
        else:
            pr = json.loads((home / "pr").read_text())
            pr[0]["state"] = case.upper()
            (home / "pr").write_text(json.dumps(pr))
        for _ in range(2):
            w.change("update workflow set due=0")
            w.step()
        assert not started.exists() and ref.read_text().strip() == head
        assert w.state() == [(case if case in ("closed", "merged") else "detached", 0)]
    w.peer.close()


def run_case(f, case):
    if case == "restart":
        return restart(f)
    if case.startswith("claim-"):
        return reservation(f, case[6:])
    home = f.repo.parent
    upstream = home / "upstream"
    f.git("clone", "-q", ".", upstream)
    (upstream / "remote").touch()
    f.git("add", "remote", cwd=upstream)
    if case in ("submodule", "gitlink"):
        oid = f.git("rev-parse", "HEAD").decode().strip()
        f.git("update-index", "--add", "--cacheinfo", f"160000,{oid},vendor", cwd=upstream)
    f.git("commit", "-qm", "remote", cwd=upstream)
    base = f.git("rev-parse", "HEAD", cwd=upstream).decode().strip()
    (home / "base").write_text(base)
    f.git("clone", "-q", "--bare", str(upstream), home / "origin")
    f.git("update-ref", "refs/remotes/origin/main", "main")
    fetch = f.repo / ".git/FETCH_HEAD"
    fetch.write_text("unchanged")
    refs = f.git("show-ref")
    (f.repo / "secret").write_text("ignored")
    if case == "typed":
        (home / "typed").touch()
        w = Workflow(f, mode="recreated", scan=False, manualPublication=True, copy=True)
        github.ok(w.peer.call("work.create", **manual))
        assert not github.ok(w.peer.call("config.get"))["enabled"]
    else:
        w = Workflow(f, copy=True)
    if case == "evidence-lower":
        w.deck.data["revision"] = 2
    w.step()
    w.step()
    w.raw = True

    def tick():
        w.change("update workflow set due=0")
        return w.step()

    def update_pr(**fields):
        saved = home / "pr"
        items = json.loads(saved.read_text())
        items[0].update(fields)
        saved.write_text(json.dumps(items))

    def advance_target():
        f.git("commit", "--allow-empty", "-qm", "advance", cwd=upstream)
        f.git("fetch", "-q", str(upstream), "main:main", cwd=home / "origin")
        (home / "base").write_text(f.git("rev-parse", "HEAD", cwd=upstream).decode().strip())
        (home / "target.cached").unlink(missing_ok=True)

    def crash(stage):
        kind = {"fetch-save": "git.fetch", "push-save": "git.push", "pr-save": "github.pr.create"}.get(stage)
        marker = f.repo / ".git" / ("before-" + kind) if kind else home / "kill"
        marker.write_text(stage)
        try:
            w.step()
        except AssertionError:
            assert w.peer.p.wait(timeout=5) == -9
        else:
            raise AssertionError(stage)
        marker.unlink()
        w.peer = w.connect()

    if case.startswith("fetch"):
        crash(case)
    else:
        w.step()
    assert f.git("show-ref") == refs and fetch.read_text() == "unchanged"
    for _ in range(4):
        if w.deck.data["turns"]:
            break
        w.change("update workflow set due=0")
        w.step()
    tree, = f.cli("list")
    path = Path(tree["path"])
    assert tree["head"] == base and (path / "remote").exists(), tree
    assert w.state() == [("working", 1)], w.state()
    work = tree["id"]
    branch = tree["branch"]
    target = home / "origin/refs/heads" / branch
    if case == "gitlink":
        f.git("update-index", "--cacheinfo", f"160000,{base},vendor", cwd=path)
    if case in ("token", "copy", "protected", "binary", "both"):
        name = dict(copy="secret", protected=".github/workflows/x.yml").get(case, "x")
        file = path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        token = b"ghp_" + b"SYNTHETIC" * 4
        file.write_bytes(dict(token=token, both=token, binary=b"\x00").get(case, b"test"))
        f.git("add", "-f", name, cwd=path)
        f.git("commit", "-qm", "feat: intermediate", cwd=path)
        file.unlink()
        f.git("add", "-u", cwd=path)
    if case not in ("empty", "none"):
        (path / "a").write_text("change")
        f.git("add", "a", cwd=path)
    if case not in ("dirty", "none"):
        # Manual work may mention an issue or a color. Only closing references are refused.
        subject = dict(title="feat: [parser] <T> & @team", typed="feat: use #333 (#12)").get(case, "feat: change")
        f.git("commit", "--allow-empty", "-qm", subject, cwd=path)
    if case == "mixed":
        (path / "other").touch()
    head = f.git("rev-parse", "HEAD", cwd=path).decode().strip()
    w.deck.data.update(phase="completed", stopped=True)
    w.step()
    configs = dict(helper=("credential.helper", "!false"), rewrite=("url.file:///tmp/.insteadOf", "https:"),
                   extra=("remote.origin.pushurl", "https://github.com/other/name"),
                   wrong=("remote.origin.url", "git@github.com:other/name"))
    if case in configs:
        f.git("config", *configs[case])
    if case == "inert":
        for key, value in (("remote.origin.gh-resolved", "base"), ("gpg.program", "/bin/false"),
                           ("push.gpgSign", "true"), ("push.followTags", "true"), ("fetch.prune", "true"),
                           ("submodule.sample.active", "true")):
            f.git("config", key, value)
    if case == "denied":
        deny = home / "origin/hooks/pre-receive"
        deny.write_text("#!/bin/sh\nexit 1\n")
        deny.chmod(0o700)
        (home / "disconnected").touch()
    if case == "global":
        directory = home / "global hooks"
        directory.mkdir()
        f.git("config", "--global", "core.hooksPath", str(directory))
        hook = directory / "pre-push"
        hook.write_text("#!/bin/sh\ntouch ran\nexit 1\n")
        hook.chmod(0o700)
    if case in ("hook", "skip", "manual", "both"):
        hook = f.repo / ".git/hooks/pre-push"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
    revision = 2
    if case in ("material", "compatible", "skip"):
        config = github.ok(w.peer.call("config.get"))["config"]
        config.update(dict(material=dict(profileRevision=2), compatible=dict(intervalMinutes=45,
                      templates=dict(prTitle="Issue {number}")), skip=dict(skipPushHooks=True))[case])
        github.ok(w.peer.call("config.set", key="change", expectedRevision=2, config=config))
        github.ok(w.peer.call("enabled.set", key="on", expectedRevision=3, enabled=True))
        revision = 4
    if case == "newer":
        w.deck.data["last"] = "user"
    if case == "unauthorized":
        w.mode.write_text("closed")
        w.step()
        assert w.state() == [("detached", 0)] and not target.exists()
        return w.peer.close()
    if case == "issue":
        w.mode.write_text("edited")
    if case == "race":
        (home / "race").touch()

    def pause():
        github.ok(w.peer.call("enabled.set", key="off", expectedRevision=2, enabled=False))
        assert "nextWakeAt" not in w.step() and not (home / "pr").exists()
        github.ok(w.peer.call("enabled.set", key="on", expectedRevision=3, enabled=True))

    if case == "off":
        pause()
        assert not target.exists()
    if case.startswith("push"):
        crash(case)
        w.step()
    elif case != "none":
        w.step()
    if case == "denied":
        assert w.state() == [("publishing", 0)] and not (home / "pushes").exists()
        (home / "disconnected").unlink()
        for _ in range(2):
            tick()
            assert w.state() == [("publishing", 0)]
        for _ in range(2):
            tick()
        assert w.state() == [("attention", 0)] and (home / "pushes").read_text() == "111"
        assert github.ok(w.peer.call("work.inspect", workId=work))["reason"] == "push_rejected"
        return w.peer.close()
    if case in (*configs, "newer", "global", "gitlink", "both", "race", "mixed", "dirty", "none", "empty", "token", "protected", "binary",
                "copy", "hook", "manual", "material", "issue"):
        assert w.state() == [("attention", 0)], (case, w.state(), rows(f, "select reason from work_items"))
        assert (target.read_text().strip() == base if case == "race" else not target.exists())
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert not (path / "ran").exists() and not (f.repo / ".git/ran").exists()
        reason = dict(gitlink="unsupported_mode", both="secret_detected", token="secret_detected",
                      binary="unsupported_content", copy="copied_file",
                      protected="protected_path", hook="hook_required", race="remote_head_changed",
                      mixed="dirty_checkout", dirty="dirty_checkout", empty="empty_diff").get("hook" if case == "global" else case)
        if reason:
            assert reason in info["reason"], info
        assert b"SYNTHETIC_VALUE" not in w.db.read_bytes()
        if case in ("token", "both"):
            for db in f.state.glob("forge.db*"):
                assert token not in db.read_bytes()
        if case == "race":
            (home / "race").unlink()
            target.unlink()
        if case == "token":
            advance_target()
        if case == "both":
            w.step(op="work.resume", workId=work, expectedState="attention", observedDigest=info["observedDigest"])
            tick()
            info = github.ok(w.peer.call("work.inspect", workId=work))
            assert info["reason"] == "hook_required"
        if case in ("manual", "both"):
            github.error(w.peer.call("work.resume", key="no-manual-push", workId=work,
                         expectedState="attention", expectedRevision=revision,
                         observedDigest=info["observedDigest"]), "APPROVAL_REQUIRED")
            f.git("fetch", "-q", str(path), f"HEAD:refs/heads/{branch}", cwd=home / "origin")
        if case in ("material", "issue", "token", "manual", "both", "race"):
            args = dict(workId=work, expectedState="attention", expectedRevision=revision,
                        observedDigest=info["observedDigest"])
            if case == "issue":
                w.mode.write_text("ok")
                github.error(w.peer.call("work.resume", key="stale", **args), "STALE")
                fresh = github.ok(w.peer.call("work.inspect", workId=work))["observedDigest"]
                assert fresh != args["observedDigest"]
                args["observedDigest"] = fresh
            w.step(op="work.resume", **args)
            w.step()
        else:
            return w.peer.close()
    if case == "between":
        pause()
    for _ in range(3):
        if target.exists() and rows(f, "select published_oid from delivery") == [(head,)]:
            break
        w.change("update workflow set due=0")
        w.step()
    assert target.read_text().strip() == head, case
    if case.startswith("pr-"):
        crash(case)
        if case == "pr-late":
            (home / "pr").rename(home / "delayed")
        if case == "pr-save":
            body = json.loads((home / "pr").read_text())[0]["body"]
            update_pr(body=f"Bot summary\r\n{body}\r\nBot footer")
    else:
        w.step()
    for _ in range(4):
        if w.state() != [("publishing", 0)]:
            break
        w.change("update workflow set due=0")
        w.step()
    if case == "pr-late":
        (home / "delayed").rename(home / "pr")
        update_pr(body="Marker removed")
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert info["reason"] == "pr_outcome_unknown"
        github.error(w.peer.call("work.resume", key="late", workId=work, expectedState="attention",
                     expectedRevision=2, observedDigest=info["observedDigest"]), "STALE")
    if case in ("pr-late", "pr-foreign", "pr-duplicate", "pr-unmarked", "pr-drift", "pr-intent"):
        assert w.state() == [("attention", 0)], (case, w.state())
        if case == "pr-intent":
            info = github.ok(w.peer.call("work.inspect", workId=work))
            assert info["reason"] == "pr_outcome_unknown"
            w.step(op="work.resume", workId=work, expectedState="attention", expectedRevision=2,
                   observedDigest=info["observedDigest"])
            w.step()
        else:
            assert (home / "creates").read_text() == "1"
            plan = github.ok(w.peer.call("cleanup.plan", workId=work))
            github.ok(w.peer.call("cleanup.apply", key="foreign", planId=plan["planId"],
                                  observedDigest=plan["observedDigest"], confirmation=plan["risks"][0]["discard"]))
            assert not path.exists() and (home / "creates").read_text() == "1"
            return w.peer.close()
    assert (home / "creates").read_text() == "1"
    if case in ("manual", "both"):
        assert not (home / "pushes").exists()
    else:
        assert (home / "pushes").read_text() == ("11" if case == "race" else "1")
    if case == "title":
        title = json.loads((home / "input").read_text())["title"]
        assert title.startswith("feat: [parser] <T> & ") and "@team" not in title and "team" in title
    if case == "compatible":
        assert json.loads((home / "input").read_text())["title"] == "Issue 1"
    if case == "typed":
        payload = json.loads((home / "input").read_text())
        assert "<!-- deck-forge:v1:" in payload["body"]
        assert "Closes" not in payload["body"] and "Refs #" not in payload["body"]
        assert not github.ok(w.peer.call("config.get"))["enabled"]
        case = "evidence-fix"
    if case.startswith("evidence"):
        from readiness import exercise_pr
        exercise_pr(case, f, w, tick, update_pr, path, work, target)
        return w.peer.close()
    if case not in ("pr-closed", "pr-merged"):
        assert w.state() == [("monitoring", 0)], (case, w.state(), rows(f, "select reason from work_items"))
        w.change("update workflow set due=0")
        assert w.step()["nextWakeAt"] and w.state() == [("monitoring", 0)]
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert info["pr"]["id"] == info["worktree"]["pr"] == "PR_1"
        if case == "material":
            w.mode.write_text("edited")
            tick()
            info = github.ok(w.peer.call("work.inspect", workId=work))
            assert info["reason"] == "production_changed"
            w.step(op="work.resume", workId=work, expectedState="attention", observedDigest=info["observedDigest"])
            advance_target()
            tick()
            assert w.state() == [("monitoring", 0)]
        if case == "pr-open":
            update_pr(body="Bot summary")
            tick()
            assert w.state() == [("monitoring", 0)]
            w.mode.write_text("mention")
            w.change("update workflow set due=0")
            w.step()
            assert w.state() == [("attention", 0)]
            github.ok(w.peer.call("issue.approve", key="mention", issueId="I_1", number=1, expectedRevision=2))
            assert w.state() == [("monitoring", 0)]
        if case == "between":
            update_pr(headRefOid="a"*40, baseRefName="release")
            tick()
            info = github.ok(w.peer.call("work.inspect", workId=work))
            assert w.state() == [("attention", 0)] and info["pr"]["headOid"] == "a"*40
            assert info["reason"] == "remote_head_changed"
            assert info["pr"]["target"] == "release" and (home / "pushes").read_text() == "1"
            w.mode.write_text("mention")
            tick()
            assert w.state() == [("attention", 0)]
            update_pr(state="CLOSED")
        elif case == "off":
            w.mode.write_text("closed")
            tick()
            assert w.state() == [("detached", 0)]
            github.error(w.peer.call("cleanup.plan", workId=work), "UNSAFE")
            update_pr(state="MERGED", headRefOid="a"*40)
        elif case == "normal":
            update_pr(state="MERGED", headRefOid="a"*40)
            tick()
        else:
            return w.peer.close()
    if case not in ("off", "between"):
        assert w.state() == [("closed" if case == "pr-closed" else "merged", 0)]
    plan = github.ok(w.peer.call("cleanup.plan", workId=work))
    if case == "between":
        update_pr(headRefOid="b"*40)
        github.error(w.peer.call("cleanup.apply", key="moved", planId=plan["planId"],
                     observedDigest=plan["observedDigest"], confirmation=plan["risks"][0]["discard"]), "UNSAFE")
        plan = github.ok(w.peer.call("cleanup.plan", workId=work))
    if case == "off":
        update_pr(state="OPEN")
        github.error(w.peer.call("cleanup.apply", key="reopened", planId=plan["planId"],
                     observedDigest=plan["observedDigest"], confirmation=plan["risks"][0]["discard"]), "UNSAFE")
        assert path.exists()
        update_pr(state="MERGED")
    github.ok(w.peer.call("cleanup.apply", key="clean", planId=plan["planId"], observedDigest=plan["observedDigest"],
                          confirmation=plan["risks"][0]["discard"] if plan["risks"] else ""))
    assert w.state() == [("cleaned", 0)] and f.git("rev-parse", branch).decode().strip() == head
    w.peer.close()


def exercise(case):
    def check(f):
        run_case(f, case)
    check.__name__ = case
    cli.run(check)


if __name__ == "__main__":
    cases = "evidence-unstable evidence-public-current-review claim-mention claim-target claim-hook claim-base restart claim-cancel claim-foreign claim-reassigned claim-merged claim-push-crash claim-closed claim-published-loss claim-published-cancel typed evidence-public-ask evidence-public-review-denied evidence-public-resolve-denied evidence-public-again evidence-public-resolved evidence-public-stranger evidence-public-http evidence-public-graphql evidence-public-partial evidence-public-server evidence-public-text evidence-public-running evidence-public-retry-denied evidence-public-new evidence-public-user evidence-public-discussion evidence-public-fix evidence-public-untrusted evidence-public evidence-public-retry evidence-public-edit evidence-public-unknown evidence-public-plain evidence-trust evidence-merge-only evidence-threads evidence-annotations evidence evidence-revoke evidence-no-fix evidence-long evidence-limit evidence-count evidence-ci evidence-duplicate evidence-tied evidence-reject evidence-close evidence-required evidence-policy evidence-input evidence-replay evidence-drift evidence-crash evidence-settled evidence-host evidence-decision evidence-lower evidence-fix evidence-user evidence-head evidence-free claim-workflow evidence-repeat evidence-steps evidence-objection evidence-budget normal submodule gitlink title both global inert denied pr-drift pr-late newer unauthorized manual dirty mixed none empty token copy binary protected helper rewrite extra wrong hook skip race off between compatible material issue fetch-intent fetch-effect fetch-save push-intent push-effect push-save pr-save pr-intent pr-open pr-closed pr-merged pr-duplicate pr-foreign pr-unmarked"
    cases += "".join(f" evidence-base-{case}" for case in (
        "ours", "ready", "copied", "blocked", "ruleset", "environment", "fallback", "conflict", "crash", "repeat", "move", "bound", "parents", "extra", "dirty", "ignored", "foreign", "secret", "edit", "no-progress"))
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(exercise, sys.argv[1:] or cases.split()))
