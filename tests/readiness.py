import json
from ledger import rows
import github


def exercise_pr(case, f, w, tick, update_pr, path, work, target):
    home = f.repo.parent
    def observe(expected, **data):
        (home / "checks").write_text(json.dumps(data))
        result = tick()
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert w.state() == [(expected, int(expected == "fixing"))], (data, w.state(), info)
        return result["actions"], info["pr"]

    failure = dict(check="FAILURE", text="assertion failed")
    if case == "evidence-revoke":
        observe("ready", check="SUCCESS")
        observe("monitoring", check="SUCCESS", mode="partial")
        lag = dict(check="SUCCESS", baseRefOid="c"*40)
        observe("ready", **lag)
        observe("ready", **lag)
        (home / "base").write_text("b"*40)
        observe("monitoring", **lag)
        _, info = observe("ready", **lag)
        assert info["targetOid"] == "b"*40
        observe("monitoring", check="SUCCESS", baseRefOid="d"*40)
        observe("ready", check="SUCCESS", baseRefOid="d"*40)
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
        calls = w.deck.calls.count("model.analyze")
        secret = "ghp_" + "SYNTHETIC"*4
        observe("attention", check="FAILURE", text="a"*2000 + " " + secret)
        assert w.deck.calls.count("model.analyze") == calls
        assert all(secret.encode() not in p.read_bytes() for p in f.state.glob("forge.db*"))
        return
    if case == "evidence-input":
        w.deck.data["feedback"] = dict(decision="wait")
        calls = w.deck.calls.count("model.analyze")
        for _ in range(5):
            _, info = observe("monitoring", **failure)
        assert w.deck.calls.count("model.analyze") == calls+1 and info["detail"] == "feedback_wait"
        observe("monitoring", extra=True, **failure)
        observe("monitoring", extra=True, **failure)
        assert w.deck.calls.count("model.analyze") == calls+1
        w.deck.data["feedback"] = dict(decision="proceed")
        observe("monitoring", check="FAILURE", text="different")
        _, info = observe("attention", check="FAILURE", text="different")
        assert w.deck.calls.count("model.analyze") == calls+2
        assert info["failedChecks"] == 1 and info["detail"] == "unresolved_failure"
        return
    if case == "evidence-ci":
        calls = w.deck.calls.count("model.analyze")
        for _ in range(2):
            observe("monitoring", other="PENDING", **failure)
        assert w.deck.calls.count("model.analyze") == calls
        w.change("update delivery set review_due=1000000")
        observe("monitoring", other="PENDING", **failure)
        observe("fix_queued", other="PENDING", **failure)
        observe("monitoring", other="SUCCESS", **failure)
        observe("fix_queued", other="SUCCESS", **failure)
        assert w.deck.calls.count("model.analyze") == calls+1
        return
    if case == "evidence-long":
        prefix = "a"*1023 + "é"
        review = dict(check="SUCCESS", review="COMMENTED", body=prefix+"first")
        observe("monitoring", **review)
        observe("fix_queued", **review)
        item, = w.deck.feedback
        assert item["truncated"] and item["excerpt"] == "a"*1023
        review["body"] = prefix+"second"
        w.deck.data["feedback"] = dict(decision="proceed")
        observe("monitoring", **review)
        observe("monitoring", **review)
        _, info = observe("attention", **review)
        assert info["detail"] == "feedback_truncated"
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
        assert info["pendingReviewers"] == 1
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
        observe("ready", check="SUCCESS")
        _, info = observe("monitoring", check="SUCCESS", mergeState="BEHIND")
        assert info["detail"] == "branch_behind"
        for check in ("CANCELLED", "STALE", "PENDING", "TIMED_OUT", "NEUTRAL", "SKIPPED", ""):
            observe("monitoring", check=check)
        for mode in ("partial", "unknown", "missing", "policy", "merge", "required"):
            observe("monitoring", check="SUCCESS", mode=mode)
        observe("ready", check="SUCCESS")
        observe("attention", human=True, check="SUCCESS")
        return
    if case == "evidence-policy":
        observe("monitoring")
        observe("monitoring", check="SUCCESS", mode="wrong-app")
        observe("monitoring", check="SUCCESS", mode="status")
        observe("ready", check="NEUTRAL")
        observe("monitoring", check="PENDING")
        observe("ready", check="SKIPPED")
        observe("attention", check="SUCCESS", mode="thread")
        return
    if case == "evidence-free":
        observe("monitoring")
        observe("monitoring")
        w.change("""update delivery set evidence_summary=json_set(evidence_summary,'$.first',1)""")
        observe("ready")
        observe("monitoring", check="PENDING")
        return
    if case == "evidence-review":
        observe("monitoring", check="SUCCESS")
        w.change("update delivery set review_due=1000000")
        for n in [1, 0]:
            actions, pr = observe("monitoring", check="SUCCESS")
            assert sum(a["reason"] == "review_timeout" for a in actions) == n
            assert pr["pendingReviewers"] == 1 and pr["notifiedAt"]
        observe("ready", check="SUCCESS", review="APPROVED")
        observe("monitoring", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fix_queued", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fixing", check="SUCCESS", review="COMMENTED", body="incorrect result")
        return

    for index in range(4):
        name = ["build", "lint", "test", "format"][index] if case == "evidence-budget" else "build"
        failure = dict(check="FAILURE", name=name, text="assertion failed")
        observe("monitoring", **failure)
        if case == "evidence-model":
            w.deck.data["uncertain"] = True
            observe("monitoring", **failure)
            keys = set(w.deck.data["receipts"])
            observe("fix_queued", **failure)
            assert set(w.deck.data["receipts"]) == keys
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
            analyses = w.deck.calls.count("model.analyze")
            observe("fix_queued", extra=True, **failure)
            observe("attention", extra=True, **failure)
            assert w.deck.calls.count("model.analyze") == analyses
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
