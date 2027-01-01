"""Exercise the private pipe contract with real worktrees."""
import fcntl
import json
import sqlite3
import os
import secrets
import subprocess
import select
import signal
import time
from pathlib import Path
import cli
import contract
import ledger


class Peer:
    def __init__(self, f, binary=cli.BIN, host="h1", dry=False, env=None, project="p1"):
        self.launch = dict(f=f, binary=binary, host=host, dry=dry, env=env, project=project)
        self.used = time.monotonic()
        self.cap = secrets.token_hex(32)
        self.p = subprocess.Popen([binary, "rpc", "--state-dir", f.state,
                                   "--project-id", project, "--project", f.repo],
                                  stdin=-1, stdout=-1, stderr=-1, start_new_session=True,
                                  env={"PATH": f.env["PATH"], "HOME": f.env["HOME"], **(env or {})})
        self.hello = dict(v=2, id="d1", op="hello", args=dict(
            min=2, max=2, nonce="n1", cap=self.cap, hostId=host,
            scope=dict(project=project, mode="work", revision=1), dryRun=dry))
        self.seq = 1

    def send(self, frame):
        self.p.stdin.write(json.dumps(frame).encode() + b"\n")
        self.p.stdin.flush()

    # Forge enforces the real deadlines. This limit only catches a hang, and
    # another build can hold a disk flush for several seconds.
    def receive(self, timeout=30):
        start = time.monotonic()
        if not select.select([self.p.stdout], [], [], timeout)[0]:
            os.killpg(self.p.pid, signal.SIGKILL)
            self.p.wait()
            raise TimeoutError("outcome unknown")
        data = self.p.stdout.readline(1048578)
        if not data:
            code = self.p.wait(timeout=5)
            raise AssertionError(("connection closed", round(time.monotonic()-start, 2), code, self.p.stderr.read(256)))
        assert data.endswith(b"\n"), data[:20]
        self.used = time.monotonic()
        return json.loads(data)

    # Forge closes a connection that stays idle for ten seconds. A slow disk
    # can use that up between two calls, so reconnect as Deck would.
    def refresh(self):
        if time.monotonic() - self.used < 5:
            return
        self.p.kill()
        self.p.communicate()
        hello = self.hello["args"]
        Peer.__init__(self, **self.launch)
        self.hello["args"] = dict(hello, cap=self.cap)
        self.start()

    def start(self):
        contract.frame(self.hello)
        self.send(self.hello)
        frame = self.receive()
        contract.frame(frame, "hello")
        assert frame["result"]["nonce"] == "n1"
        if Path("/proc/self/fd").exists():
            for name in ("cmdline", "environ"):
                assert self.cap.encode() not in Path(f"/proc/{self.p.pid}/{name}").read_bytes()
        return frame["result"]["features"]

    def call(self, op, **args):
        self.refresh()
        self.seq += 1
        request = dict(v=2, id=f"d{self.seq}", cap=self.cap, op=op,
                       args={"projectId": "p1", **args})
        self.send(request)
        reply = self.receive()
        contract.frame(reply, op)
        if reply["ok"]:
            contract.frame(request)
        assert reply["id"] == request["id"]
        return reply

    def close(self):
        out, err = self.p.communicate(timeout=5)
        assert not out and not err and self.p.returncode == 0, (out, err)


create = dict(title="test", task="task", key="k1", openPr=False, dryRun=False)


def framing(f):
    for bad in [b"x"*1048577, b'{"a":"\xff"}\n', b'{"args":[{"x":1,"\\u0078":2}]}\n',
                b"{}\n", b'{"v":2,"op":"work.create","args":{}}\n']:
        peer = Peer(f)
        out, err = peer.p.communicate(bad, timeout=4)
        assert not out and 0 < len(err) < 256 and peer.p.returncode, err
        assert b"protocol" in err, err
    assert not f.state.exists()


def authorization(f):
    peer = Peer(f)
    peer.start()
    assert peer.call("work.create", **create, projectId="../x")["error"]["code"] == "UNAUTHORIZED"
    peer.close()
    assert not f.state.exists()
    peer = Peer(f)
    peer.start()
    peer.send(dict(v=2, id="d2", cap=peer.cap, op="work.create",
                   args=dict(create, projectId="p1", task=peer.cap)))
    assert peer.p.wait(timeout=4)
    assert not f.state.exists()


def replay(f):
    peer = Peer(f)
    peer.start()
    work = peer.call("work.create", **create)["result"]
    peer.close()
    peer = Peer(f)
    peer.start()
    assert peer.call("work.create", **dict(reversed(list(create.items()))))["result"] == work
    assert peer.call("work.create", **{**create, "task": "other"})["error"]["code"] == "CONFLICT"
    peer.close()
    assert len(f.cli("list")) == 1


