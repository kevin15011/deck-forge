"""Exercise the production RPC loop against durable fake peers."""
import concurrent.futures
import os
import fcntl
import json
import sqlite3
import select
from pathlib import Path
from contextlib import closing

import cli
import contract
import github
from fake_deck import Deck
from ledger import rows, schema_eight
from rpc import Peer


class Workflow:
    def __init__(self, f, mode="ok", binary=None, copy=False, scan=True, **policy):
        self.f = f
        self.binary = binary or Path(os.environ["FORGE_PROBE"])
        self.decided = []
        self.auto = True
        self.raw = False
        root = f.repo.parent
        if not (root / "origin").exists():
            f.git("clone", "-q", "--bare", ".", root / "origin")
            (root / "base").write_text(f.git("rev-parse", "main").decode().strip())
        f.git("remote", "add", "origin", "git@fixture:owner/repo.git")
        (f.repo / ".git/automatic").touch()
        self.mode = f.repo.parent / "mode"
        self.mode.write_text(mode)
        github.install(f, f.repo.parent)
        self.deck = Deck(f, self.binary)
        self.n = 0
        self.peer = self.connect()
        self.db = f.state / "forge.db"
        config = dict(github.config, **policy, profileId="agent", copyPaths=["secret"] if copy else [], thresholds=dict(
            cpuPercent=100, memoryKiB=1, memoryPercent=1, diskKiB=1, diskPercent=1))
        github.ok(self.peer.call("config.set", key="set", expectedRevision=0, config=config))
        (f.state / "short-scan").touch()
        if not scan:
            return
        github.ok(self.peer.call("enabled.set", key="enable", expectedRevision=1, enabled=True))
        self.scan = github.ok(github.scan(self.peer, "scan"))

    def connect(self):
        p = Peer(self.f, self.binary, host=self.deck.data["host"])
        p.start()
        return p

    def crash_after_commit(self, op, **args):
        marker = self.f.state / "kill-after-commit"
        marker.touch()
        try:
            self.peer.call(op, **args)
        except AssertionError:
            assert self.peer.p.wait(timeout=5) == -9
        else:
            raise AssertionError("expected crash after commit")
        marker.unlink()
        self.peer = self.connect()

    def replace_host(self):
        self.peer.close()
        self.deck = Deck(self.f, self.binary, reset=True)
        self.peer = self.connect()

    def changed_host(self):
        self.replace_host()
        calls = self.deck.calls.copy()
        github.error(self.peer.call("run", key="replacement", trigger="reconcile", dryRun=False), "UNAUTHORIZED")
        assert self.deck.calls == calls
        assert self.state() == [("attention", 1)], self.state()
        assert rows(self.f, "select reason from work_items") == [("deck_host_changed",)]

    def state(self):
        return rows(self.f, "select state,reserved from work_items order by rowid")

    def change(self, statement):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(statement)

    def pending(self, **args):
        return github.ok(self.peer.call("work.list", view="pending", **args))

    def instructions(self, item, paths=None):
        data = github.ok(self.peer.call("work.context", workId=item["workId"]))
        assert data["item"] == item
        if "untrustedFeedback" in data:
            feedback = data["untrustedFeedback"]
            self.deck.feedback = feedback["findings"]
            assert feedback["paths"] == (paths or ["a"])
            return dict(workId=item["workId"], decisionId=item["decisionId"], action="fix", summary="fixture",
                        instructions=["correct the defect"], acceptance=["tests pass"], priority=0, dependencies=[],
                        likelyPaths=["a"], evidenceIds=[finding["id"] for finding in self.deck.feedback])
        issue = data.get("untrustedIssue") or data["untrustedTask"]
        if "untrustedTask" in data:
            assert issue["body"] == "Build this\nCloses #77" and issue["title"] == "--help"
        assert "\x1b" not in issue["body"]
        return dict(workId=item["workId"], decisionId=item["decisionId"], action="start", summary="fixture",
                    instructions=["implement"], acceptance=["test"], priority=2, dependencies=[], likelyPaths=[],
                    evidenceIds=[issue.get("issueId") or issue["workId"]])

    def decide(self, args):
        receipt = github.ok(self.peer.call("work.decide", **args))
        assert receipt == {key: args[key] for key in ("workId", "decisionId", "action")}
        self.decided.append(receipt)
        return receipt

    def step(self, lose="", hook=None, op="run", **args):
        if op == "work.resume":
            args.setdefault("expectedRevision", rows(self.f, "select revision from automation")[0][0])
        if not self.raw and op == "run" and rows(self.f, """select 1 from work_items w join workflow f on f.work_id=w.id
                where w.state='preparing' and f.due=0 and not exists(select 1 from delivery d where d.work_id=w.id and d.target_oid!='')"""):
            self.raw = True
            self.step()
            self.raw = False
        p = self.peer
        p.refresh()
        self.n += 1
        p.seq += 1
        if op == "run":
            args.update(trigger="reconcile", dryRun=False)
        request = dict(v=2, id=f"d{p.seq}", op=op, cap=p.cap,
                       args=dict(projectId="p1", key=f"step-{self.n}", **args))
        contract.frame(request)
        p.send(request)
        while True:
            msg = p.receive(300 if op == "run" else 30)
            if msg["id"] == request["id"]:
                contract.frame(msg, op)
                result = github.ok(msg)
                if self.auto and op == "run":
                    for item in self.pending()["items"]:
                        if item["decisionKind"] == "initial":
                            self.decide(self.instructions(item))
                return result
            contract.frame(msg)
            name = msg["op"]
            if name == "session.send":
                assert "commit" in msg["args"]["instructions"] and "Never push" in msg["args"]["instructions"]
            self.deck.calls.append(name)
            with (self.f.state / "writer.lock").open("r") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # A concurrent fork can keep a closed descriptor locked until its exec.
                fcntl.flock(lock, fcntl.LOCK_UN)
            proc = Path(f"/proc/{p.p.pid}/fd")
            if proc.exists():
                assert not any(fd.resolve() == self.db for fd in proc.iterdir())
            error = self.deck.data.get("reject", {}).get(name)
            if error:
                p.send(dict(v=2, id=msg["id"], ok=False, error=dict(code=error, message=error,
                       retryable=False, outcome="not_applied")))
                continue
            result = self.deck.handle(name, msg["args"])
            if hook:
                hook(name, msg["args"])
            if lose == name:
                p.p.kill()
                p.p.communicate()
                self.peer = self.connect()
                return
            reply = dict(v=2, id=msg["id"], ok=True, result=result)
            contract.frame(reply, name)
            p.send(reply)


