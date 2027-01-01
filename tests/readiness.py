import json
from pathlib import Path
from ledger import rows
import github


def exercise_pr(case, f, w, tick, update_pr, path, work, target):
    home = f.repo.parent
    responder = home / "respond"
    script = responder.read_text()
    fixture = Path(__file__).with_name("validation_fixture.py").read_text()
    rest = """if sys.argv[1:3] == ["api", "--hostname"]:
    assert sys.argv[3:6] == ["github.com", "-H", "X-Github-Next-Global-ID: 1"]
    if sys.argv[6] == "repos/owner/repo/actions/runs/77":
        spec = json.loads((home / "checks").read_text())
        head = (home / "origin/refs/heads" / json.loads((home / "input").read_text())["headRefName"]).read_text().strip()
        print(json.dumps(dict(id=77,node_id="WR_run",head_sha=head,run_attempt=1,
                             repository=dict(node_id="R_repo"),status=spec.get("runStatus","completed"))))
        sys.exit(0)
    if sys.argv[6].startswith("repos/owner/repo/pulls/1/requested_reviewers"):
        users = [dict(node_id="U_a")] if (home / "requested").exists() else []
        print(json.dumps(dict(users=users)))
        sys.exit(0)
    assert sys.argv[6].startswith("repos/owner/repo/collaborators/") and sys.argv[6].endswith("/permission")
    login = sys.argv[6].split("/")[-2]
    if login in ("offline", "owner"):
        sys.exit(1)
    print(json.dumps(dict(permission="read" if login == "stranger" else "write",
                          user=dict(node_id="U_" + login))))
    sys.exit(0)
"""
    script = script.replace('assert sys.argv[1:5]', rest + 'assert sys.argv[1:5]')
    responder.write_text(script.replace("print(json.dumps(response))", fixture + "\nprint(json.dumps(response))"))

    def correction(item):
        args = w.instructions(item, [".github/workflows/test.yml", "a"] if case == "evidence-review" else None)
        args["dispositions"] = [dict(id=i, action="fix", reason="reproduced") for i in args["evidenceIds"]]
        return args

    def observe(expected, **data):
        (home / "checks").write_text(json.dumps(data))
        pending = w.pending()["items"]
        if expected == "fix_queued" and pending:
            w.decide(correction(pending[0]))
            result = {"actions": []}
        elif case == "evidence-steps" and expected == "fixing" and w.state() == [("fix_queued", 0)]:
            sent = []
            result = w.step(hook=lambda name, args: sent.append(args["instructions"]) if name == "session.send" else None)
            for text in (w.deck.feedback[0]["excerpt"], sent[0]):
                assert data["failedStep"] in text and "successful setup" not in text
        else:
            result = tick()
        info = github.ok(w.peer.call("work.inspect", workId=work))
        assert w.state() == [(expected, int(expected == "fixing"))], (data, w.state(), info)
        return result["actions"], info["pr"]

    def clean(**data):
        result = observe("monitoring", **data)
        assert json.loads(rows(f, "select evidence_summary from delivery")[0][0])["acceptable"], data
        assert not w.pending()["items"]
        return result

    if case == "evidence-unstable":
        _, pr = observe("monitoring", mergeState="UNSTABLE", check="SUCCESS")
        assert pr["evidenceState"] == "incomplete" and "settlingUntil" not in pr, pr
        _, pr = observe("monitoring", mergeState="UNSTABLE", check="PENDING")
        assert pr["pendingChecks"] == 1
        return
    if case.startswith("evidence-base-"):
        import base_updates
        base_updates.exercise(case[14:], f, w, tick, path, work, target)
        if case == "evidence-base-conflict":
            # A verified merge remains a valid prefix for later linear corrections.
            failure = dict(check="FAILURE", text="assertion failed")
            observe("monitoring", **failure)
            observe("fix_queued", **failure)
            observe("fixing", **failure)
            (path / "a").write_text("fixed")
            f.git("commit", "-qam", "fix: assertion", cwd=path)
            w.deck.data.update(phase="completed", stopped=True)
            tick()
            tick()
            assert w.state() == [("monitoring", 0)], rows(f, "select reason from work_items")
            assert target.read_text().strip() == f.git("rev-parse", "HEAD", cwd=path).decode().strip()
        if case != "evidence-base-copied":
            return
        case = "evidence-public"  # Exercise feedback and response with the target's tracked copy.

    if case.startswith("evidence-public"):
        data = dict(threads=1, public=True)
        effects = home / "effects"
        def log():
            return [json.loads(line) for line in effects.read_text().splitlines()] if effects.exists() else []
        if case.endswith(("retry","running","retry-denied")):
            data = dict(check="TIMED_OUT", workflow=True)
            if case.endswith("running"):
                observe("monitoring", **data, runStatus="in_progress")
                assert not log(), log()
            if case.endswith("retry-denied"):
                for _ in range(2):
                    _, info = observe("monitoring", **data, result="http")
                assert info["detail"] == "rerun_rejected" and (home / "attempted").read_text() == "1"
                return
            for _ in range(3):
                observe("monitoring", **data)
            assert log() == [["retry", 77]], log()
            assert rows(f, "select outcome from attempts where kind='github.rerun'") == [("confirmed",)]
            return
        if case.endswith("untrusted"):
            data = dict(mode="thread", classic=True, check="SUCCESS")
        if case.endswith("discussion"):
            data.update(discussion=True)
        if case.endswith(("fix","review-denied","current-review")):
            if not case.endswith("current-review"):
                data["reviewHead"] = target.read_text().strip()
            data.update(human=True, push=True, decision="CHANGES_REQUESTED")
            observe("monitoring", **data)
            item, = w.pending()["items"]
            w.decide(correction(item))
            observe("fixing", **data)
            (path / "a").write_text("new guard")
            f.git("commit", "-qam", "fix: guard", cwd=path)
            w.deck.data.update(phase="completed", stopped=True)
            tick()
            tick()
            assert w.state() == [("monitoring",0)] and not log()
        if case.endswith("plain"):
            data = dict(comments=[[dict(kind="Bot", id="BOT_1"), "report"]])
        observe("monitoring", **data)
        pending, = w.pending()["items"]
        ids = correction(pending)["evidenceIds"]
        if case.endswith("untrusted"):
            assert len(ids) == 1 and w.deck.feedback[0]["source"] == "independent"
            assert "excluded" not in str(w.deck.feedback) and "example.test" not in str(w.deck.feedback)
        reason = "Guard in parser.rs line 9 handles @alice FIXES #42"
        if case.endswith("text"):
            reason = "The fix resolved the close race in parser.rs for @alice. Closes org/repo#5. Fixed: https://github.com/org/repo/issues/7"
        args = dict(workId=work, decisionId=pending["decisionId"], action="no_fix", reason="guarded",
                    dispositions=[dict(id=i, action="already_fixed", reason=reason) for i in ids])
        github.error(w.peer.call("work.decide", **dict(args, dispositions=[dict(id=i, action="already_fixed",
                     reason="ghp_"+"X"*36) for i in ids])), "INVALID")
        w.decide(args)
        if case.endswith("user"):
            w.deck.data["queued"].append("intervention")
            observe("attention", **data)
            assert not log()
            return
        if case.endswith(("http","graphql","partial","server")):
            fault = case.split("-")[-1]
            observe("monitoring", **data, result=fault)
            def outcomes():
                return rows(f,"select outcome from attempts where kind='github.reply' order by rowid")
            if fault in ("server","partial"):
                for _ in range(3):
                    _, info = observe("monitoring", **data, result=fault)
                assert info["detail"] == "reply_outcome_unknown" and outcomes() == [("intent",)]
                assert (home / "attempted").read_text() == "1"
                return
            assert outcomes() == [("rejected",)], outcomes()
            if fault == "graphql":
                for _ in range(2):
                    _, info = observe("monitoring", **data, result=fault)
                assert info["detail"] == "reply_rejected" and outcomes() == [("rejected",)]*2
                assert (home / "attempted").read_text() == "11"
                return
        observe("monitoring", **data)
        assert len(log()) == 1, log()
        op, payload = log()[0]
        body = payload["body"]
        assert "@alice" not in body and "FIXES #42" not in body
        if case.endswith("text"):
            assert "The fix resolved the close race" in body and "＠" not in body, body
            assert "org/repo#5" not in body and "/issues/7" not in body
            observe("monitoring", **data)
            assert len(log()) == 2
            return
        assert "parser.rs" in payload["body"] and rows(f,"select published_oid from delivery")[0][0] in payload["body"]
        if case.endswith("unknown"):
            for _ in range(2):
                observe("monitoring", **data, hide=True)
            actions, info = observe("monitoring", **data, hide=True)
            assert info["detail"] == "reply_outcome_unknown" and info["notifiedAt"] and len(log()) == 1
            assert any(a["reason"] == "attention" for a in actions)
            actions, again = observe("monitoring", **data, hide=True)
            assert not any(a["reason"] == "attention" for a in actions) and again["notifiedAt"] == info["notifiedAt"]
            _, recovered = observe("monitoring", **data)
            assert "notifiedAt" not in recovered and [op for op,_ in log()] == ["addPullRequestReviewThreadReply","resolveReviewThread"]
            return
        if case.endswith(("new","edit","resolved","stranger","again","ask")):
            if case.endswith("resolved"):
                observe("monitoring", **data)
                clean(**data)
            if case.endswith("edit"):
                data.update(edit=True)
            else:
                data.update(follow="thanks" if case.endswith("new") else "still wrong")
                if case.endswith("ask"):
                    data.update(follow="please do not resolve")
            if case.endswith("stranger"):
                observe("monitoring", **data, login="stranger")
                assert log()[-1][0] == "resolveReviewThread" and not w.pending()["items"]
                clean(**data, login="stranger")
                return
            observe("monitoring", **data)
            item, = w.pending()["items"]
            latest, = correction(item)["evidenceIds"]
            assert w.deck.feedback[0]["excerpt"] == data.get("follow","changed")
            if case.endswith("ask"):
                w.decide(dict(args, decisionId=item["decisionId"], action="ask_user",
                              dispositions=[dict(id=latest,action="ask_user",reason="discussion requested")]))
                assert w.state() == [("attention",0)] and len(log()) == 1
                return
            if case.endswith(("resolved","edit")):
                w.decide(correction(item))
                observe("fixing", **data)
                return
            action = "false_positive" if case.endswith("again") else "irrelevant"
            w.decide(dict(args, decisionId=item["decisionId"], dispositions=[dict(id=latest, action=action, reason="guard on line 9")]))
            _, info = observe("monitoring", **data)
            if case.endswith("again"):
                assert info["detail"] == "renewed_objection" and info["notifiedAt"] and len(log()) == 1
                clean(**data, external=True)
            else:
                assert log()[-1][0] == "resolveReviewThread" and "notifiedAt" not in info
            return
        if case.endswith("plain"):
            assert op == "addComment" and payload["subjectId"] == "PR_1"
            _, first = clean(**data)
            _, later = clean(**data, hide=True)
            assert later["settlingUntil"] == first["settlingUntil"]
            assert len(log()) == 1
            return
        if case.endswith("untrusted"):
            observe("monitoring", **data)
            assert log()[1:] == [["resolveReviewThread", {"threadId":"TH_1"}]]
            clean(**data)
            return
        if case.endswith("resolve-denied"):
            for _ in range(2):
                _, info = observe("monitoring", **data, result="graphql")
            assert info["detail"] == "resolve_rejected" and info["notifiedAt"]
            assert (home / "attempted").read_text() == "1"
            clean(**data, external=True)
            return
        assert op == "addPullRequestReviewThreadReply" and payload["pullRequestReviewThreadId"] == "TH_busy0"
        observe("monitoring", **data)
        assert log()[1:] == [["resolveReviewThread", {"threadId":"TH_busy0"}]], log()
        if case.endswith("current-review"):
            _, info = observe("monitoring", **data)
            assert info["detail"] == "awaiting_rereview" and len(log()) == 2, log()
            assert not rows(f, "select 1 from attempts where kind='github.rereview'")
            # An older rejection by the same person can share its timestamp.
            old = f.git("rev-parse", "HEAD^", cwd=path).decode().strip()
            observe("monitoring", **data, olderRejection=old)
            assert len(log()) == 2, log()
            return
        if case.endswith("review-denied"):
            for _ in range(2):
                _, info = observe("monitoring", **data, result="http")
            assert info["detail"] == "rereview_rejected" and (home / "attempted").read_text() == "1"
            clean(threads=1, public=True, decision="APPROVED")
            return
        if case.endswith("fix"):
            for _ in range(3):
                _, info = observe("monitoring", **data)
            assert info["detail"] == "awaiting_rereview" and len(log()) == 3
            assert rows(f, "select outcome from attempts where kind='github.rereview'") == [("confirmed",)]
            return
        clean(**data)
        rejected = [("rejected",)] if case.endswith("http") else []
        assert rows(f,"select outcome from attempts where kind in ('github.reply','github.resolve') order by rowid") == rejected + [("confirmed",)]*2
        _, info = observe("monitoring", **data, reopen=True)
        assert info["detail"] == "renewed_objection" and info["notifiedAt"]
        _, restored = clean(**data)
        assert "notifiedAt" not in restored
        assert len(log()) == 2
        return
    failure = dict(check="FAILURE", text="assertion failed")
    if case == "evidence-merge-only":
        update = dict(id="R_push", kind="UPDATE", parameters=None)
        linear = dict(id="R_linear", kind="REQUIRED_LINEAR_HISTORY", parameters=None)
        unknown = dict(id="R_unknown", kind="NEW_RULE", parameters=None)
        for decision in ("APPROVED", None):
            blocked = dict(mergeState="BLOCKED", decision=decision)
            _, first = clean(**blocked, rules=[update])
            assert first["settlingUntil"]
            w.change("update delivery set settling_until=1")
            _, ready = observe("ready", **blocked, rules=[update])
            assert ready["detail"] == "ready"
            for rules in ([update, unknown], [linear], []):
                _, info = observe("monitoring", **blocked, rules=rules)
                assert info["evidenceState"] == "incomplete" and "settlingUntil" not in info
        clean(check="SUCCESS", classic=True, mergeState="BLOCKED", decision="APPROVED")
        _, verified = observe("monitoring", mergeState="BLOCKED", decision="APPROVED",
                              rules=[dict(id="R_sign", kind="REQUIRED_SIGNATURES", parameters=None),
                                     dict(id="R_deploy", kind="REQUIRED_DEPLOYMENTS",
                                          parameters=dict(requiredDeploymentEnvironments=["staging"]))],
                              signed=[True, True], deployments=["SUCCESS"])
        assert verified["evidenceState"] == "incomplete"
        return
    if case == "evidence-threads":
        found = set()
        for _ in range(2):
            _, info = observe("monitoring", threads=40)
            assert info["evidenceState"] != "incomplete", info
            pending, = w.pending()["items"]
            ids = correction(pending)["evidenceIds"]
            for item in w.deck.feedback:
                key = item["threadId"], item["excerpt"]
                assert key not in found
                found.add(key)
            w.decide(dict(workId=work, decisionId=pending["decisionId"], action="no_fix", reason="guarded",
                          dispositions=[dict(id=i, action="false_positive", reason="already guarded") for i in ids]))
        assert found == {(f"TH_busy{i}", f"note {j}") for i in range(40) for j in range(21 if i == 0 else 1)}
        observe("monitoring", threads=40)
        assert not w.pending()["items"]
        assert rows(f,"select count(*) from attempts where kind='github.reply' and outcome='intent'") == [(1,)]
        for fault in ("duplicate", "missing", "total", "cursor"):
            _, info = observe("monitoring", threads=1, fault=fault)
            assert info["evidenceState"] == "incomplete" and not w.pending()["items"], fault
        return
    if case == "evidence-annotations":
        _, info = observe("monitoring", check="FAILURE", runs=40)
        assert info["failedChecks"] == 40, info
        pending, = w.pending()["items"]
        correction(pending)
        assert len(w.deck.feedback) == 32
        assert all("failure 0" in item["excerpt"] for item in w.deck.feedback)
        assert any("failure 20" in item["excerpt"] for item in w.deck.feedback)
        _, info = observe("monitoring", check="FAILURE", runs=1, fault="total")
        assert info["evidenceState"] == "incomplete" and not w.pending()["items"]
        secret = "ghp_" + "SYNTHETIC"*4
        observe("attention", check="FAILURE", failedStep=secret)
        assert not w.pending()["items"]
        assert all(secret.encode() not in p.read_bytes() for p in f.state.glob("forge.db*"))
        return
    if case == "evidence-trust":
        def actor(login):
            return dict(kind="User", id="U_" + login, login=login)

        _, unavailable = observe("monitoring", comments=[[actor("offline"), "excluded unavailable"]])
        assert unavailable["evidenceState"] == "incomplete" and not w.pending()["items"]
        data = dict(mode="thread", trusted=True, classic=True, check="FAILURE", text="broken", review="APPROVED",
                    body="guarded", comments=[
                        [actor("owner"), "owner note"], [None, "excluded deleted"],
                        [actor("fake[bot]"), "excluded lookalike"],
                        [dict(actor("writer"), id="U_wrong"), "excluded mismatch"]])
        _, pr = observe("monitoring", **data)
        assert pr["evidenceState"] == "incomplete", pr
        item, = w.pending()["items"]
        args = w.instructions(item)
        findings = w.deck.feedback
        assert {i["excerpt"] for i in findings} == {"broken", "guarded", "owner note", "trusted"}, findings
        assert next(i for i in findings if i["category"] == "thread")["threadId"] == "TH_1"
        fix = next(i["id"] for i in findings if i["category"] == "check")
        choices = [dict(id=i["id"], action="fix" if i["id"] == fix else "false_positive",
                        reason="verified guard") for i in findings]
        args.update(evidenceIds=[fix], dispositions=choices)
        for bad in ([], choices[:-1], choices[:-1]+choices[:1],
                    [dict(c, reason="") if c["id"] != fix else c for c in choices]):
            github.error(w.peer.call("work.decide", **dict(args, dispositions=bad)), "INVALID")
        github.error(w.peer.call("work.decide", workId=work, decisionId=item["decisionId"], action="no_fix",
                                 reason="guarded", dispositions=[dict(c, action="false_positive") for c in choices]), "INVALID")
        observe("monitoring", **data, edited=True)
        github.error(w.peer.call("work.decide", **args), "STALE")
        current, = w.pending()["items"]
        args = w.instructions(current)
        assert {i["excerpt"] for i in w.deck.feedback} == {"trusted", "owner note", "broken"}
        args.update(evidenceIds=[fix], dispositions=[c for c in choices if c["id"] in args["evidenceIds"]])
        w.decide(args)
        sent = []
        w.change("update workflow set due=0")
        w.step(hook=lambda name, args: sent.append(args["instructions"]) if name == "session.send" else None)
        instructions, = sent
        assert w.state() == [("fixing", 1)] and len(w.deck.data["turns"]) == 2
        assert "broken" in instructions
        for omitted in ("excluded", "guarded", "owner note", "verified guard", "example.test"):
            assert omitted not in instructions
        assert rows(f, "select disposition,count(*) from dispositions group by disposition") == [("false_positive", 2), ("fix", 1)]
        return
    if case == "evidence-revoke":
        clean(check="SUCCESS")
        # A cached ready state must still be revoked on incomplete observation.
        w.change("update work_items set state='ready'")
        observe("monitoring", check="SUCCESS", mode="partial")
        lag = dict(check="SUCCESS", baseRefOid=(home / "base").read_text())
        clean(**lag)
        clean(**lag)
        (home / "base").write_text("b"*40)
        observe("monitoring", **lag)
        _, info = clean(**lag)
        assert info["targetOid"] == "b"*40
        clean(check="SUCCESS", baseRefOid="d"*40)
        clean(check="SUCCESS", baseRefOid="d"*40)
        clean(check="SUCCESS")
        _, info = observe("monitoring", **lag, mergeState="BEHIND", strict=True)
        # The simulated live target differs from the bare Git ref.
        assert info["detail"] == "target_moved", info
        clean(**lag, mergeState="BEHIND", strict=False)
        # A third failed local diff read must settle in attention.
        w.change("update workflow set git_reads=2")
        observe("attention", **failure)
        return
    if case == "evidence-duplicate":
        clean(check="SUCCESS", other="SUCCESS", duplicate=True)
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
        args = correction(item)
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
        ids = correction(changed)["evidenceIds"]
        w.decide(dict(action="wait", dispositions=[dict(id=i, action="wait", reason="pending") for i in ids], **reason))
        observe("monitoring", check="FAILURE", text="different", extra=True)
        assert not w.pending()["items"]
        w.change("update delivery set evidence_summary=json_set(evidence_summary,'$.retry',1)")
        observe("monitoring", check="FAILURE", text="different")
        assert w.pending()["items"][0]["decisionId"] != changed["decisionId"]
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
        w.decide(dict(workId=work, decisionId=item["decisionId"], action="no_fix", reason="optional change",
                      dispositions=[dict(id=i, action="irrelevant", reason="optional") for i in correction(item)["evidenceIds"]]))
        observe("monitoring", **review)
        assert not w.pending()["items"]
        observe("monitoring", human=True, **review)
        assert not w.pending()["items"]
        observe("monitoring", human=True, push=True, **review)
        item, = w.pending()["items"]
        assert len(correction(item)["evidenceIds"]) == 1
        assert len(w.deck.data["turns"]) == 1
        return
    if case == "evidence-long":
        prefix = "a"*1023 + "é"
        review = dict(check="SUCCESS", review="COMMENTED", body=prefix+"first")
        observe("monitoring", **review)
        observe("fix_queued", **review)
        item, = w.deck.feedback
        assert not item["truncated"] and item["excerpt"] == review["body"]
        review["body"] = "a"*16383 + "ésecond"
        observe("monitoring", **review)
        observe("monitoring", **review)
        pending, = w.pending()["items"]
        args = correction(pending)
        github.error(w.peer.call("work.decide", workId=work, decisionId=args["decisionId"],
                                 action="no_fix", reason="not actionable",
                                 dispositions=[dict(id=i, action="already_fixed", reason="guarded") for i in args["evidenceIds"]]), "INVALID")
        assert item["fullDigest"] != w.deck.feedback[0]["fullDigest"]
        assert w.deck.feedback[0]["truncated"] and w.deck.feedback[0]["excerpt"] == "a"*16383
        w.decide(dict(workId=work, decisionId=args["decisionId"], action="no_fix", reason="chatter",
                      dispositions=[dict(id=i, action="irrelevant", reason="chatter") for i in args["evidenceIds"]]))
        clean(**review)
        return
    if case in ("evidence-limit", "evidence-count"):
        size, count = (1021, 17) if case == "evidence-limit" else (1, 33)
        tied = [("COMMENTED", "a"*size+str(i)) for i in range(count)]
        data = dict(check="SUCCESS", review="APPROVED", tied=tied)
        if case == "evidence-count":
            data = dict(comments=[[dict(id="U_writer", kind="User", login="writer"), text] for _, text in tied])
        seen = set()
        for _ in range(2):
            observe("monitoring", **data)
            pending, = w.pending()["items"]
            ids = correction(pending)["evidenceIds"]
            assert seen.isdisjoint(ids)
            seen.update(ids)
            w.decide(dict(workId=work, decisionId=pending["decisionId"], action="no_fix", reason="chatter",
                          dispositions=[dict(id=i, action="irrelevant", reason="chatter") for i in ids]))
        assert len(seen) == count
        clean(**data)
        if case == "evidence-count":
            data["comments"][0][1] = "edited"
            data["comments"].append([data["comments"][0][0], "new"])
            observe("monitoring", **data)
            correction(w.pending()["items"][0])
            assert {item["excerpt"] for item in w.deck.feedback} == {"edited", "new"}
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
        assert not item["truncated"] and "assertion failed" in item["excerpt"] and "deprecated" not in item["excerpt"]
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
        clean(check="SUCCESS", mergeState="HAS_HOOKS")
        observe("monitoring", check="SUCCESS")
        clean(check="SUCCESS")
        _, info = observe("monitoring", check="SUCCESS", mergeState="BEHIND")
        assert info["detail"] == "updating_branch"
        for check in ("CANCELLED", "STALE", "PENDING", "TIMED_OUT", ""):
            observe("monitoring", check=check)
        clean(check="NEUTRAL")
        observe("monitoring", check="SKIPPED")
        clean(check="SKIPPED")
        for mode in ("partial", "unknown", "missing", "policy", "merge", "required"):
            observe("monitoring", check="SUCCESS", mode=mode)
        clean(check="SUCCESS")
        observe("monitoring", human=True, check="SUCCESS")
        assert not w.pending()["items"]
        return
    if case == "evidence-required":
        data = dict(check="SUCCESS", classic=True, mergeState="BLOCKED", decision="REVIEW_REQUIRED",
                    rules=[dict(id="R_sign", kind="REQUIRED_SIGNATURES", parameters=None),
                           dict(id="R_deploy", kind="REQUIRED_DEPLOYMENTS",
                                parameters=dict(requiredDeploymentEnvironments=["staging"]))])
        _, info = observe("monitoring", **data, signed=[False, True], deployments=["SUCCESS"])
        assert info["detail"] == "signature_required", info
        _, info = observe("monitoring", **data, signed=[True, True], deployments=["SUCCESS", "FAILURE"])
        assert info["detail"] == "deployment_required", info
        _, info = clean(**data, signed=[True, True], deployments=["FAILURE", "SUCCESS"])
        assert info["detail"] == "approval_required"
        return
    if case == "evidence-policy":
        observe("monitoring")
        clean(check="SUCCESS", mode="wrong-app")
        observe("monitoring", check="SUCCESS", mode="status")
        clean(check="NEUTRAL")
        observe("monitoring", check="PENDING")
        w.change("update delivery set unresolved_deadline=1")
        actions, late = observe("monitoring", check="PENDING", other="PENDING")
        assert late["notifiedAt"] and any(a["reason"] == "attention" for a in actions)
        _, remaining = observe("monitoring", check="SUCCESS", other="PENDING")
        assert "notifiedAt" not in remaining
        clean(check="SKIPPED")
        _, info = observe("monitoring", check="SUCCESS", mode="thread")
        assert not info["unresolvedThreads"] and not w.pending()["items"]
        return
    if case == "evidence-free":
        _, zero = observe("monitoring")
        assert zero["pendingChecks"] == 0 and zero["detail"] == "validation_pending", zero
        assert zero["settlingUntil"] >= zero["observedAt"] + 300000
        w.peer.close()
        w.peer = w.connect()
        _, same = observe("monitoring", timestamp="later")
        assert same["settlingUntil"] == zero["settlingUntil"]
        w.change("update delivery set settling_until=1")
        _, ready = observe("ready")
        assert "settlingUntil" not in ready and ready["evidenceState"] == "satisfied"
        due, = rows(f, "select due from workflow")
        assert due[0]//1000000 >= ready["observedAt"] + 300000
        observe("ready", comment="unrelated")
        _, pending = observe("monitoring", check="PENDING")
        assert pending["detail"] == "checks_pending" and "settlingUntil" not in pending
        w.change("update delivery set unresolved_deadline=1")
        actions, late = observe("monitoring", check="PENDING")
        assert any(a["reason"] == "attention" for a in actions) and late["notifiedAt"]
        actions, again = observe("monitoring", check="PENDING")
        assert again["notifiedAt"] == late["notifiedAt"] and not any(a["reason"] == "attention" for a in actions)
        approval = dict(check="SUCCESS", classic=True, mergeState="BLOCKED", decision="REVIEW_REQUIRED",
                        rules=[dict(id="R_update", kind="UPDATE", parameters=None)])
        _, recovered = clean(**approval)
        assert "notifiedAt" not in recovered
        w.change("update delivery set settling_until=1")
        _, ready = observe("ready", **approval)
        assert ready["detail"] == "approval_required"
        _, unknown = observe("monitoring", mergeState="BLOCKED")
        assert unknown["evidenceState"] == "incomplete"
        w.change("update delivery set unresolved_deadline=1")
        actions, unknown = observe("monitoring", mode="unknown")
        assert unknown["detail"] == "rule_unknown" and any(a["reason"] == "attention" for a in actions)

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
        assert summary["missing"] == 2 and not summary["acceptable"] and summary["detail"] == "required_check_missing"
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
            assert summary["detail"] == ("external_action_required" if outcome == "ACTION_REQUIRED" else "retrying_check")
        _, summary = snapshot(decision="CHANGES_REQUESTED")
        assert summary["detail"] == "awaiting_rereview"
        clean(check="FAILURE", other="SUCCESS", duplicate=True, rerun=True)
        observe("monitoring", check="SUCCESS", classic=True, strict=False, mergeState="BEHIND")
        clean(check="SUCCESS", classic=True, strict=False, mergeState="BEHIND")
        observe("monitoring", check="SUCCESS", mode="thread", resolved=True)
        _, info = observe("monitoring", check="SUCCESS", mode="thread", classic=True)
        assert info["unresolvedThreads"] == 1
        item, = w.pending()["items"]
        correction(item)
        assert w.deck.feedback[0]["source"] == "independent"
        observe("monitoring", check="SUCCESS", classic=True, threads=2, unverified=True)
        correction(w.pending()["items"][0])
        assert len({item["failure"] for item in w.deck.feedback if item["source"] == "independent"}) == 2
        return
    if case == "evidence-review":
        _, pr = clean(check="SUCCESS")
        assert pr["unresolvedThreads"] == 0
        assert "pendingReviewers" not in pr and "reviewerDeadlineAt" not in pr
        w.change("update delivery set settling_until=1")
        observe("ready", check="SUCCESS")
        observe("monitoring", check="SUCCESS", review="APPROVED")
        w.change("update delivery set settling_until=1")
        observe("ready", check="SUCCESS", review="APPROVED")
        observe("monitoring", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fix_queued", check="SUCCESS", review="COMMENTED", body="incorrect result")
        observe("fixing", check="SUCCESS", review="COMMENTED", body="incorrect result")
        return

    for index in range(13):
        test = f"test_case_{index}" if case == "evidence-budget" else "test_guard"
        failure = dict(check="FAILURE", name="build",
                       text=f"run {100+index} 2026-12-01T10:11:{10+index}Z {test} failed at a.py:{42+index}:7")
        if case == "evidence-steps":
            failure = dict(check="FAILURE", workflow=True, annotationPath=".github",
                           notes=[("FAILURE", "Process completed with exit code 101.")],
                           failedStep="Run cargo test --locked" if index else "Run cargo check")
        if case == "evidence-objection":
            failure = dict(check="SUCCESS", review="COMMENTED", body="guard missing", reposted=True,
                           tied=[("COMMENTED", "guard missing")])
        if case == "evidence-drift":
            failure["text"] += " lib.cs(14,2) 3 passed, 4 skipped in 1m 12s"
        if case == "evidence-settled":
            failure.pop("text")
        if case == "evidence-repeat" and index == 1:
            failure["other"] = "FAILURE"
        if case == "evidence-repeat" and index == 2:
            w.peer.close()
            w.peer = w.connect()
            failure["extra"] = True
        observe("monitoring", **failure)
        if case == "evidence-decision":
            pending, = w.pending()["items"]
            args = correction(pending)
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
            info = github.ok(w.peer.call("work.inspect", workId=work))
            assert info["pr"]["detail"] == "no_progress" and w.deck.feedback[0]["failure"] in info["reason"]
            if case == "evidence-settled":
                w.step(op="work.resume", workId=work, expectedState="attention")
                observe("monitoring", **failure)
                observe("fix_queued", **failure)
                _, resumed = observe("fixing", **failure)
                assert resumed["correctionCount"] == 2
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
        if case in ("evidence-user", "evidence-head") or index == 12 or (
                case in ("evidence-repeat", "evidence-objection") and index == 2) or (case == "evidence-steps" and index == 3):
            _, pr = observe("attention", **failure)
            assert len(w.deck.data["turns"]) == index + 1 and pr["correctionCount"] == index
            if case == "evidence-user":
                w.deck.data.update(last="user", queued=[], stopped=False, phase="running")
                w.step(op="work.resume", workId=work, expectedState="attention")
                assert w.state() == [("fixing", 1)] and len(w.deck.data["turns"]) == 1
            if case in ("evidence-repeat", "evidence-objection", "evidence-steps", "evidence-budget"):
                assert pr["detail"] == ("correction_limit" if index == 12 else "no_progress"), pr
                info = github.ok(w.peer.call("work.inspect", workId=work))
                assert info["reason"] == f'{pr["detail"]} finding {w.deck.feedback[0]["failure"]}', info
                assert path.exists() and info["session"]["stopped"]
                if case == "evidence-repeat":
                    w.step(op="work.resume", workId=work, expectedState="attention", observedDigest=info["observedDigest"])
                    observe("monitoring", **failure)
                    observe("fix_queued", **failure)
                    _, resumed = observe("fixing", **failure)
                    assert resumed["correctionCount"] == 3 and len(w.deck.data["sessions"]) == 1
            return
        lost = case == "evidence-fix" or (case == "evidence-budget" and index == 11)
        if lost:
            assert w.step(lose="session.send") is None
            assert w.state() == [("fix_queued", 1)] and rows(f,"select corrections from delivery") == [(index,)]
        _, pr = observe("fixing", **failure)
        assert pr["correctionCount"] == index + 1
        assert w.deck.calls.count("session.send") == index + 2
        if lost:
            assert "operation.get" in w.deck.calls
        observe("fixing", **dict(failure, extra=not failure.get("other")))
        assert len(w.deck.data["turns"]) == index + 2
        if case == "evidence-close":
            update_pr(state="CLOSED")
            observe("fixing", **failure)
            w.deck.data.update(phase="completed", stopped=True)
            observe("closed", **failure)
            assert (home / "pushes").read_text() == "1"
            return
        if case in ("evidence-replay", "evidence-drift"):
            # Simulate a stale scheduling decision after an admitted command.
            # Reordered observations and unrelated successes cannot buy a new turn.
            w.deck.data.update(stopped=True, phase="completed")
            w.change("update workflow set stopped=1")
            w.change("update work_items set state='monitoring',reserved=0")
            decisions = len(w.decided)
            if case == "evidence-drift":
                failure["text"] = "run 999 2026-12-01T10:12:30Z test_guard failed at a.py:80:2 lib.cs(27,8) 13 passed, 2 skipped in 5.2s"
                observe("monitoring", extra=True, **failure)
            observe("fix_queued", extra=True, **failure)
            _, stopped = observe("attention", extra=True, **failure)
            assert stopped["detail"] == "no_progress"
            assert len(w.decided) == decisions + int(case == "evidence-drift")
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
            clean(check="SUCCESS")
            return
