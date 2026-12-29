"""Exercise issue authoring through real RPC children with offline GitHub."""
import fcntl
import json

import cli
from github import config, error, install, ok, scan, start
from ledger import rows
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


def uncertain(f):
    peer = setup(f, "lost")
    assert ok(create(peer)) == dict(state="unknown")
    peer.close()
    root = f.repo.parent
    peer = start(f)
    error(create(peer, body="Other"), "CONFLICT")
    for mode in ("missing", "wrong-repo", "unmarked", "partial-body", "ambiguous", "foreign", "replaced", "incomplete", "failed"):
        (root / "mode").write_text(mode)
        assert ok(create(peer)) == dict(state="unknown")
    (root / "mode").write_text("closed")
    assert ok(create(peer))["number"] == 1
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
    rows(f, "drop table authored")
    rows(f, "pragma user_version=7")
    with (f.state / f"reconcile-{project}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = ok(create(peer))
    assert rows(f, "pragma user_version") == [(8,)]
    assert rows(f, "select id from worktrees") == [(work["id"],)]
    assert receipt == dict(number=1, url="https://github.com/owner/repo/issues/1",
                           title=args["title"], state="awaiting_approval")
    issue = json.loads((root / "authored").read_text())
    assert issue["body"].startswith(args["body"] + "\n\n<!-- deck-forge:issue:v1:")
    assert issue["title"] == args["title"]
    peer.close()
    peer = start(f)
    assert ok(create(peer)) == receipt and (root / "posts").read_text() == "1"
    ok(peer.call("enabled.set", key="on", expectedRevision=1, enabled=True))
    assert ok(scan(peer, "unlabelled"))["queued"] == 0
    assert not rows(f, "select * from queue") and not rows(f, "select * from issues")
    (root / "mode").write_text("allowed")
    assert ok(scan(peer, "labelled"))["queued"] == 1
    assert rows(f, "select number from issues") == [(1,)]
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
    peer.send(dict(v=1, id="d3", cap=peer.cap, op="issue.create", args=dict(projectId="p1", **args)))
    assert peer.p.wait(timeout=12) == -9
    assert rows(f, "select result from authored") == [("",)]
    peer = start(f)
    assert ok(create(peer))["number"] == 1
    assert (f.repo.parent / "posts").read_text() == "1"
    peer.close()


if __name__ == "__main__":
    for case in (uncertain, duplicate, conflict, forged, approval, rejected, crash):
        cli.run(case)