def claimed(f):
    home = f.repo.parent
    (home / "shared").mkdir()
    w = Workflow(f, mode="claim")
    (f.state / "claim").touch()
    for _ in range(8):
        w.change("update workflow set due=0")
        w.step()
        if w.deck.data["turns"]:
            break
    assert w.state() == [("working", 1)], (w.state(), rows(f, "select reason from work_items"))
    return w


def reapproved_running(f):
    revoked_running(f, "unapprove", "early-approval")


def reassigned_running(f):
    revoked_running(f, "withdraw", "early-assignment")


def cancelled_after_reassignment(f):
    w = claimed(f)
    w.mode.write_text("early-assignment")
    w.deck.data.update(phase="cancelled", stopped=True)
    w.step()
    assert rows(f, "select claim_state from issues") == [("released",)]
    assert github.ok(github.scan(w.peer, "cancelled"))["queued"] == 0
    w.peer.close()


def revoked_running(f, loss="withdraw", restored="claim"):
    w = claimed(f)
    w.mode.write_text(loss)
    w.step()
    assert w.state() == [("working", 1)]
    reason = "assignment_changed" if loss == "withdraw" else "label_missing"
    assert rows(f, "select revocation_reason from issues") == [(reason,)]
    w.mode.write_text(restored)
    assert github.ok(github.scan(w.peer, "running"))["queued"] == 0
    w.deck.data.update(phase="completed", stopped=True)
    w.step()
    assert w.state() == [("detached", 0)]
    assert len(w.deck.data["turns"]) == 1
    assert not (f.repo.parent / "pushes").exists()
    assert rows(f, "select claim_state from issues") == [("released",)]
    result = github.ok(github.scan(w.peer, "released"))
    assert result["queued"] == int(restored != "claim"), result
    w.peer.close()


def upgrade_holds(f):
    w = claimed(f)
    home = f.repo.parent
    tree, = f.cli("list")
    ref = home / "origin/refs/heads" / tree["branch"]
    before = ref.read_bytes()
    with closing(sqlite3.connect(w.db)) as db, db:
        schema_eight(db)
        db.execute("delete from attempts where kind like 'github.%'")
        for number, (work, state) in enumerate([("planned", "queued"), ("prepared", "workspace_ready"),
                ("published", "ready")], 2):
            db.execute("insert into work_items(id,project_id,source_key,state,reserved) select ?,project_id,?,?,? from work_items limit 1",
                       (work, work, state, state == "workspace_ready"))
            db.execute("insert into issues(repository,issue,number,work_id,revision,config) select repository,?,?,?,revision,config from issues limit 1",
                       (f"I_{number}", number, work))
            db.execute("insert into workflow(work_id,plan) values(?,'saved')", (work,))
        db.execute("insert into delivery(work_id,published_oid,pr_id,pr_number) values('published','head','PR_saved',4)")
        db.execute("insert into attempts values('pr','published','github.pr.create','payload','confirmed','PR_saved',1,2)")
    w.raw = True
    w.step()
    assert rows(f,"select state from work_items where id='planned'") == [("attention",)], w.state()
    assert rows(f,"select state,reserved from work_items where state='working'") == [("working", 1)]
    w.deck.data.update(phase="completed", stopped=True)
    for _ in range(2):
        w.change("update workflow set due=0")
        result = w.step()
        assert "nextWakeAt" not in result and not result["partial"], result
        assert w.state() == [("attention", 0)] * 4, w.state()
        assert len(result["actions"]) == 4 and all("upgrade" in action["detail"].lower() for action in result["actions"])
    assert len(w.deck.data["turns"]) == 1 and not rows(f, "select 1 from attempts where kind like 'github.%' and operation_key!='pr'")
    github.error(w.peer.call("work.release", key="wrong", workId="planned", operationKey="prepared",
                             expectedState="attention", expectedRevision=2, noSessionRunning=True), "STALE")
    for work in (tree["id"], "planned", "prepared", "published"):
        github.ok(w.peer.call("work.release", key="release-"+work, workId=work, operationKey=work,
                              expectedState="attention", expectedRevision=2, noSessionRunning=True))
    assert "nextWakeAt" not in w.step()
    assert w.state() == [("detached", 0)] * 4
    assert ref.read_bytes() == before and Path(tree["path"]).is_dir()
    assert rows(f, "select pr_id from delivery where work_id='published'") == [("PR_saved",)]
    w.peer.close()


