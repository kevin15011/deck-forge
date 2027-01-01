import json
from pathlib import Path
from ledger import rows
import github


def exercise_pr(case, f, w, tick, update_pr, path, work, target):
    home = f.repo.parent
    responder = home / "respond"
    script = responder.read_text()
    fixture = Path(__file__).with_name("validation_fixture.py").read_text()
    responder.write_text(script.replace("print(json.dumps(response))", fixture + "\nprint(json.dumps(response))"))

    def observe(expected, **data):
        (home / "checks").write_text(json.dumps(data))
        pending = w.pending()["items"]
        if expected == "fix_queued" and pending:
            w.decide(w.instructions(pending[0]))
            result = {"actions": []}
        else:
            result = tick()
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert w.state() == [(expected, int(expected == "fixing"))], (data, w.state(), info)
        return result["actions"], info["pr"]

    failure = dict(check="FAILURE", text="assertion failed")
    if case == "evidence-revoke":
        observe("ready", check="SUCCESS")
        observe("monitoring", check="SUCCESS", mode="partial")
        lag = dict(check="SUCCESS", baseRefOid=(home / "base").read_text())
        observe("ready", **lag)
        observe("ready", **lag)
        (home / "base").write_text("b"*40)
        observe("monitoring", **lag)
        _, info = observe("ready", **lag)
        assert info["targetOid"] == "b"*40
        observe("ready", check="SUCCESS", baseRefOid="d"*40)
        observe("ready", check="SUCCESS", baseRefOid="d"*40)
        observe("ready", check="SUCCESS")
        _, info = observe("monitoring", **lag, mergeState="BEHIND", strict=True)
        assert info["detail"] == "branch_behind"
        observe("ready", **lag, mergeState="BEHIND", strict=False)
        # A third failed local diff read must settle in attention.
        w.change("update workflow set git_reads=2")
        observe("attention", **failure)
        return
    if case == "evidence-duplicate":
        observe("ready", check="SUCCESS", other="SUCCESS", duplicate=True)
        observe("monitoring", check="SUCCESS", other="PENDING", duplicate=True)
        _, info = observe("monitoring", check="SUCCESS", other="FAILURE", duplicate=True, text="failed")
        assert info["failedChecks"] == 1 and not info["pendingChecks"]
        observe("fix_queued", check="SUCCESS", other="FAILURE", duplicate=True, text="failed")
        observe("monitoring", mode="missing", **failure)
        assert len(w.deck.data["turns"]) == 1
        calls = len(w.decided)
        secret = "ghp_" + "SYNTHETIC"*4
        observe("attention", check="FAILURE", text="a"*2000 + " " + secret)
        assert len(w.decided) == calls
        assert all(secret.encode() not in p.read_bytes() for p in f.state.glob("forge.db*"))
        return
    if case == "evidence-input":
        observe("monitoring", **failure)
        before = w.pending()
        item, = before["items"]
        args = w.instructions(item)
        observe("monitoring", extra=True, **failure)
        assert w.pending()["fingerprint"] == before["fingerprint"]
        observe("monitoring", mergeState="BEHIND", **failure)
        assert not w.pending()["items"]
        observe("monitoring", **failure)
        assert w.pending()["fingerprint"] == before["fingerprint"]
        github.error(w.peer.call("work.decide", **dict(args, evidenceIds=["invented"])), "INVALID")
        github.error(w.peer.call("work.decide", **dict(args, likelyPaths=["outside"])), "INVALID")
        github.error(w.peer.call("work.decide", **dict(args, instructions=["git push"])), "INVALID")
        observe("monitoring", check="FAILURE", text="different")
        github.error(w.peer.call("work.decide", **args), "STALE")
        changed, = w.pending()["items"]
        reason = dict(workId=work, decisionId=changed["decisionId"], reason="pending results")
        github.error(w.peer.call("work.decide", action="no_fix", **reason), "INVALID")
        w.decide(dict(action="wait", **reason))
        observe("monitoring", check="FAILURE", text="different", extra=True)
        assert not w.pending()["items"]
        observe("monitoring", **failure)
        assert w.pending()["items"][0]["decisionId"] != args["decisionId"]
        return
    if case == "evidence-ci":
        calls = len(w.decided)
        for _ in range(2):
            observe("monitoring", other="PENDING", **failure)
        assert len(w.decided) == calls
        w.change("update delivery set review_due=1000000")
        observe("monitoring", other="PENDING", **failure)
        observe("fix_queued", other="PENDING", **failure)
        observe("monitoring", other="SUCCESS", **failure)
        observe("fix_queued", other="SUCCESS", **failure)
        assert len(w.decided) == calls+1
        return
    if case == "evidence-no-fix":
        review = dict(check="SUCCESS", review="COMMENTED", body="optional suggestion")
        observe("monitoring", **review)
        item, = w.pending()["items"]
        w.decide(dict(workId=work, decisionId=item["decisionId"], action="no_fix", reason="optional change"))
        observe("ready", **review)
        observe("attention", human=True, **review)
        assert len(w.deck.data["turns"]) == 1
        return
    if case == "evidence-long":
        prefix = "a"*1023 + "é"
        review = dict(check="SUCCESS", review="COMMENTED", body=prefix+"first")
        observe("monitoring", **review)
        observe("fix_queued", **review)
        item, = w.deck.feedback
        assert item["truncated"] and item["excerpt"] == "a"*1023
        review["body"] = prefix+"second"
        observe("monitoring", **review)
        observe("monitoring", **review)
        pending, = w.pending()["items"]
        args = w.instructions(pending)
        github.error(w.peer.call("work.decide", workId=work, decisionId=args["decisionId"],
                                 action="no_fix", reason="not actionable"), "INVALID")
        assert item["fullDigest"] != w.deck.feedback[0]["fullDigest"]
        return
    if case in ("evidence-limit", "evidence-count"):
        size, count = (1021, 17) if case == "evidence-limit" else (1, 33)
        tied = [("COMMENTED", "a"*size+str(i)) for i in range(count)]
        _, info = observe("attention", check="SUCCESS", review="APPROVED", tied=tied)
        assert info["detail"] == "feedback_limit"
        return
    if case == "evidence-tied":
        review = dict(check="SUCCESS", review="COMMENTED", body="first",
                      tied=[("CHANGES_REQUESTED", "second"), ("APPROVED", "")])
        _, info = observe("monitoring", **review)
        assert "pendingReviewers" not in info
        observe("fix_queued", **review)
        assert {item["excerpt"] for item in w.deck.feedback} == {"first", "second"}
        return
    if case == "evidence-reject":
        failure = dict(check="FAILURE", notes=[("WARNING", "deprecated"), *[("FAILURE", "assertion failed"+"!"*1024)]*2])
        observe("monitoring", **failure)
        observe("fix_queued", **failure)
        item, = w.deck.feedback
        assert item["truncated"] and "assertion failed" in item["excerpt"] and "deprecated" not in item["excerpt"]
        for reason in ("BUSY", "RATE_LIMITED"):
            w.deck.data["reject"] = {"session.send": reason}
            _, info = observe("fix_queued", **failure)
            assert info["correctionCount"] == 0 and len(w.deck.data["turns"]) == 1
            assert not rows(f, "select 1 from attempts where outcome='unknown'")
        w.deck.data["reject"] = {}
        _, info = observe("fixing", **failure)
        assert info["correctionCount"] == 1
        return
    if case == "evidence":
        observe("ready", check="SUCCESS", mergeState="HAS_HOOKS")
        observe("monitoring", check="SUCCESS")
        observe("ready", check="SUCCESS")
        _, info = observe("monitoring", check="SUCCESS", mergeState="BEHIND")
        assert info["detail"] == "branch_behind"
        for check in ("CANCELLED", "STALE", "PENDING", "TIMED_OUT", ""):
            observe("monitoring", check=check)
        observe("ready", check="NEUTRAL")
        observe("monitoring", check="SKIPPED")
        observe("ready", check="SKIPPED")
        for mode in ("partial", "unknown", "missing", "policy", "merge", "required"):
            observe("monitoring", check="SUCCESS", mode=mode)
        observe("ready", check="SUCCESS")
        observe("attention", human=True, check="SUCCESS")
        return
    if case == "evidence-policy":
        observe("monitoring")
        observe("ready", check="SUCCESS", mode="wrong-app")
        observe("monitoring", check="SUCCESS", mode="status")
        observe("ready", check="NEUTRAL")
        observe("monitoring", check="PENDING")
        observe("ready", check="SKIPPED")
        observe("attention", check="SUCCESS", mode="thread")
        return
    if case == "evidence-free":
        _, zero = observe("monitoring")
        assert zero["pendingChecks"] == 0 and zero["detail"] == "validation_pending", zero
        observe("monitoring")
        observe("monitoring")
        w.change("""update delivery set evidence_summary=json_set(evidence_summary,'$.first',1)""")
        observe("monitoring")
        observe("monitoring", check="PENDING")

        def snapshot(**data):
            observe("monitoring", **data)
            (key, raw), = rows(f, "select evidence_digest,evidence_summary from delivery")
            return key, json.loads(raw)

        for mode in ("policy", "partial", "missing", "unknown", "moving", "moving-target"):
            key, summary = snapshot(mode=mode)
            assert not key and summary["state"] == "incomplete" and summary["detail"], (mode, summary)
        key, summary = snapshot()
        assert key and summary["acceptable"]
        lagged, summary = snapshot(mode="base-refresh", baseRefOid="c"*40)
        assert lagged == key and summary["acceptable"] and not summary["behind"]
        rules = [dict(id="R_1", kind="REQUIRED_STATUS_CHECKS", parameters=dict(
            requiredStatusChecks=[dict(context=name, integrationId=None) for name in ("build", "lint")],
            strictRequiredStatusChecksPolicy=False))]
        missing, summary = snapshot(rules=rules)
        assert summary["missing"] == 2 and not summary["acceptable"]
        rules[0]["parameters"]["requiredStatusChecks"].reverse()
        assert snapshot(rules=rules, timestamp="later", comment="unrelated")[0] == missing
        rules[0]["parameters"]["strictRequiredStatusChecksPolicy"] = True
        assert snapshot(rules=rules)[0] != missing
        policy = [
            dict(id="R_pr", kind="PULL_REQUEST", parameters=dict(requiredApprovingReviewCount=1,
                 requireCodeOwnerReview=True, requiredReviewThreadResolution=True,
                 requireLastPushApproval=False, dismissStaleReviewsOnPush=True)),
            dict(id="R_work", kind="WORKFLOWS", parameters=dict(workflows=[
                dict(repositoryId=1, path="workflow.yml", ref="main", sha=None)])),
            dict(id="R_deploy", kind="REQUIRED_DEPLOYMENTS",
                 parameters=dict(requiredDeploymentEnvironments=["staging"])),
        ]
        key, summary = snapshot(rules=policy)
        assert summary["approval"] and summary["conversations"]
        assert set(summary["restrictions"]) == {"WORKFLOWS", "REQUIRED_DEPLOYMENTS"}
        assert snapshot(rules=list(reversed(policy)))[0] == key
        policy[1]["parameters"]["workflows"][0]["ref"] = "release"
        assert snapshot(rules=policy)[0] != key
        _, summary = snapshot(mode="status", check="SUCCESS", status="ERROR")
        assert summary["failed"] == 1 and not summary["pending"]
        checks = dict(check="SUCCESS", other="NEUTRAL", rules=rules)
        first, summary = snapshot(**checks)
        assert summary["missing"] == 1
        assert snapshot(**checks, reverse=True, timestamp="later")[0] == first
        assert snapshot(**dict(checks, other="SKIPPED"))[0] != first
        _, summary = snapshot(check="SUCCESS", mergeState="BEHIND", classic=True)
        assert summary["strict"] and summary["behind"] and not summary["acceptable"]
        _, summary = snapshot(check="SUCCESS", mode="merge", tested="SUCCESS", tested_name="lint", classic=True)
        assert summary["missing"] == 1
        _, summary = snapshot(check="FAILURE", mode="merge", tested="SUCCESS", classic=True)
        assert summary["failed"] == 1
        _, summary = snapshot(check="SUCCESS", mergeState="BLOCKED", decision="REVIEW_REQUIRED")
        assert summary["state"] == "incomplete"
        for outcome in ("CANCELLED", "STALE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"):
            _, summary = snapshot(check=outcome)
            assert summary["failed"] == 1 and not summary["acceptable"]
        observe("ready", check="FAILURE", other="SUCCESS", duplicate=True, rerun=True)
        observe("monitoring", check="SUCCESS", classic=True, strict=False, mergeState="BEHIND")
        observe("ready", check="SUCCESS", classic=True, strict=False, mergeState="BEHIND")
        observe("monitoring", check="SUCCESS", mode="thread", resolved=True)
        _, info = observe("attention", check="SUCCESS", mode="thread")
        assert info["unresolvedThreads"] == 1
        return
    if case == "evidence-review":
        _, pr = observe("ready", check="SUCCESS")
        assert pr["unresolvedThreads"] == 0
        assert "pendingReviewers" not in pr and "reviewerDeadlineAt" not in pr
        observe("monitoring", check="SUCCESS", review="APPROVED")
        observe("ready", check="SUCCESS", review="APPROVED")
        observe("monitoring", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fix_queued", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fixing", check="SUCCESS", review="COMMENTED", body="incorrect result")
        return

    for index in range(4):
        name = ["build", "lint", "test", "format"][index] if case == "evidence-budget" else "build"
        failure = dict(check="FAILURE", name=name, text="assertion failed")
        observe("monitoring", **failure)
        if case == "evidence-decision":
            pending, = w.pending()["items"]
            args = w.instructions(pending)
            receipt = w.decide(args)
            observe("fixing", **failure)
            assert github.ok(w.peer.call("work.decide", **args)) == receipt
            assert len(w.deck.data["turns"]) == 2 and len(w.deck.data["sessions"]) == 1
            return
        observe("fix_queued", **failure)
        if case in ("evidence-crash", "evidence-settled"):
            for point in (["before-followup", "before-charge"] if case == "evidence-crash" else ["after-charge"]):
                marker = f.state / point
                marker.touch()
                try:
                    tick()
                except AssertionError:
                    assert w.peer.p.wait(timeout=5) == -9
                else:
                    raise AssertionError(point)
                marker.unlink()
                w.peer = w.connect()
                assert rows(f, "select corrections from delivery") == [(int(point == "after-charge"),)]
                assert w.state()[0][1] == 1
            tick()
            assert w.state() == [("fixing", 1)]
            w.deck.data.update(phase="completed", stopped=True)
            tick()
            assert w.state() == [("attention", 0)] and rows(f, "select reason from work_items") == [("no_progress",)]
            assert rows(f, "select corrections from delivery") == [(1,)]
            assert w.deck.calls.count("session.send") == 2
            return
        if case == "evidence-host":
            w.step(lose="session.send")
            w.changed_host()
            saved = github.ok(w.peer.call("host.rebind", key="rebind"))
            github.ok(w.peer.call("enabled.set", key="restart", expectedRevision=saved["revision"], enabled=True))
            w.step()
            assert not w.deck.calls and path.exists()
            assert github.ok(w.peer.call("work.inspect", workId=work))["pr"]["id"] == "PR_1"
            assert rows(f, "select corrections from delivery") == [(0,)]
            return
        if case == "evidence-lower":
            w.deck.data["revision"] = 1
            observe("attention", **failure)
            assert w.deck.calls.count("session.send") == 1
            return
        if case == "evidence-user":
            w.deck.data["queued"].append("user")
        if case == "evidence-head":
            target.write_text((home / "base").read_text())
        if case in ("evidence-user", "evidence-head") or index == 3 or (case == "evidence-repeat" and index == 2):
            _, pr = observe("attention", **failure)
            assert len(w.deck.data["turns"]) == index + 1 and pr["correctionCount"] == index
            return
        if case == "evidence-fix":
            assert w.step(lose="session.send") is None
            assert w.state() == [("fix_queued", 1)] and rows(f,"select corrections from delivery") == [(0,)]
        _, pr = observe("fixing", **failure)
        assert pr["correctionCount"] == index + 1
        assert w.deck.calls.count("session.send") == index + 2
        if case == "evidence-fix":
            assert "operation.get" in w.deck.calls
        observe("fixing", extra=True, **failure)
        assert len(w.deck.data["turns"]) == index + 2
        if case == "evidence-close":
            update_pr(state="CLOSED")
            observe("fixing", **failure)
            w.deck.data.update(phase="completed", stopped=True)
            observe("closed", **failure)
            assert (home / "pushes").read_text() == "1"
            return
        if case == "evidence-replay":
            # Simulate a stale scheduling decision after an admitted command.
            # Reordered observations and unrelated successes cannot buy a new turn.
            w.deck.data.update(stopped=True, phase="completed")
            w.change("update workflow set stopped=1")
            w.change("update work_items set state='monitoring',reserved=0")
            decisions = len(w.decided)
            observe("fix_queued", extra=True, **failure)
            observe("attention", extra=True, **failure)
            assert len(w.decided) == decisions
            assert w.deck.calls.count("session.send") == 2 and len(w.deck.data["turns"]) == 2
            assert rows(f, "select corrections from delivery") == [(1,)]
            return
        (path / "a").write_text(f"fixed {index}")
        f.git("commit", "-qam", "fix: change", cwd=path)
        w.deck.data.update(phase="completed", stopped=True)
        tick()
        assert w.state() == [("publishing", 0)]
        tick()
        assert w.state() == [("monitoring", 0)], rows(f, "select state,reason from work_items")
        assert target.read_text().strip() == f.git("rev-parse", "HEAD", cwd=path).decode().strip()
        assert (home / "creates").read_text() == "1"
        if case == "evidence-fix":
            observe("ready", check="SUCCESS")
            return
