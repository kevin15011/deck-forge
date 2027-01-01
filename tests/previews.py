"""Run previews against real RPC, including an unchanged ledger and fake peers."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import cli
import github
from rpc import Peer
from workflow import Workflow, manual


def snapshot(f, deck):
    with closing(sqlite3.connect(f.state / "forge.db")) as db:
        ledger = tuple(db.iterdump())
    return (ledger, f.git("show-ref"), f.git("worktree", "list", "--porcelain"),
            (f.repo.parent / "gh-log").read_bytes(), tuple(deck.calls))


def previews(f):
    blank = github.start(f, dry=True)
    github.error(blank.call("work.create", **dict(manual, dryRun=True)), "NOT_FOUND")
    blank.close()
    assert not (f.state / "forge.db").exists()
    w = Workflow(f, binary=cli.BIN, scan=False)
    root = f.repo.parent
    (root / "gh-log").touch()
    (root / "gh").rename(root / "fake-gh")
    (root / "gh").write_text('#!/bin/sh\necho "$@" >> "$HOME/gh-log"\nexec "$HOME/fake-gh" "$@"\n')
    (root / "gh").chmod(0o700)
    class PreviewPeer(Peer):
        def receive(self, timeout=30):
            frame = super().receive(timeout)
            if "op" in frame:
                w.deck.calls.append(frame["op"])
            return frame

    def connect():
        peer = PreviewPeer(f, host=w.deck.data["host"], dry=True)
        peer.start()
        return peer

    p = connect()

    def preview(*expected):
        before = snapshot(f, w.deck)
        result = github.ok(github.scan(p, "preview", "reconcile", True))
        assert result["reason"] == "remote_not_refreshed" and result["started"] == 0
        assert sorted(a["reason"] for a in result["actions"]) == sorted(expected), result
        assert snapshot(f, w.deck) == before
        return result

    preview()
    before = snapshot(f, w.deck)
    request = dict(manual, dryRun=True)
    github.error(p.call("work.create", **request), "APPROVAL_REQUIRED")
    github.error(github.scan(p, "bad", "reconcile"), "INVALID")
    github.error(github.scan(w.peer, "bad", "reconcile", True), "INVALID")
    assert snapshot(f, w.deck) == before
    config = github.ok(w.peer.call("config.get"))["config"]
    config["manualPublication"] = True
    github.ok(w.peer.call("config.set", key="allow", expectedRevision=1, config=config))
    before = snapshot(f, w.deck)
    assert github.ok(p.call("work.create", **request)) == dict(state="preview")
    assert snapshot(f, w.deck) == before
    item = github.ok(w.peer.call("work.create", **manual))
    assert item["state"] == "queued"
    before = snapshot(f, w.deck)
    github.error(p.call("work.create", **dict(request, title="changed")), "CONFLICT")
    assert snapshot(f, w.deck) == before
    assert preview("initial")["actions"][0]["workId"] == item["workId"]
    w.step()
    assert w.decided
    w.change("""update queue set dependencies='["missing"]'""")
    preview("dependencies")
    w.change("update queue set dependencies='[]'")
    preview("reserve")
    # Close the idle channel while the driver samples host resources.
    p.close()
    # A loaded machine may refuse to start work. This build has fixed readings.
    w.peer.close()
    w.binary = Path(os.environ["FORGE_PROBE"])
    w.peer = w.connect()
    assert w.step()["started"] == 1
    w.peer.close()
    p = connect()
    preview("fetch_target")
    w.change("insert or ignore into delivery(work_id) select id from work_items")
    w.change("update work_items set state='preparing'")
    w.change("update delivery set target_oid='target'")
    preview("prepare_worktree")
    w.change("update delivery set target_oid=''")
    w.change("update work_items set state='publishing'")
    w.change("update delivery set published_oid='head'")
    preview("create_pr")
    w.change("update delivery set published_oid=''")
    w.change("update work_items set state='monitoring'")
    w.change("update delivery set findings='feedback'")
    preview("feedback")
    w.change("update delivery set findings=''")
    preview("observe_pr")
    w.change("update delivery set findings='feedback'")
    # Exercise the subsequent steps with the isolated verification fixture.
    p.close()
    p = PreviewPeer(f, binary=w.binary, host=w.deck.data["host"], dry=True)
    p.start()
    preview("feedback")
    w.change("update delivery set findings=''")
    for kind in ("git.fetch", "git.merge", "git.push", "github.pr.create"):
        w.change(f"""insert into attempts(operation_key,work_id,kind,expected,outcome,started)
                      select 'pending',id,'{kind}','','intent',1 from work_items""")
        preview("recover_worktree" if kind == "git.merge" else "settle_" + kind)
        w.change("delete from attempts where operation_key='pending'")
    w.change("""insert into attempts(operation_key,work_id,kind,expected,outcome,started)
                select 'session:'||id,id,'session.create','','unknown',1 from work_items""")
    preview("operation.get")
    w.change("update attempts set outcome='accepted',receipt='session' where kind='session.create'")
    for state in ("working", "fixing", "waiting_user"):
        w.change(f"update work_items set state='{state}'")
        preview("observe_session")
    w.change("update work_items set state='closed'")
    w.change("update workflow set stopped=0")
    preview("observe_session")
    w.change("update workflow set stopped=1")
    preview()
    w.change("update work_items set state='waiting_user'")
    w.change("delete from attempts where kind='session.create'")
    w.change("update workflow set due=9000000000000000000")
    preview("deferred")
    w.change("update workflow set due=0")
    for state, action in [("preparing", "fetch_target"), ("workspace_ready", "session.create"),
                          ("session_ready", "session.send"), ("publishing", "push"),
                          ("monitoring", "observe_pr"), ("ready", "observe_pr"),
                          ("fix_queued", "check_correction"), ("attention", "attention")]:
        w.change(f"update work_items set state='{state}'")
        preview(action)
    w.change("update work_items set state='queued'")
    w.change("update work_items set reserved=0")
    w.change("update issues set manual=NULL,issue='I_test',number=1")
    preview("disabled")
    w.change("update automation set enabled=1")
    w.change("update workflow set plan=''")
    preview("initial")
    w.change("update automation set policy=2")
    preview("disabled")
    before = snapshot(f, w.deck)
    github.error(p.call("work.create", **dict(request, key="other")), "STALE")
    assert snapshot(f, w.deck) == before
    p.close()


if __name__ == "__main__":
    cli.run(previews)