def released_other_host(f):
    home = f.repo.parent
    (home / "shared").mkdir()
    w = Workflow(f, mode="claim")
    (f.state / "claim").touch()
    for _ in range(8):
        w.change("update workflow set due=0")
        if w.step(lose="session.create") is None:
            break
    w.replace_host()
    github.ok(w.peer.call("host.rebind", key="move"))
    github.ok(w.peer.call("enabled.set", key="again", expectedRevision=3, enabled=True))
    github.ok(w.peer.call("work.release", **release_args(w, "deck_host_changed")))
    for _ in range(2):
        result = w.step()
        assert not result["partial"] and "nextWakeAt" not in result, result
        assert result["actions"][0]["detail"] == "deck_host_changed", result
        assert (home / "shared/started").exists() and (home / "origin/refs/heads/deck/issue-1-forge").exists()
    w.peer.close()


def schema_five(f):
    w = Workflow(f)
    with closing(sqlite3.connect(w.db)) as db, db:
        schema_eight(db)
        db.execute("drop table authored")
        db.execute("drop table pending")
        db.execute("drop table decisions")
        db.execute("drop table delivery")
        for table in ("issues", "automation"):
            config = json.loads(db.execute(f"select config from {table}").fetchone()[0])
            config.update(expectedChecks=["build"])
            for field in ("manualPublication", "allowNoChecks", "reviewTimeoutMinutes", "skipPushHooks"):
                config.pop(field, None)
            db.execute(f"update {table} set config=?", [json.dumps(config, separators=(",", ":"))])
        db.execute("pragma user_version=5")
    w.raw = True
    w.step()
    assert rows(f,"pragma user_version") == [(9,)]
    config = github.ok(w.peer.call("config.get"))
    assert not config["enabled"]
    assert "expectedChecks" not in config["config"]
    assert w.state() == [("queued", 0)]
    w.peer.close()


def publish(f):
    (f.repo / "secret").write_text("opt-in")
    w = Workflow(f, copy=True)
    # Preserve queued work through both migrations, with explicit re-enablement.
    with closing(sqlite3.connect(w.db)) as db, db:
        schema_eight(db)
        db.execute("drop table authored")
        db.execute("drop table pending")
        db.execute("drop table decisions")
        db.execute("drop table delivery")
        db.execute("drop table workflow")
        db.execute("pragma user_version=4")
    assert not github.ok(w.peer.call("config.get"))["enabled"]
    w.raw = True
    w.step()
    w.raw = False
    assert not github.ok(w.peer.call("config.get"))["enabled"]
    github.ok(w.peer.call("enabled.set", key="again", expectedRevision=2, enabled=True))
    w.step()
    assert w.state() == [("queued", 0)]
    assert len(w.decided) == 1
    assert w.step()["started"] == 1
    w.step(lose="session.create")
    work, key = rows(f, "select work_id,operation_key from attempts where outcome='unknown'")[0]
    w.step(lose="session.send")
    # A normal lookup settled creation. Its key cannot release the new send.
    github.error(w.peer.call("work.release", workId=work, operationKey=key, expectedState="attention",
                             expectedRevision=3, noSessionRunning=True, key="late"), "STALE")
    assert w.state() == [("session_ready", 1)]
    work, = w.deck.data["sessions"]
    github.error(w.peer.call("cleanup.plan", workId=work), "UNSAFE")
    w.step()
    assert w.state() == [("working", 1)]
    github.error(w.peer.call("cleanup.plan", workId=work), "UNSAFE")
    w.deck.data.update(phase="waiting_approval")
    w.step()
    assert w.state() == [("waiting_user", 1)]
    w.deck.data.update(phase="running")
    w.step()
    assert w.state() == [("working", 1)]
    tree, = f.cli("list")
    assert (Path(tree["path"]) / "secret").read_text() == "opt-in"
    (Path(tree["path"]) / "a").write_text("changed")
    w.deck.data.update(phase="completed", stopped=True)
    w.step()
    assert w.state() == [("publishing", 0)]
    assert len(w.deck.data["turns"]) == 1 and w.deck.calls.count("session.send") == 1
    assert w.deck.calls.count("session.create") == 1
    assert b"SYNTHETIC_VALUE" not in w.db.read_bytes()
    info = github.ok(w.peer.call("work.inspect", workId=work))
    assert info["session"]["commandId"] == "c1" and info["session"]["stopped"]
    plan = github.ok(w.peer.call("cleanup.plan", workId=work))
    github.ok(w.peer.call("cleanup.apply", key="clean", planId=plan["planId"], observedDigest=plan["observedDigest"],
                          confirmation=plan["risks"][0]["discard"]))
    assert w.state() == [("detached", 0)]
    assert github.ok(github.scan(w.peer, "scan-again"))["queued"] == 0
    w.peer.close()


def schema_six(f):
    w = Workflow(f, "multiple")
    w.auto = False
    w.step()
    w.decide(w.instructions(w.pending()["items"][0]))
    w.step()
    w.step()
    assert len(w.deck.data["turns"]) == 1
    with closing(sqlite3.connect(w.db)) as db, db:
        schema_eight(db)
        db.execute("drop table authored")
        db.execute("drop table pending")
        db.execute("drop table decisions")
        db.execute("update workflow set failures=2,due=9223372036854775807 where command=''")
        db.execute("pragma user_version=6")
    w.step()
    pending, = w.pending()["items"]
    assert pending["number"] == 2 and pending["decisionKind"] == "initial"
    assert rows(f, "pragma user_version") == [(9,)]
    assert len(w.deck.data["turns"]) == len(w.deck.data["sessions"]) == 1
    w.peer.close()


