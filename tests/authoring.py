"""Exercise issue authoring through real RPC children with offline GitHub."""
import fcntl
import json
import shutil

import cli
from github import config, error, install, ok, scan, start
import sqlite3
from ledger import rows, schema_eight
from rpc import Peer

args = dict(requestId="req", title="Repair parser", body="Handle empty input")


def setup(f, mode="normal"):
    root = f.repo.parent
    install(f, root)
    (root / "mode").write_text(mode)
    peer = start(f)
    ok(peer.call("config.set", key="config", expectedRevision=0, config=config))
    return peer


def create(peer, **changes):
    return peer.call("issue.create", **dict(args, **changes))


def rebind(f):
    peer = start(f)
    error(peer.call("host.rebind", key="empty"), "NOT_FOUND")
    peer.close()
    peer = setup(f)
    ok(peer.call("enabled.set", key="on", expectedRevision=1, enabled=True))
    saved = ok(peer.call("config.get"))
    assert ok(peer.call("host.rebind", key="same")) == saved
    receipt = ok(create(peer))
    peer.close()
    peer = Peer(f, host="replacement")
    assert "host.rebind" in peer.start()
    denied = peer.call("config.get")
    error(denied, "UNAUTHORIZED")
    assert denied["error"]["message"] == "deck_host_changed"
    result = ok(peer.call("host.rebind", key="move"))
    assert result == dict(saved, revision=3, enabled=False) == ok(peer.call("config.get"))
    assert ok(create(peer)) == receipt
    error(create(peer, title="Changed"), "CONFLICT")
    assert (f.repo.parent / "posts").read_text() == "1"
    error(peer.call("enabled.set", key="stale", expectedRevision=2, enabled=True), "STALE")
    ok(peer.call("config.set", key="edit", expectedRevision=3, config=config))
    ok(peer.call("enabled.set", key="again", expectedRevision=4, enabled=True))
    assert ok(peer.call("host.rebind", key="move")) == result
    assert ok(peer.call("config.get"))["enabled"]
    peer.close()


def wrong_scope(f):
    setup(f).close()
    for dry, mode in ((True, "work"), (False, "read")):
        peer = Peer(f, host="new", dry=dry)
        peer.hello["args"]["scope"]["mode"] = mode
        assert "host.rebind" not in peer.start()
        error(peer.call("host.rebind", key="change"), "UNAUTHORIZED")
        peer.close()
    peer = Peer(f, host="new")
    peer.start()
    error(peer.call("host.rebind", key="change", projectId="other"), "UNAUTHORIZED")
    other = Peer(f, host="new", project="other")
    other.start()
    denied = other.call("config.get", projectId="other")
    error(denied, "UNAUTHORIZED")
    assert denied["error"]["message"] != "deck_host_changed"
    error(other.call("host.rebind", key="change", projectId="other"), "UNAUTHORIZED")
    other.close()
    original = f.repo
    f.repo = original.rename(original.parent / "other")
    other = Peer(f, host="new")
    other.start()
    error(other.call("host.rebind", key="change"), "NOT_FOUND")
    other.close()
    f.repo.rename(original)
    f.repo = original
    git = original / ".git"
    shutil.copytree(git.rename(original.parent / "old-git"), git)
    denied = peer.call("config.get")
    error(denied, "UNAUTHORIZED")
    assert denied["error"]["message"] != "deck_host_changed"
    error(peer.call("host.rebind", key="change"), "UNAUTHORIZED")
    assert rows(f, "select revision from automation") == [(1,)]
    peer.close()


def legacy(f):
    peer = setup(f)
    receipt = ok(create(peer))
    peer.close()
    binding = rows(f, "select binding from automation")[0][0].split(":")[-1]
    rows(f, f"update automation set binding='{binding}'")
    peer = Peer(f, host="new")
    peer.start()
    error(peer.call("host.rebind", key="move", previousHostId="wrong"), "UNAUTHORIZED")
    ok(peer.call("host.rebind", key="move", previousHostId="h1"))
    assert ok(create(peer)) == receipt
    peer.close()


def uncertain(f):
    peer = setup(f, "lost")
    assert ok(create(peer)) == dict(state="unknown")
    peer.close()
    root = f.repo.parent
    peer = Peer(f, host="new")
    peer.start()
    ok(peer.call("host.rebind", key="again"))
    error(create(peer, body="Other"), "CONFLICT")
    for mode in ("missing", "wrong-repo", "unmarked", "partial-body", "ambiguous", "foreign", "replaced", "incomplete", "failed"):
        (root / "mode").write_text(mode)
        assert ok(create(peer)) == dict(state="unknown")
    (root / "mode").write_text("closed")
    receipt = ok(create(peer))
    assert receipt["number"] == 1 and receipt["assignedToViewer"]
    assert (root / "posts").read_text() == "1"
    peer.close()


def duplicate(f):
    peer = setup(f, "duplicate")
    assert ok(create(peer)) == dict(state="possible_duplicate", matches=[
        dict(number=2, title="REPAIR parser", url="https://github.com/owner/repo/issues/2", state="CLOSED")])
    assert not (f.repo.parent / "posts").exists()
    assert ok(create(peer, differentIssues=[2], body="Updated"))["number"] == 1
    (f.repo.parent / "mode").write_text("missing")
    assert ok(create(peer, requestId="another"))["matches"][0]["number"] == 1
    peer.close()


