"""Production reconcile against a shared, atomic fake GitHub ref store."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile

import cli
from github import config, install, ok, scan, start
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
    result, offers = drive(f, "restart")
    if mode == "after-ref":
        assert result["actions"][0]["reason"] == "claim_outcome_unknown" and not offers
        return
    assert offers, (mode, result)
    assert rows(f, "select ownership,claim_state from issues") == [("confirmed", "marked")]


def failure(store, mode):
    f = candidate(store, "a", mode)
    result, offers = drive(f)
    assert not offers and (store / "ref").exists(), (mode, result)
    assert not (store / "started").exists()
    rows(f, "update workflow set due=0")
    (store / "a/mode").write_text("move" if mode == "move" else "claim")
    again, offers = drive(f, "retry")
    if mode in ("lost", "other-422"):
        assert not offers and again["actions"][0]["reason"] == "claim_outcome_unknown", again
        assert not rows(f, "select 1 from attempts where kind='github.started.add'")
    elif mode == "reject":
        assert offers, again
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
    assert result["started"] == 0 and result["actions"][0]["reason"] == "validation_pending", result
    assert not rows(f, "select * from worktrees")
    peer.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        transient(Path(directory))
    with tempfile.TemporaryDirectory() as directory:
        planned(Path(directory))
    for case, modes in [(moved, (False, True)), (race, ("claim", "colleague")),
                        (interruption, ("before-label", "after-label", "before-ref", "after-ref", "before-add", "after-add", "marked")),
                        (failure, ("lost", "other-422", "reject", "withdraw", "unapprove", "move")),
                        (generation, ("remove", "replace", "switch", "tip", "restore", "host", "receipt", "approval"))]:
        for mode in modes:
            with tempfile.TemporaryDirectory() as directory:
                case(Path(directory), mode)