def damaged_database(f):
    f.state.mkdir(mode=0o700)
    (f.state / "forge.db").write_bytes(b"invalid database header")
    peer = github.start(f)
    reply = peer.call("config.get")
    github.error(reply, "STORAGE")
    assert not reply["error"]["retryable"]
    peer.close()


def database_contention(f):
    w = Workflow(f)
    w.auto = False
    w.step()
    item, = w.pending()["items"]
    args = w.instructions(item)
    # Hold SQLite's locking range directly, leaving Forge's writer.lock free.
    with w.db.open("r+b") as db:
        fcntl.lockf(db, fcntl.LOCK_EX, 512, 0x40000000)
        for reply in (github.scan(w.peer, "locked"), w.peer.call("config.get"),
                      w.peer.call("run", trigger="reconcile", dryRun=False, key="tick"),
                      w.peer.call("work.list", view="pending"), w.peer.call("work.decide", **args)):
            github.error(reply, "BUSY")
            assert reply["error"]["retryable"] and reply["error"]["retryAfterMs"] > 0
    assert w.pending()["items"] == [item]
    github.ok(w.peer.call("work.decide", **args))
    assert not w.pending()["items"]
    rows(f, "pragma user_version=999")
    github.error(w.peer.call("config.get"), "STORAGE")
    w.peer.close()


def race_decision(f):
    w = Workflow(f)
    w.auto = False
    w.step()
    item, = w.pending()["items"]
    args = w.instructions(item)
    other = w.connect()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(lambda p: github.ok(p.call("work.decide", **args)), [w.peer, other]))
    assert receipts[0] == receipts[1] and not w.pending()["items"]
    other.close()
    w.step()
    w.step()
    assert github.ok(w.peer.call("work.decide", **dict(reversed(list(args.items()))))) == receipts[0]
    github.error(w.peer.call("work.decide", **dict(args, priority=1)), "CONFLICT")
    one_turn(w)


def lost_reply(f):
    w = Workflow(f)
    w.auto = False
    w.step()
    item, = w.pending()["items"]
    args = w.instructions(item)
    w.peer.send(dict(v=2, id="d99", op="work.decide", cap=w.peer.cap, args=dict(projectId="p1", **args)))
    assert select.select([w.peer.p.stdout], [], [], 15)[0]
    w.peer.p.stdin.close()
    w.peer.p.wait(timeout=15)
    w.peer = w.connect()
    assert not w.pending()["items"]
    w.decide(args)
    assert w.step()["started"] == 1
    w.step()
    one_turn(w)


def replaced_tree(f):
    w = Workflow(f)
    w.step()
    w.step()
    w.deck.data["reject"] = {"session.create": "BUSY"}
    w.step()
    path = Path(f.cli("list")[0]["path"])
    saved = path.rename(path.with_suffix(".saved"))
    path.mkdir()
    (path / ".git").write_bytes((saved / ".git").read_bytes())
    w.change("update workflow set due=0")
    w.deck.data["reject"] = {}
    w.step()
    assert w.state() == [("attention", 0)] and w.deck.calls.count("session.create") == 1
    w.peer.close()


def release_args(w, reason):
    work, operation = rows(w.f, "select work_id,operation_key from attempts where outcome='unknown'")[0]
    held = github.ok(w.peer.call("work.inspect", workId=work))["heldRequest"]
    assert held["operationKey"] == operation and held["reason"] == reason
    return dict(workId=work, operationKey=operation, expectedState="attention", expectedRevision=held["revision"],
                noSessionRunning=True, key="release")


def rebind_held(f):
    w = Workflow(f, manualPublication=True)
    w.step()
    w.step()
    w.step(lose="session.create")
    github.ok(w.peer.call("work.create", **manual))
    before = rows(f, "select id,record from worktrees")
    assert before
    w.replace_host()
    w.crash_after_commit("host.rebind", key="move")
    result = github.ok(w.peer.call("host.rebind", key="move"))
    assert result["revision"] == 3 and not result["enabled"] and result["config"]["manualPublication"]
    github.error(w.peer.call("work.create", **dict(manual, key="other")), "APPROVAL_REQUIRED")
    w.step()
    assert not w.deck.calls
    held = release_args(w, "deck_host_changed")
    github.ok(w.peer.call("enabled.set", key="again", expectedRevision=3, enabled=True))
    w.step()
    assert not w.deck.calls
    assert rows(f, "select id,record from worktrees") == before
    assert sorted(w.state()) == [("attention", 1), ("queued", 0)]
    github.error(w.peer.call("work.release", **held), "STALE")
    github.ok(w.peer.call("work.release", **release_args(w, "deck_host_changed")))
    w.step()
    assert sorted(w.state()) == [("detached", 0), ("preparing", 1)]
    w.peer.close()


def rebind_waiting(f):
    rebind_running(f, waiting=True)