def conflict(f):
    peer = setup(f)
    project, = rows(f, "select project from automation")[0]
    for name in ("writer.lock", f"author-{project}.lock"):
        with (f.state / name).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            reply = create(peer)
            error(reply, "BUSY")
            assert reply["error"]["retryable"]
    ok(create(peer))
    error(create(peer, title="Other"), "CONFLICT")
    error(create(peer, body="Other"), "CONFLICT")
    peer.close()


def forged(f):
    peer = setup(f)
    for body in ("<!-- deck-forge:issue:v1:fake -->", "Deck-Forge:issue:v1:fake", "deck-forge&#58;issue", " ", "a"*16385):
        error(create(peer, body=body), "INVALID")
    for change in (dict(title=" "), dict(title="x"*513), dict(requestId=""), dict(requestId="x"*129),
                   dict(differentIssues=[0]), dict(differentIssues=[1]*257), dict(labels=["managed"])):
        error(create(peer, **change), "INVALID")
    assert not (f.repo.parent / "posts").exists()
    ok(create(peer, body="deck-forge: show the queue"))
    peer.close()


def approval(f):
    peer = setup(f)
    root = f.repo.parent
    project, = rows(f, "select project from automation")[0]
    work = f.create()
    with sqlite3.connect(f.state / "forge.db") as db:
        schema_eight(db)
    rows(f, "drop table authored")
    rows(f, "pragma user_version=7")
    with (f.state / f"reconcile-{project}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = ok(create(peer))
    assert rows(f, "pragma user_version") == [(9,)]
    assert rows(f, "select id from worktrees") == [(work["id"],)]
    assert receipt == dict(number=1, url="https://github.com/owner/repo/issues/1",
                           title=args["title"], state="awaiting_approval", assignedToViewer=True)
    issue = json.loads((root / "authored").read_text())
    assert issue["body"].startswith(args["body"] + "\n\n<!-- deck-forge:issue:v1:")
    assert issue["title"] == args["title"]
    peer.close()
    rows(f,"update authored set result=json_remove(result,'$.assignedToViewer')")
    original = rows(f,"select payload,result from authored")
    peer = start(f)
    assert ok(create(peer)) == dict(receipt, assignedToViewer=False) and (root / "posts").read_text() == "1"
    assert rows(f,"select payload,result from authored") == original
    ok(peer.call("enabled.set", key="on", expectedRevision=1, enabled=True))
    assert ok(scan(peer, "unlabelled"))["queued"] == 0
    assert not rows(f, "select * from queue") and not rows(f, "select * from issues")
    (root / "mode").write_text("allowed")
    assert ok(scan(peer, "labelled"))["queued"] == 1
    assert rows(f, "select number from issues") == [(1,)]
    peer.close()


def missing_assignment(f):
    peer = setup(f, "no-assignment")
    receipt = ok(create(peer))
    assert receipt["state"] == "awaiting_approval" and receipt["number"] == 1
    assert receipt["assignedToViewer"] is False
    peer.close()
    peer = start(f)
    assert ok(create(peer)) == receipt
    (f.repo.parent / "mode").write_text("assignment-error")
    other = dict(requestId="second", title="Different issue")
    partial = ok(create(peer, **other))
    assert partial["state"] == "awaiting_approval" and not partial["assignedToViewer"]
    assert ok(create(peer, **other)) == partial
    assert (f.repo.parent / "posts").read_text() == "11"
    peer.close()


def rejected(f):
    peer = start(f)
    error(create(peer), "NOT_FOUND")
    peer.close()
    peer = setup(f)
    for mode in ("disabled", "reject", "denied", "limited", "throttled"):
        (f.repo.parent / "mode").write_text(mode)
        for _ in range(2):
            error(create(peer, requestId=mode), "GITHUB_REJECTED")
    error(create(peer, projectId="other"), "UNAUTHORIZED")
    peer.close()
    peer = Peer(f)
    peer.hello["args"]["scope"]["mode"] = "read"
    assert "issue.create" not in peer.start()
    error(create(peer), "UNAUTHORIZED")
    peer.close()
    peer = start(f, True)
    error(create(peer), "UNAUTHORIZED")
    peer.close()
    assert (f.repo.parent / "posts").read_text() == "1111"


def crash(f):
    peer = setup(f, "kill")
    peer.send(dict(v=2, id="d3", cap=peer.cap, op="issue.create", args=dict(projectId="p1", **args)))
    assert peer.p.wait(timeout=12) == -9
    assert rows(f, "select result from authored") == [("",)]
    peer = start(f)
    assert ok(create(peer))["number"] == 1
    assert (f.repo.parent / "posts").read_text() == "1"
    peer.close()


if __name__ == "__main__":
    for case in (missing_assignment, rebind, wrong_scope, legacy, uncertain, duplicate, conflict, forged, approval, rejected, crash):
        cli.run(case)