def operations(f):
    peer = Peer(f)
    assert set(peer.start()) == set(contract.schema["forge"]) - {"hello"}
    golden = [json.loads(s) for s in (contract.root / "protocol-v2.jsonl").read_text().splitlines()]
    assert peer.call("work.inspect", workId="w") == golden[4]
    assert peer.call("work.list", view="pending")["result"]["items"] == []
    for invalid in (dict(view="unknown"), dict(view="all", limit=101), dict(view="all", cursor="bad")):
        assert peer.call("work.list", **invalid)["error"]["code"] == "INVALID"
    feedback = next(m["args"] for m in golden if m["id"] == "d953" and "args" in m)
    assert peer.call("work.decide", **feedback)["error"]["code"] == "UNSUPPORTED"
    duplicate = dict(feedback, dispositions=feedback["dispositions"]*2)
    assert peer.call("work.decide", **duplicate)["error"]["code"] == "INVALID"
    assert peer.call("other")["error"]["code"] == "UNSUPPORTED"
    assert peer.call("work.create", **{**create, "openPr": True})["error"]["code"] == "NOT_FOUND"
    assert not (f.state / "forge.db").exists()
    assert peer.call("work.create", **create, extra=True)["error"]["code"] == "INVALID"
    work = peer.call("work.create", **create)["result"]
    work_id = work["workId"]
    start = time.monotonic()
    status = peer.call("status")["result"]
    assert 4.9 < time.monotonic() - start < 10 and status["items"][0]["id"] == work_id
    assert peer.call("work.inspect", workId=work_id)["result"]["worktree"]["state"] == "clean"
    plan = peer.call("cleanup.plan", workId=work_id)["result"]
    args = dict(key="delete", planId=plan["planId"], observedDigest=plan["observedDigest"])
    (Path(work["path"]) / "a").write_text("dirty")
    assert peer.call("cleanup.apply", **args)["error"]["code"] == "UNSAFE"
    plan = peer.call("cleanup.plan", workId=work_id)["result"]
    args.update(planId=plan["planId"], observedDigest=plan["observedDigest"])
    assert peer.call("cleanup.apply", **args)["error"]["code"] == "UNSAFE"
    args.update(confirmation=plan["risks"][0]["discard"])
    removed = peer.call("cleanup.apply", **args)["result"]
    assert removed["removed"] == [work_id]
    peer.close()
    again = Peer(f)
    again.start()
    assert again.call("cleanup.apply", **args)["result"] == removed
    assert again.call("work.create", **create)["result"] == work
    again.close()
    for file in f.state.glob("forge.db*"):
        assert peer.cap.encode() not in file.read_bytes()


def handshake(f):
    for version in (1, 99):
        p = Peer(f)
        p.hello.update(v=version)
        p.hello["args"].update(min=version,max=version)
        p.send(p.hello)
        out, err = p.p.communicate(timeout=4)
        assert not out and p.p.returncode and b"update Deck" in err and not f.state.exists()
    for tweak in (dict(min=1,max=1), dict(min=2, max=3), dict(max=0), dict(scope=dict(project="foreign", mode="work", revision=1)),
                  dict(extra=True), dict(cap="")):
        p = Peer(f)
        p.hello["args"].update(tweak)
        p.send(p.hello)
        out, err = p.p.communicate(timeout=4)
        assert not out and p.p.returncode and p.cap.encode() not in err
    p = Peer(f)
    p.start()
    p.send(dict(v=2, id="d2", ok=True, result={}))
    assert p.p.wait(timeout=3)
    p = Peer(f)
    p.start()
    p.p.stdin.write(b'{"v":2,"id":"d2","op":"run","cap":"' + p.cap.encode() +
                    b'","args":{"a":[{"a":1,"\\u0061":2}]}}\n')
    p.p.stdin.flush()
    assert p.p.wait(timeout=3)
    p = Peer(f)
    p.start()
    p.p.stdout.close()
    p.send(dict(v=2, id="d2", op="run", args={}, cap=p.cap))
    assert p.p.wait(timeout=4)
    for ident, valid in [("d1", True), ("d2", False), ("f1", True)]:
        p = Peer(f)
        p.start()
        p.send(dict(v=2, id=ident, op="work.create", args=dict(create, projectId="p1"),
                    cap=p.cap if valid else "bad"))
        out, err = p.p.communicate(timeout=4)
        assert not out and p.p.returncode and p.cap.encode() not in err
    p = Peer(f)
    p.hello["args"]["scope"]["mode"] = "read"
    assert "work.create" not in p.start()
    assert p.call("work.create", **create)["error"]["code"] == "UNAUTHORIZED"
    p.close()
    p = Peer(f, dry=True)
    p.start()
    assert p.call("work.create", **dict(create, dryRun=True))["result"]["state"] == "preview"
    p.close()
    assert not f.state.exists()


def deadline(f):
    p = Peer(f)
    p.p.stdin.write(b"{")
    p.p.stdin.flush()
    start = time.monotonic()
    assert p.p.wait(timeout=4) and 2.8 < time.monotonic() - start < 4
    assert not f.state.exists()


def oversized(f):
    p = Peer(f)
    hello = json.dumps(p.hello).encode()
    p.p.stdin.write(hello.ljust(1048576) + b"\n")
    p.p.stdin.flush()
    assert p.receive()["ok"]
    p.close()
    p = Peer(f)
    p.p.stdin.write(b"x" * 1048577)
    p.p.stdin.flush()
    assert p.p.wait(timeout=2)
    assert not f.state.exists()