def rebind_running(f, waiting=False):
    w = Workflow(f)
    for _ in range(3):
        w.step()
    assert w.state() == [("working", 1)]
    if waiting:
        w.deck.data.update(phase="waiting_approval")
        w.step()
        assert w.state() == [("waiting_user", 1)]
    # Legacy settings can still be verified from the recorded session host.
    w.change("update automation set binding=substr(binding,instr(binding,':')+1)")
    w.replace_host()
    assert w.peer.call("config.get")["error"]["message"] == "deck_host_changed"
    github.ok(w.peer.call("host.rebind", key="move"))
    github.ok(w.peer.call("enabled.set", key="again", expectedRevision=3, enabled=True))
    w.change("update workflow set due=0")
    result = w.step()
    assert w.state() == [("waiting_user" if waiting else "attention", 1)] and not w.deck.calls
    assert "nextWakeAt" not in result and result["actions"][0]["detail"] == "deck_host_changed"
    w.peer.close()


def changed_create(f):
    w = Workflow(f)
    w.step()
    w.step()
    w.step(lose="session.create")
    w.changed_host()
    args = release_args(w, "deck_host_changed")
    github.ok(w.peer.call("work.release", **args))
    assert w.state() == [("detached", 0)]
    github.error(w.peer.call("config.get"), "UNAUTHORIZED")
    w.peer.close()


def changed_turn(f):
    w = Workflow(f, scan=False, manualPublication=True)
    github.ok(w.peer.call("work.create", **manual))
    host = w.deck.data["host"]
    w.step()
    w.step()
    w.step(lose="session.send")
    w.changed_host()
    args = release_args(w, "deck_host_changed")
    calls = w.deck.calls.copy()
    result = github.ok(w.peer.call("work.release", **args))
    assert w.state() == [("detached", 0)]
    w.peer.close()
    w.deck.data["host"] = host
    w.peer = w.connect()
    assert github.ok(w.peer.call("work.release", **args)) == result
    w.step()
    assert w.deck.calls == calls
    github.ok(w.peer.call("cleanup.plan", workId=args["workId"]))
    w.peer.close()


def unknown_operation(f):
    w = Workflow(f, manualPublication=True)
    w.step()
    w.step()
    w.step(lose="session.create")
    w.deck.data["lookup"] = dict(state="absent", operation="session.send")
    try:
        w.step()
    except AssertionError:
        assert w.peer.p.wait(timeout=5) != 0
    else:
        raise AssertionError("accepted absent for another operation")
    assert rows(f, "select kind from attempts where outcome='unknown'") == [("session.create",)]
    w.peer = w.connect()
    w.deck.data["lookup"] = dict(state="unknown", operation="session.create")
    result = w.step()
    assert "nextWakeAt" not in result and result["actions"][0]["detail"] == "operation_unknown"
    assert w.state() == [("attention", 1)], w.state()
    assert rows(f, "select reason from work_items") == [("operation_unknown",)]
    w.step()
    assert w.deck.calls.count("operation.get") == 2 and w.deck.calls.count("session.create") == 1
    args = release_args(w, "operation_unknown")
    work = args["workId"]
    github.error(w.peer.call("work.resume", key="resume", workId=work, expectedState="attention",
                             expectedRevision=2), "STALE")
    github.error(w.peer.call("cleanup.plan", workId=work), "UNSAFE")
    github.ok(w.peer.call("work.create", **manual))
    for _ in range(3):
        w.step()
    assert w.state() == [("attention", 1), ("queued", 0)], w.state()
    for change in [dict(operationKey="wrong"), dict(expectedState="working"), dict(expectedRevision=1)]:
        github.error(w.peer.call("work.release", **(args | change)), "STALE")
    github.error(w.peer.call("work.release", **(args | dict(noSessionRunning=False))), "INVALID")
    github.error(w.peer.call("work.release", **{k: v for k, v in args.items() if k != "noSessionRunning"}), "INVALID")
    w.change("""insert into attempts(operation_key,work_id,kind,expected,outcome,started)
                select 'push',work_id,'git.push','','intent',0 from attempts where outcome='unknown'""")
    github.error(w.peer.call("work.release", **args), "STALE")
    assert w.state() == [("attention", 1), ("queued", 0)]
    w.change("update attempts set outcome='confirmed' where operation_key='push'")
    github.ok(w.peer.call("enabled.set", key="disable", enabled=False, expectedRevision=2))
    github.error(w.peer.call("work.release", **args), "STALE")
    args = release_args(w, "operation_unknown")
    w.crash_after_commit("work.release", **args)
    assert w.state() == [("detached", 0), ("queued", 0)]
    assert rows(f, "select outcome,finished is not null from attempts where kind='session.create'") == [("abandoned", 1)]
    assert github.ok(w.peer.call("work.release", **args)) == dict(workId=work, state="detached")
    github.error(w.peer.call("work.release", **(args | dict(operationKey="other"))), "CONFLICT")
    github.error(w.peer.call("work.release", **(args | dict(key="again"))), "STALE")
    info = github.ok(w.peer.call("work.inspect", workId=work))
    assert "heldRequest" not in info and Path(info["worktree"]["path"]).is_dir()
    github.ok(w.peer.call("enabled.set", key="enable-again", enabled=True, expectedRevision=3))
    assert w.step()["started"] == 1
    assert w.state() == [("detached", 0), ("preparing", 1)]
    assert w.deck.calls.count("operation.get") == 2 and w.deck.calls.count("session.create") == 1
    (Path(info["worktree"]["path"]) / "a").write_text("retain until confirmed")
    plan = github.ok(w.peer.call("cleanup.plan", workId=work))
    cleanup = dict(key="clean", planId=plan["planId"], observedDigest=plan["observedDigest"])
    github.error(w.peer.call("cleanup.apply", **cleanup), "UNSAFE")
    github.ok(w.peer.call("cleanup.apply", **cleanup, confirmation=plan["risks"][0]["discard"]))
    assert github.ok(github.scan(w.peer, "rescan"))["queued"] == 0
    assert rows(f, "select work_id from issues where issue is not null") == [(work,)]
    w.peer.close()


