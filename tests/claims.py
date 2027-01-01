"""Production reconcile against a shared, atomic fake GitHub ref store."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile

import cli
from github import config, error, install, ok, scan, start
from ledger import rows
from rpc import Peer


def candidate(store, name, mode="claim"):
    root = store / name
    root.mkdir()
    f = cli.Fixture(root)
    install(f, root)
    (root / "shared").symlink_to(store)
    (root / "base").write_text(f.git("rev-parse", "HEAD").decode().strip())
    (root / "mode").write_text(mode)
    peer = start(f)
    ok(peer.call("config.set", key="config", config=config, expectedRevision=0))
    ok(peer.call("enabled.set", key="enable", expectedRevision=1, enabled=True))
    assert ok(scan(peer, "first"))["queued"] == 1
    peer.close()
    return f


def drive(f, key="drive"):
    peer = start(f)
    result = ok(scan(peer, key, "reconcile"))
    offers = ok(peer.call("work.list", view="pending"))["items"]
    peer.close()
    return result, offers


def race(store, second):
    machines = [candidate(store, "a"), candidate(store, "b", second)]
    assert not (store / "ref").exists() and not (store / "label").exists()
    (store / "race").touch()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(drive, machines))
    assert (store / "a.ready").exists() and (store / "b.ready").exists()
    (store / "race").unlink()
    assert sum(len(offers) for _, offers in results) == 1, results
    winner = 0 if results[0][1] else 1
    loser = machines[1 - winner]
    assert results[1 - winner][0]["actions"][0]["reason"] == "existing_branch"
    assert rows(machines[winner], "select receipt from attempts where kind='github.claim.create'") == [("201",)]
    assert not rows(loser, "select * from worktrees")
    assert not rows(loser, "select * from attempts where kind like 'session.%'")
    assert (store / "started").exists()
    (store / "started").unlink()
    (store / "ref").unlink()
    rows(loser, "update workflow set due=0")
    assert drive(loser, "release")[1]


def interruption(store, mode):
    f = candidate(store, "a", mode)
    peer = start(f)
    try:
        scan(peer, "interrupt", "reconcile")
    except AssertionError:
        assert peer.p.returncode == -9
    else:
        raise AssertionError(mode)
    (store / "a/mode").write_text("claim")
    if mode == "before-add":
        # The target moves after a durable 201 but before label confirmation.
        f.git("commit", "--allow-empty", "-qm", "advance")
        (store / "a/base").write_text(f.git("rev-parse", "HEAD").decode().strip())
    result, offers = drive(f, "restart")
    if mode == "after-ref":
        assert result["actions"][0]["reason"] == "claim_outcome_unknown" and not offers
        assert result["actions"][0]["detail"] != "claim_outcome_unknown"
        return
    assert offers, (mode, result)
    assert rows(f, "select ownership,claim_state from issues") == [("confirmed", "marked")]
    assert rows(f, "select claim_base from issues") == [((store / "ref").read_text(),)]


def upgrade_queued(store):
    from contextlib import closing
    import sqlite3
    from ledger import schema_eight

    f = candidate(store, "a")
    with closing(sqlite3.connect(f.state / "forge.db")) as db, db:
        schema_eight(db)
    result, offers = drive(f)
    assert len(offers) == 1 and (store / "started").exists(), result
    assert rows(f, "select ownership,claim_state from issues") == [("confirmed", "marked")]


def exhausted_label(store):
    f = candidate(store, "a", "reject")
    for attempt in range(3):
        rows(f, "update workflow set due=0")
        result, offers = drive(f, f"reject-{attempt}")
        assert not offers
    assert rows(f, "select revocation_reason from issues") == [("label_rejected",)]
    assert result["actions"][0]["reason"] == "attention", result


def lost_claim(store):
    f = candidate(store, "a")
    assert drive(f)[1]
    (store / "started").write_text("E_foreign")
    for key in ("lost", "again"):
        rows(f, "update workflow set due=0")
        result, offers = drive(f, key)
        assert not offers and not result["partial"] and "nextWakeAt" not in result, result
        assert result["actions"][0]["reason"] == "claim_lost"
        assert (store / "started").read_text() == "E_foreign" and (store / "ref").exists()


def failure(store, mode):
    f = candidate(store, "a", mode)
    result, offers = drive(f)
    assert not offers and (store / "ref").exists() == (mode not in ("withdraw", "unapprove")), (mode, result)
    assert not (store / "started").exists()
    rows(f, "update workflow set due=0")
    (store / "a/mode").write_text("move" if mode == "move" else "claim")
    again, offers = drive(f, "retry")
    if mode in ("lost", "other-422"):
        assert not offers and again["actions"][0]["reason"] == "claim_outcome_unknown", again
        assert not rows(f, "select 1 from attempts where kind='github.started.add'")
    elif mode == "reject":
        assert offers, again
    elif mode in ("withdraw", "unapprove"):
        assert not offers and rows(f, "select claim_state from issues") == [("released",)]
    else:
        assert not offers, (mode, again)


def generation(store, mode):
    f = candidate(store, "a", "label-race")
    assert drive(f)[1]
    assert drive(f, "restart")[1]
    if mode == "host":
        peer = Peer(f, host="replacement")
        peer.start()
        saved = ok(peer.call("host.rebind", key="move"))
        ok(peer.call("enabled.set", key="again", expectedRevision=saved["revision"], enabled=True))
        rows(f, "update workflow set due=0")
        ok(scan(peer, "replacement", "reconcile"))
        assert not ok(peer.call("work.list", view="pending"))["items"]
        peer.close()
        return
    if mode == "remove":
        (store / "started").unlink()
    elif mode == "replace":
        (store / "started").write_text("E_new")
    elif mode == "switch":
        (store / "a/mode").write_text("different")
    elif mode == "tip":
        (store / "ref").write_text("b"*40)
    elif mode == "receipt":
        rows(f, "delete from attempts where kind='github.claim.create'")
    elif mode == "approval":
        (store / "a/mode").write_text("renew")
    elif mode == "restore":
        db = f.state / "forge.db"
        copy = f.state / "copy"
        copy.write_bytes(db.read_bytes())
        copy.replace(db)
        peer = start(f)
        assert not ok(peer.call("work.list", view="pending"))["items"]
        peer.close()
    result, offers = drive(f, "loss")
    assert not offers, (mode, result)
    if mode in ("replace", "tip", "receipt", "switch", "restore"):
        assert (store / "ref").exists() and (store / "started").exists()
    if mode == "remove":
        rows(f, "update workflow set due=0")
        assert not drive(f, "removed")[1] and not (store / "started").exists()


def transient(store):
    f = candidate(store, "a")
    item, = drive(f)[1]
    (store / "a/mode").write_text("offline")
    result, offers = drive(f, "outage")
    assert [o["decisionId"] for o in offers] == [item["decisionId"]], (result, offers)
    peer = start(f)
    ok(peer.call("work.decide", workId=item["workId"], decisionId=item["decisionId"], action="start",
                 summary="fixture", instructions=["implement"], acceptance=["test"], priority=2,
                 dependencies=[], likelyPaths=[], evidenceIds=["I_1"]))
    peer.close()


def moved(store, rewrite):
    f = candidate(store, "a")
    assert drive(f)[1]
    base = (store / "ref").read_text()
    tree = f.git("rev-parse", "HEAD^{tree}").decode().strip()
    new = f.git("commit-tree", tree, "-m", "move", *([] if rewrite else ["-p", base])).decode().strip()
    (store / "a/base").write_text(new)
    result, offers = drive(f, "advance")
    if rewrite:
        assert not offers and rows(f, "select state from work_items") == [("attention",)], result
    else:
        assert offers and not result["actions"], result
    assert rows(f, "select claim_base from issues") == [(base,)]


def release(store, mode):
    f = candidate(store, "a")
    assert drive(f)[1]
    (store / "withdraw").touch()
    (store / "a/mode").write_text(mode)
    if mode in ("intent", "push", "pr", "worker", "outstanding", "different", "replaced", "no-owner"):
        if mode == "different":
            drive(f, "switched")
            assert (store / "started").exists() and (store / "ref").exists()
            return
        if mode == "replaced":
            (store / "started").write_text("E_new")
        elif mode == "no-owner":
            rows(f, "delete from attempts where kind='github.claim.create'")
        elif mode == "outstanding":
            rows(f, "insert into attempts(operation_key,work_id,kind,expected,outcome,started) select 'external',id,'github.other','','intent',1 from work_items")
        elif mode == "worker":
            rows(f, "update workflow set stopped=0")
        elif mode == "pr":
            rows(f, "insert or ignore into delivery(work_id) select id from work_items")
            rows(f, "update delivery set pr_id='PR_existing',pr_number=1")
        else:
            rows(f, f"insert into attempts(operation_key,work_id,kind,expected,outcome,started) select 'other',id,'git.push','','{'confirmed' if mode == 'push' else 'unknown'}',1 from work_items")
        drive(f, "blocked")
        assert (store / "ref").exists()
        if mode not in ("push", "pr"):
            assert (store / "started").exists()
        return
    if mode.startswith(("before-", "after-")):
        peer = start(f)
        try:
            scan(peer, "interrupt", "reconcile")
        except AssertionError:
            assert peer.p.returncode == -9
        else:
            raise AssertionError(mode)
        assert (store / "ref").exists() == (mode != "after-delete")
        (store / "a/mode").write_text("claim")
        if mode == "after-unmark":
            peer = start(f)
            ok(peer.call("enabled.set", key="pause", expectedRevision=2, enabled=False))
            ok(scan(peer, "paused", "reconcile"))
            assert (store / "ref").exists()
            ok(peer.call("enabled.set", key="on", expectedRevision=3, enabled=True))
            peer.close()
    result, offers = drive(f, "release")
    assert not offers
    if mode == "race-delete":
        assert (store / "ref").read_text() == "f"*40
        assert any(item["reason"] == "claim_release_pending" for item in result["actions"])
        return
    assert not (store / "ref").exists() and not (store / "started").exists(), result
    assert rows(f, "select claim_state from issues") == [("released",)]
    assert rows(f, "select kind from attempts where kind in ('github.started.remove','github.claim.remove') and outcome='confirmed' order by started") == [
        ("github.started.remove",), ("github.claim.remove",)]


def restart(store, mode):
    f = candidate(store, "a")
    setting = store / "a/mode"
    if mode == "scan-loss":
        setting.write_text("unassigned")
        peer = start(f)
        assert ok(scan(peer, "lost"))["actions"][0]["reason"] == "assignment_changed"
        peer.close()
    elif mode == "preclaim":
        setting.write_text("unassigned")
        assert not drive(f)[1] and not (store / "ref").exists()
    else:
        assert drive(f)[1]
        setting.write_text("withdraw")
        assert not drive(f, "end")[1]
        assert not (store / "ref").exists()
    assert rows(f, "select state from work_items") == [("detached",)]
    peer = start(f)
    setting.write_text("claim")
    assert ok(scan(peer, "unchanged"))["queued"] == 0
    setting.write_text("someone")
    assert ok(scan(peer, "someone"))["queued"] == 0
    if mode not in ("scan-loss", "preclaim"):
        setting.write_text("redacted")
        missing = ok(scan(peer, "missing"))
        assert not missing["queued"] and missing["actions"][0]["reason"] == "incomplete_evidence", missing
    if mode == "foreign":
        f.git("branch", "deck/issue-1-forge")
    elif mode == "running":
        rows(f, "update workflow set stopped=0")
    elif mode == "pending":
        rows(f, "update issues set claim_state='releasing'")
    elif mode == "unknown":
        rows(f, "update attempts set outcome='unknown' where kind='github.claim.remove'")
    elif mode == "published":
        rows(f, "insert or ignore into delivery(work_id) select id from work_items")
        rows(f, "update delivery set published_oid='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'")
    setting.write_text("reassign")
    if mode == "pr":
        setting.write_text("reapprove")
        (store / "pr-exists").touch()
    if mode == "reassign":
        dry = start(f, dry=True)
        assert ok(scan(dry, "preview", dry=True))["queued"] == 1
        dry.close()
        assert rows(f, "select count(*) from issues") == [(1,)]
        other = start(f)
        with ThreadPoolExecutor(2) as pool:
            manual = pool.submit(scan, other, "manual")
            scheduled = pool.submit(scan, peer, "fresh", "scheduled")
        for reply in (manual.result(), scheduled.result()):
            if not reply["ok"]:
                error(reply, "BUSY")
        results = [ok(scan(other, "manual")), ok(scan(peer, "fresh", "scheduled"))]
        other.close()
        assert sorted(r["queued"] for r in results) == [0, 1], results
        result = next(r for r in results if r["queued"])
    else:
        result = ok(scan(peer, "fresh", "scheduled"))
    if mode in ("scan-loss", "preclaim", "reassign"):
        assert result["queued"] == 1, result
        assert ok(scan(peer, "again"))["queued"] == 0
        peer.close()
        assert drive(f, "plan")[1]
        assert rows(f, "select state from work_items order by rowid") == [("detached",), ("queued",)]
    else:
        assert result["queued"] == 0, result
        if mode == "pr":
            assert result["actions"][0]["reason"] == "associated_pr"
        assert rows(f, "select count(*) from issues") == [(1,)]
        peer.close()


def planned(store):
    (store / "label").write_text("custom")
    f = candidate(store, "a")
    item, = drive(f)[1]
    assert (store / "label").read_text() == "custom"
    peer = start(f)
    ok(peer.call("work.decide", workId=item["workId"], decisionId=item["decisionId"], action="start",
                 summary="fixture", instructions=["implement"], acceptance=["test"], priority=2,
                 dependencies=[], likelyPaths=[], evidenceIds=["I_1"]))
    result = ok(scan(peer, "planned", "reconcile"))
    assert not any(action["reason"] == "validation_pending" for action in result["actions"]), result
    assert not rows(f, "select * from worktrees")
    peer.close()


if __name__ == "__main__":
    for check in (upgrade_queued, exhausted_label, lost_claim):
        with tempfile.TemporaryDirectory() as directory:
            check(Path(directory))
    with tempfile.TemporaryDirectory() as directory:
        transient(Path(directory))
    with tempfile.TemporaryDirectory() as directory:
        planned(Path(directory))
    for case, modes in [(restart, ("scan-loss", "preclaim", "reassign", "pending", "unknown", "published", "running", "pr", "foreign")),
                        (release, ("withdraw", "intent", "worker", "push", "pr", "outstanding", "different", "replaced", "no-owner", "before-unmark", "after-unmark",
                                  "before-delete", "after-delete", "race-delete")),
                        (moved, (False, True)), (race, ("claim", "colleague")),
                        (interruption, ("before-label", "after-label", "before-ref", "after-ref", "before-add", "after-add", "marked")),
                        (failure, ("lost", "other-422", "reject", "withdraw", "unapprove", "move")),
                        (generation, ("remove", "replace", "switch", "tip", "restore", "host", "receipt", "approval"))]:
        for mode in modes:
            with tempfile.TemporaryDirectory() as directory:
                case(Path(directory), mode)