def contention(f):
    work = f.create()
    peer = Peer(f)
    peer.start()
    plan = peer.call("cleanup.plan", workId=work["id"])["result"]
    apply = dict(key="delete", planId=plan["planId"], observedDigest=plan["observedDigest"])
    with (f.state / "writer.lock").open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        errors = [peer.call(op, **args)["error"] for op, args in (
            ("work.create", create), ("cleanup.plan", dict(workId=work["id"])), ("cleanup.apply", apply))]
        fcntl.flock(lock, fcntl.LOCK_UN)
    for err in errors:
        assert err["code"] == "BUSY" and err["retryable"] and err["outcome"] == "not_applied", errors
        assert 0 < err["retryAfterMs"] <= 60000
    assert peer.call("cleanup.apply", **apply)["ok"]
    peer.close()


def incomplete(f, probe):
    (f.repo / "secret").write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret"])
    (f.repo / ".git/inject").touch()
    peer = Peer(f, probe)
    peer.start()
    error = peer.call("work.create", **create)["error"]
    peer.close()
    peer = Peer(f)
    peer.start()
    replay = peer.call("work.create", **create)
    peer.close()
    item, = f.cli("list")
    assert item["state"] == "incomplete" and (Path(item["path"]) / "secret").read_bytes() == b"existing"
    assert error["outcome"] == "unknown", (error, replay)
    assert replay["result"] == dict(workId=item["id"], state="incomplete", branch=item["branch"], path=item["path"]), replay


def expired(f, probe):
    work = f.create()
    peer = Peer(f, probe)
    peer.start()
    plan = peer.call("cleanup.plan", workId=work["id"])["result"]
    (f.repo / ".git/expire").touch()
    args = dict(key="expire", planId=plan["planId"], observedDigest=plan["observedDigest"])
    for _ in range(2):
        assert peer.call("cleanup.apply", **args)["error"]["outcome"] == "not_applied"
    peer.close()
    assert Path(work["path"]).exists()


def unproven(f, probe):
    (f.repo / ".git/kill-intent").touch()
    peer = Peer(f, probe)
    peer.start()
    peer.send(dict(v=2, id="d2", op="work.create", cap=peer.cap, args=dict(create, projectId="p1")))
    assert peer.p.wait(timeout=5) == -9
    peer = Peer(f)
    peer.start()
    for _ in range(2):
        assert peer.call("work.create", **create)["error"]["outcome"] == "unknown"
    peer.close()
    item, = f.cli("list")
    assert not Path(item["path"]).exists()


def budget(f, probe):
    first, second = f.create(), f.create()
    (f.state / "budget").touch()
    peer = Peer(f, probe)
    peer.start()
    page = peer.call("status", limit=100)["result"]
    assert [x["id"] for x in page["items"]] == [first["id"]], page
    tail = peer.call("status", cursor=page["nextCursor"])["result"]
    assert tail["items"][0]["id"] == second["id"] and "nextCursor" not in tail
    inspect = peer.call("work.inspect", workId=second["id"])["result"]
    assert inspect["worktree"]["id"] == second["id"] and inspect["reason"]
    peer.close()


def upgrade(f):
    f.create()
    with sqlite3.connect(f.state / "forge.db") as db:
        ledger.schema_eight(db)
    ledger.rows(f, "drop table authored")
    ledger.rows(f, "drop table pending")
    ledger.rows(f, "drop table decisions")
    ledger.rows(f, "drop table workflow")
    ledger.rows(f, "drop table issues")
    ledger.rows(f, "drop table automation")
    ledger.rows(f, "drop table rpc_receipts")
    ledger.rows(f, "drop table delivery")
    ledger.rows(f, "pragma user_version=2")
    replay_peer = Peer(f)
    replay_peer.start()
    assert replay_peer.call("work.create", **create)["ok"]
    replay_peer.close()
    assert ledger.rows(f, "pragma user_version") == [(9,)]
    assert len(f.cli("list")) == 2


if __name__ == "__main__":
    import concurrent.futures
    contract.golden()
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(cli.run, (operations, deadline, framing, authorization, replay,
                                handshake, oversized, upgrade, contention)))

def crash_replay(f, probe):
    for op in ("work.create", "cleanup.apply"):
        if op == "work.create":
            args = create
        else:
            plan = peer.call("cleanup.plan", workId=item["workId"])["result"]
            args = dict(key="apply", planId=plan["planId"], observedDigest=plan["observedDigest"])
            peer.close()
        crash = Peer(f, probe)
        crash.start()
        crash.send(dict(v=2, id="d2", op=op, cap=crash.cap, args=dict(projectId="p1", **args)))
        assert crash.p.wait(timeout=8) == -9
        peer = Peer(f)
        peer.start()
        receipt = peer.call(op, **args)["result"]
        assert peer.call(op, **args)["result"] == receipt
        if op == "work.create":
            item = receipt
            assert len(f.cli("list")) == 1
        else:
            assert receipt["removed"] == [item["workId"]] and not f.cli("list")
            peer.close()