def planning(f):
    w = Workflow(f)
    w.auto = False
    w.step()
    item, = w.pending()["items"]
    args = w.instructions(item)
    work = item["workId"]
    for bad in (dict(action="fix"), dict(extra=True), dict(evidenceIds=["I_fake"]),
                dict(likelyPaths=["../outside"]), dict(dependencies=[work]), dict(priority=4),
                dict(instructions=[]), dict(acceptance=[]), dict(action="ask_user"), dict(needsUser=True)):
        github.error(w.peer.call("work.decide", **dict(args, **bad)), "INVALID")
        assert w.pending()["items"] == [item]
    for action in ("wait", "ask_user"):
        for i in range(3 if action == "wait" else 1):
            item, = w.pending()["items"]
            w.decide(dict(workId=work, decisionId=item["decisionId"], action=action, reason="clarify scope"))
            assert not w.pending()["items"]
            if w.state() == [("queued", 0)]:
                assert rows(f, "select due from workflow")[0][0] > 0
                w.change("update workflow set due=0")
                w.step()
                assert item != w.pending()["items"][0]
        assert w.state() == [("attention", 0)]
        assert w.step(op="work.resume", workId=work, expectedState="attention")["state"] == "queued"
        w.step()
    w.peer.close()


def mention(f):
    w = Workflow(f, "mention")
    assert w.scan["actions"][0]["reason"] == "review_mention"
    args = dict(key="approve", expectedRevision=2, issueId="I_1", number=1)
    receipt = github.ok(w.peer.call("issue.approve", **args))
    assert github.ok(w.peer.call("issue.approve", **args)) == receipt
    w.step()
    assert rows(f, "select mentions from workflow") == [('["U_other"]',)]
    w.mode.write_text("another")
    w.step()
    w.step()
    assert w.state() == [("attention", 0)] and not f.cli("list")
    github.error(w.peer.call("work.resume", key="bypass", workId=receipt["workId"],
                             expectedState="attention", expectedRevision=2), "APPROVAL_REQUIRED")
    revise(w)
    again = github.ok(w.peer.call("issue.approve", **dict(args, key="approve-again", expectedRevision=4)))
    assert again["workId"] == receipt["workId"] and w.state() == [("preparing", 1)]
    w.peer.close()


def interrupted(f):
    w = Workflow(f)
    w.step()
    w.step()
    w.step()
    work, = w.deck.data["sessions"]
    w.deck.interrupt(False)
    w.step()
    assert w.state() == [("attention", 1)]
    github.error(w.peer.call("cleanup.plan", workId=work), "UNSAFE")
    w.deck.interrupt()
    w.step()
    assert w.state() == [("attention", 0)]
    w.deck.data.update(interrupted=False, phase="running", stopped=False)
    assert w.step(op="work.resume", workId=work, expectedState="attention")["state"] == "working"
    assert rows(f, "select command from workflow") == [("user",)]
    w.deck.data.update(last="another")
    w.step()
    assert w.state() == [("attention", 1)]
    github.ok(w.peer.call("enabled.set", key="off", enabled=False, expectedRevision=2))
    w.deck.data.update(phase="completed", stopped=True)
    w.step()
    assert w.state() == [("attention", 0)] and len(w.deck.data["turns"]) == 1
    w.peer.close()


def edited(f):
    w = Workflow(f)
    w.step()
    w.step()

    def edit(name, args):
        if name == "session.create":
            w.mode.write_text("edited")

    w.step(hook=edit)
    assert w.state() == [("queued", 0)] and not w.deck.data["turns"]
    w.step()
    assert len(w.decided) == 2
    w.step()

    def turn(name, args):
        if name == "session.send":
            assert "edited" in args["instructions"] and "SYNTHETIC_VALUE" not in args["instructions"]

    w.step(hook=turn)
    assert w.state() == [("working", 1)] and len(w.deck.data["sessions"]) == 1
    w.peer.close()


def disabled(f):
    w = Workflow(f)
    w.step()
    w.step()

    def disable(name, args):
        if name == "session.create":
            github.error(w.peer.call("enabled.set", key="nested", enabled=False, expectedRevision=2), "BUSY")
            other = w.connect()
            github.ok(other.call("enabled.set", key="off", enabled=False, expectedRevision=2))
            other.close()

    w.step(hook=disable)
    w.step()
    assert not w.deck.data["turns"]
    w.peer.close()


def approval_required(f):
    w = Workflow(f)
    w.deck.data["reject"] = {"session.send": "APPROVAL_REQUIRED"}
    w.step()
    w.step()
    w.step()
    assert w.state() == [("attention", 0)] and not w.deck.data["turns"]
    assert w.deck.calls.count("session.send") == 1
    w.peer.close()


def denied(f):
    w = Workflow(f)
    (f.repo / "secret").write_text("manual only")
    cli.approve(f, ["secret"], unattended=True)
    w.step()
    w.step()

    def deny(name, args):
        if name == "session.create":
            w.mode.write_text("closed")

    w.step(hook=deny)
    assert w.state() == [("detached", 0)] and not w.deck.data["turns"]
    assert not (Path(f.cli("list")[0]["path"]) / "secret").exists()
    w.peer.close()


def preparations(f):
    w = Workflow(f, "multiple")
    w.step()
    w.step()
    f.git("branch", "deck/issue-1-forge")
    for n in range(3):
        w.change("update workflow set due=0")
        w.step()
        if n < 2:
            assert w.state() == [("preparing", 1), ("queued", 0)]
    assert w.state() == [("attention", 0), ("preparing", 1)]
    assert not f.cli("list")
    w.peer.close()


def crash_tree(f, probe):
    w = Workflow(f, binary=probe)
    for _ in range(6):
        if w.state() == [("preparing", 1)]:
            break
        w.step()
    assert w.state() == [("preparing", 1)], w.state()
    w.peer.close()
    (f.repo / ".git/automatic").unlink()
    w.binary = probe
    w.peer = w.connect()
    try:
        result = w.step()
    except AssertionError:
        assert w.peer.p.wait(timeout=3) == -9
    else:
        raise AssertionError(("expected worktree crash", w.state(), result))
    assert w.state() == [("preparing", 1)]
    w.peer = w.connect()
    w.step()
    assert w.state() == [("working", 1)]
    assert len(f.cli("list")) == len(w.deck.data["sessions"]) == 1
    w.peer.close()



def revise(w, change=False):
    if change:
        config = github.ok(w.peer.call("config.get"))["config"]
        github.ok(w.peer.call("config.set", key="new", expectedRevision=2, config=dict(config, intervalMinutes=45)))
    else:
        github.ok(w.peer.call("enabled.set", key="pause", expectedRevision=2, enabled=False))
    w.step()
    github.ok(w.peer.call("enabled.set", key="reenable", expectedRevision=3, enabled=True))


def one_turn(w):
    assert w.state() == [("working", 1)]
    assert len(w.f.cli("list")) == len(w.deck.data["sessions"]) == len(w.deck.data["turns"]) == 1
    assert w.deck.calls.count("session.create") == 1
    w.peer.close()


def toggle_queued(f):
    w = Workflow(f)
    revise(w)
    assert w.step().get("nextWakeAt") and len(w.decided) == 1
    w.step()
    w.step()
    one_turn(w)


def toggle_reserved(f):
    w = Workflow(f)
    w.step()
    w.step()
    revise(w)
    assert w.state() == [("queued", 0)], w.state()
    assert w.step()["started"] == 1
    w.step()
    assert len(w.decided) == 1
    one_turn(w)


def changed_before(f):
    w = Workflow(f)
    w.step()
    revise(w, True)
    w.step()
    assert len(w.decided) == 2 and not f.cli("list"), w.deck.calls
    w.peer.close()


def changed_after(f):
    w = Workflow(f)
    w.step()
    w.step()
    w.step(lose="session.create")
    revise(w, True)
    result = w.step()
    assert w.state() == [("attention", 0)], w.state()
    assert result["actions"][0]["detail"] == "Configuration changed" and not w.deck.data["turns"]
    w.step(op="work.resume", workId=w.deck.data["sessions"][0], expectedState="attention")
    for _ in range(2):
        if w.state() != [("working", 1)]:
            w.step()
    one_turn(w)


def unreadable(f):
    w = Workflow(f, "multiple")
    w.mode.write_text("first_unreadable")
    result = w.step()
    plans = rows(f, "select plan!='' from workflow order by rowid")
    assert plans == [(0,), (1,)], plans
    assert result["actions"][0]["issueId"] == "I_1" and result["actions"][0]["detail"]
    assert f.cli("status", result["actions"][0]["workId"])["reason"]
    assert w.step()["started"] == 1
    assert w.state() == [("queued", 0), ("preparing", 1)]
    w.peer.close()


def known_work(f):
    w = Workflow(f, "multiple")
    second = rows(f, "select work_id from issues where number=2")[0][0]
    w.auto = False
    w.step()
    first, = w.pending()["items"]
    data = github.ok(w.peer.call("work.context", workId=first["workId"]))
    assert data["knownWork"] == [dict(workId=second, number=2)]
    w.step()
    page = w.pending(limit=1)
    next_page = w.pending(limit=1, cursor=page["nextCursor"])
    assert page["items"] == [first] and next_page["items"][0]["workId"] == second
    assert page["fingerprint"] == next_page["fingerprint"]
    w.peer.close()


def deferred_session(f):
    w = Workflow(f)
    w.step()
    w.step()
    w.step(hook=lambda name, args: w.mode.write_text("truncated"))
    work, = w.deck.data["sessions"]
    assert github.ok(w.peer.call("work.inspect", workId=work))["reason"]
    for _ in range(2):
        w.change("update workflow set due=0")
        w.step()
    assert w.state() == [("queued", 0)], w.state()
    assert f.cli("status", work)["state"] == "clean"
    w.mode.write_text("ok")
    w.change("update workflow set due=0")
    w.step()
    w.step()
    one_turn(w)


def pending_changes(f):
    w = Workflow(f)
    w.auto = False
    w.step()
    initial = w.pending()
    args = w.instructions(initial["items"][0])
    w.change("update workflow set due=0")
    w.step()
    assert w.pending() == initial and w.state() == [("queued", 0)]
    w.mode.write_text("edited")
    w.change("update workflow set due=0")
    w.step()
    edited, = w.pending()["items"]
    assert edited["workId"] == args["workId"] and edited["decisionId"] != args["decisionId"]
    github.error(w.peer.call("work.decide", **args), "STALE")
    args = w.instructions(edited)
    github.ok(w.peer.call("enabled.set", key="off", expectedRevision=2, enabled=False))
    assert not w.pending()["items"]
    github.error(w.peer.call("work.decide", **args), "DISABLED")
    github.ok(w.peer.call("enabled.set", key="on", expectedRevision=3, enabled=True))
    w.step()
    assert w.pending()["items"][0]["decisionId"] != args["decisionId"]
    github.error(w.peer.call("work.decide", **args), "STALE")
    w.peer.close()


def limited_turn(f):
    w = Workflow(f)
    w.deck.data["reject"] = {"session.send": "RATE_LIMITED"}
    w.step()
    w.step()
    for _ in range(3):
        w.change("update workflow set due=0")
        w.step()
    assert w.state() == [("queued", 0)], w.state()
    assert rows(f, "select preparations from workflow") == [(0,)]
    w.deck.data["reject"].clear()
    w.change("update workflow set due=0")
    w.step()
    w.step()
    one_turn(w)


def git_outage(f):
    w = Workflow(f)
    for _ in range(3):
        w.step()
    tree, = f.cli("list")
    (Path(tree["path"]) / "a").write_text("changed")
    w.deck.data.update(phase="completed", stopped=True)
    target = f.repo / ".git/objects" / tree["head"][:2] / tree["head"][2:]
    saved = target.rename(target.with_name("away"))
    for attempt in range(3):
        w.change("update workflow set due=0")
        result = w.step()
        expected = "working" if attempt < 2 else "attention"
        assert w.state() == [(expected, 0)], w.state()
        assert result["actions"][0]["detail"]
    saved.rename(target)
    w.step(op="work.resume", workId=tree["id"], expectedState="attention")
    if w.state() == [("working", 0)]:
        w.step()
    assert w.state() == [("publishing", 0)] and len(w.deck.data["turns"]) == 1
    w.peer.close()


manual = dict(title="--help", task="Build this\nCloses #77\x1b", key="manual", openPr=True, dryRun=False)


def manual_creation(f):
    w = Workflow(f, scan=False)
    p = w.peer
    github.error(p.call("work.create", **manual), "APPROVAL_REQUIRED")
    assert not w.state() and not rows(f, "select key from rpc_receipts where key='manual'")
    config = github.ok(p.call("config.get"))["config"]
    config["manualPublication"] = True
    github.ok(p.call("config.set", config=config, expectedRevision=1, key="grant"))
    w.crash_after_commit("work.create", **manual)
    p = w.peer
    saved, = rows(f, "select result from rpc_receipts where key='manual'")
    task = github.ok(p.call("work.create", **manual))
    assert task == json.loads(saved[0]) and task["state"] == "queued"
    assert w.state() == [("queued", 0)]
    github.error(p.call("work.create", **dict(manual, task="other")), "CONFLICT")
    github.error(p.call("work.create", **dict(manual, openPr=False)), "CONFLICT")
    item, = github.ok(p.call("status"))["items"]
    assert item["id"] == task["workId"] and item["state"] == "queued" and "number" not in item
    w.step()
    w.step()
    assert w.state() == [("preparing", 1)]
    config["manualPublication"] = False
    github.ok(p.call("config.set", config=config, expectedRevision=2, key="revoke"))
    w.step()
    assert w.state() == [("queued", 0)] and not w.deck.data["turns"]
    p.close()


def manual_pause(f):
    w = Workflow(f, scan=False, manualPublication=True)
    github.ok(w.peer.call("enabled.set", key="start", expectedRevision=1, enabled=True))
    github.ok(w.peer.call("work.create", **manual))
    w.step()
    w.step()
    assert w.state() == [("preparing", 1)]
    github.ok(w.peer.call("enabled.set", key="pause", expectedRevision=2, enabled=False))
    assert w.state() == [("preparing", 1)]
    for _ in range(3):
        w.step()
    assert w.state() == [("working", 1)]
    assert len(w.deck.data["turns"]) == 1
    w.peer.close()


def manual_policy(f):
    w = Workflow(f, scan=False, manualPublication=True)
    github.ok(w.peer.call("work.create", **manual))
    w.step()
    w.peer.close()
    p = Peer(f, w.binary, host=w.deck.data["host"])
    p.hello["args"]["scope"]["revision"] = 2
    p.start()
    w.peer = p
    github.ok(p.call("enabled.set", key="off", expectedRevision=1, enabled=False))
    github.error(p.call("work.create", **dict(manual, key="next")), "STALE")
    assert "nextWakeAt" not in w.step()
    assert w.state() == [("queued", 0)]
    p.close()


def mixed_capacity(f):
    w = Workflow(f, manualPublication=True, capacity=2)
    github.ok(w.peer.call("work.create", **manual))
    for _ in range(5):
        w.step()
        assert sum(slot for _, slot in w.state()) <= 1
    assert sorted(w.state()) == [("queued", 0), ("working", 1)]
    assert all(plan for plan, in rows(f, "select plan from workflow"))
    w.peer.close()


corrections = [upgrade_holds, released_other_host, damaged_database, database_contention, revoked_running, reapproved_running, reassigned_running, cancelled_after_reassignment, rebind_waiting, rebind_running, rebind_held, manual_creation, manual_pause, manual_policy, mixed_capacity, replaced_tree, race_decision, lost_reply, changed_create, changed_turn, unknown_operation, schema_five, schema_six, limited_turn, deferred_session, changed_after, toggle_reserved, git_outage,
               toggle_queued, unreadable, pending_changes, changed_before, known_work]


if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        list(pool.map(cli.run, [*corrections, publish, approval_required, mention, interrupted, edited, disabled, denied, preparations, planning]))
