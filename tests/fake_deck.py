"""One durable, single-threaded Deck host per temporary repository."""
import hashlib
import json
import os
import subprocess
import signal
import sys
from pathlib import Path
import secrets
import time

import contract
from rpc import Peer


class Deck:
    def __init__(self, fixture, binary, reset=False):
        self.f = fixture
        self.binary = binary
        self.file = fixture.repo.parent / "deck.json"
        if reset or not self.file.exists():
            self.data = dict(host=secrets.token_hex(16), receipts={}, sessions=[], turns=[],
                             revision=1, last=None, queued=[], handled=[], stopped=False)
            self.commit()
        self.data = json.loads(self.file.read_text())
        self.calls = []

    def commit(self):
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data))
        temp.replace(self.file)

    def interrupt(self, stopped=True):
        d = self.data
        d["stopped"] = stopped
        d["interrupted"] = True
        if not d["handled"] and not d["queued"]:
            d["queued"].append("user")
        if stopped:
            d["handled"].extend(d["queued"])
            d["queued"].clear()
            d["last"] = "user"
        self.commit()

    def handle(self, op, a):
        d = self.data
        if a.get("projectId", "p1") != "p1":
            raise ValueError("UNAUTHORIZED")
        if op == "profiles.list":
            return dict(profiles=[dict(id="agent", name="test", revision=1, available=True,
                                       coordinatorAvailable=True)])
        if op == "session.get":
            if a["sessionId"] != "s1" or a.get("commandId") not in (None, "c1", "user", d["last"]):
                raise ValueError("NOT_FOUND")
            phase = d.get("phase", "interrupted" if d.get("interrupted") else "running")
            return dict(sessionId="s1", workId=d["sessions"][0], phase=phase,
                        lastCommandId=d["last"], contractRevision=d["revision"],
                        pendingInput=bool(d["queued"]), activeAttempt=dict(stopped=d["stopped"]),
                        needsAttention=bool(d.get("interrupted")), canSubmit=bool(d["stopped"] and not d["queued"] and not d.get("interrupted")),
                        command=dict(id=a.get("commandId", d["last"]), phase=phase, outcome="unknown"))
        key = a["key"]
        saved = d["receipts"].get(key)
        if op == "operation.get":
            kind = "session.send" if key.startswith("turn:") else "session.create"
            if a.get("operation") != kind:
                raise ValueError("INVALID")
            if d.get("lookup"):
                return d["lookup"]
            if not saved:
                return dict(state="absent", operation=kind)
            result = saved["result"]
            record = dict(operation=saved["op"], state="accepted", result=result,
                          sessionId=result["sessionId"])
            if "commandId" in result:
                record.update(commandId=result["commandId"])
                if d.get("interrupted"):
                    record.update(state="interrupted")
            return record
        payload = hashlib.sha256(json.dumps([op, a], sort_keys=True).encode()).hexdigest()
        if saved:
            if saved["digest"] != payload:
                raise ValueError("CONFLICT")
            return saved["result"]
        if op == "model.analyze":
            output = dict(summary="fixture")
            if a["purpose"] == "feedback":
                data = json.loads(a["input"])
                contract.validate(data, "FeedbackInput")
                feedback = data["untrustedFeedback"]
                self.feedback = feedback["findings"]
                assert feedback["paths"] == ["a"] and len(a["input"].encode()) <= 32768
                output.update(decision="fix", instructions=["correct the defect"], acceptance=["tests pass"],
                              priority=0, dependencies=[], likelyPaths=["a"], needsUser=False, reason="",
                              evidenceIds=[item["id"] for item in feedback["findings"]])
                output.update(d.get("feedback", {}))
            if a["purpose"] == "planning":
                data = json.loads(a["input"])
                issue = data.get("untrustedIssue") or data["untrustedTask"]
                if "untrustedTask" in data:
                    assert issue["body"] == "Build this\nCloses #77" and issue["title"] == "--help"
                assert "\x1b" not in issue["body"]
                output.update(decision="proceed", instructions=["implement"], acceptance=["test"], priority=2,
                              dependencies=[], likelyPaths=[], evidenceIds=[issue.get("issueId") or issue["workId"]], needsUser=False, reason="")
                output.update(d.get("proposal", {}))
            result = dict(analysisId="a1", output=output)
        elif op == "session.create":
            path = Path(a["worktreePath"])
            admin = self.f.repo / ".git/worktrees" / a["workId"]
            if (path.resolve() != path or self.f.state / "worktrees" not in path.parents
                    or a.get("rootIdentity") != str(path.stat().st_ino)
                    or a.get("commonIdentity") != str((self.f.repo / ".git").stat().st_ino)
                    or path.name != a["workId"] or admin.is_symlink()
                    or (path / ".git").read_text() != f"gitdir: {admin}\n"
                    or (admin / "gitdir").read_text() != f"{path}/.git\n"
                    or self.f.git("branch", "--show-current", cwd=path).decode().rstrip() != a["branch"]
                    or self.f.git("rev-parse", "HEAD", cwd=path).decode().rstrip() != a["baseOid"]
                    or a["profileId"] != "agent" or a["profileRevision"] != 1):
                raise ValueError("UNAUTHORIZED")
            d["sessions"].append(a["workId"])
            result = dict(sessionId="s1", executionProjectId="e1", contractRevision=d["revision"], created=True)
        elif op == "session.send":
            if (a["sessionId"] != "s1" or a["workId"] not in d["sessions"]
                    or a["expectedContractRevision"] != d["revision"]
                    or a["expectedLastCommandId"] != d["last"] or d["queued"]):
                raise ValueError("STALE")
            d["turns"].append(key)
            d["last"] = f"c{len(d['turns'])}"
            if len(d["turns"]) > 1:
                assert a["kind"] == "followup" and ":fix:" in key and "untrustedFeedback" in a["instructions"]
                d.update(stopped=False, phase="running")
            result = dict(commandId=d["last"], sessionId="s1", phase="queued",
                          acceptedAt=1000, duplicate=False)
        else:
            raise ValueError("UNSUPPORTED")
        d["receipts"][key] = dict(op=op, digest=payload, result=result)
        self.commit()
        return result

    def exercise(self, fault="", target="session.send", interleave=False):
        peer = Peer(self.f, self.binary, self.data["host"])
        peer.start()
        seen = set()
        while True:
            line = peer.p.stdout.readline(1048578)
            if not line:
                break
            msg = json.loads(line)
            contract.frame(msg)
            assert msg["id"].startswith("f") and msg["id"] not in seen
            seen.add(msg["id"])
            assert msg["cap"] == peer.cap
            op = msg["op"]
            self.calls.append(op)
            if op == target and fault == "before":
                peer.p.kill()
                break
            try:
                result = self.handle(op, msg["args"])
                answer = dict(v=1, id=msg["id"], ok=True, result=result)
            except ValueError as exc:
                answer = dict(v=1, id=msg["id"], ok=False, error=dict(
                    code=str(exc), message="refused", retryable=False, outcome="not_applied"))
            contract.frame(answer, op)
            if op == target:
                if fault == "host_death":
                    print(peer.p.pid, flush=True)
                    os.kill(os.getpid(), signal.SIGKILL)
                if interleave:
                    assert peer.call("work.inspect", workId=msg["args"]["workId"])["ok"]
                if fault == "slow_model":
                    time.sleep(10.25)
                    assert peer.p.poll() is None, "model call closed at the ordinary deadline"
                    assert peer.call("work.inspect", workId=self.f.cli("list")[0]["id"])["ok"]
                if fault == "interrupt":
                    self.interrupt()
                if fault in ("kill", "lost", "delay"):
                    if fault == "kill":
                        peer.p.kill()
                    if fault == "delay":
                        assert peer.p.wait(timeout=12) != 0
                    break
                if fault == "wrong":
                    answer["id"] = "f99"
                if fault == "malformed":
                    answer["result"]["unknown"] = True
                if fault == "identity":
                    answer["result"]["sessionId"] = "foreign"
            peer.send(answer)
            if op == "session.get" or not answer["ok"]:
                break
        out, err = peer.p.communicate(timeout=4)
        assert peer.cap.encode() not in out + err
        return peer.p.returncode


def verify(binary):
    import cli
    import ledger
    import concurrent.futures

    def check(case):
        fault, target = case

        def exercise(f):
            work = f.create()
            (f.state / "client").touch()
            d = Deck(f, binary)
            if fault == "host_death":
                proc = subprocess.run([sys.executable, __file__, binary, target],
                                      input=json.dumps([str(f.repo), str(f.state), f.env]),
                                      capture_output=True, text=True, timeout=10)
                assert proc.returncode == -signal.SIGKILL, proc.stderr
                stat = Path("/proc") / str(int(proc.stdout)) / "stat"
                for _ in range(100):
                    if not stat.exists():
                        break
                    try:
                        if stat.read_text().split(") ")[1].startswith("Z"):
                            break
                    except FileNotFoundError:
                        break
                    time.sleep(.01)
                else:
                    raise AssertionError("Forge survived host pipe closure")
                d = Deck(f, binary)
                assert any(r["op"] == target for r in d.data["receipts"].values())
                result = proc.returncode
            else:
                result = d.exercise(fault, target, interleave=(fault == "lost"))
            if fault == "slow_model":
                assert not result and len(d.data["turns"]) == 1
                return
            if fault == "interrupt":
                assert not result and ledger.rows(f, "select state from work_items") == [("attention",)]
            else:
                assert result and (target in d.calls or fault == "host_death"), (result, d.calls)
            if fault in ("malformed", "wrong", "identity"):
                if target in ("profiles.list", "model.analyze"):
                    assert not d.data["sessions"]
                    return
            if fault == "before" and target == "session.create":
                lost = Deck(f, binary, reset=True)
                assert lost.exercise() and not lost.data["sessions"] and "session.create" not in lost.calls
                return
            if fault == "kill" and target == "session.send":
                d.interrupt(stopped=False)
            d = Deck(f, binary)
            assert not d.exercise(), (fault, target, d.calls)
            if fault != "interrupt":
                assert "operation.get" in d.calls
                assert (target in d.calls) == (fault == "before")
            assert d.data["sessions"] == [work["id"]] and len(d.data["turns"]) == 1
            for kind, receipt in ledger.rows(f, "select kind,receipt from attempts where kind like 'session.%'"):
                assert json.loads(receipt) == next(x["result"] for x in d.data["receipts"].values()
                                                  if x["op"] == kind)
            if d.data.get("interrupted"):
                d.interrupt()
                d = Deck(f, binary)
                assert not d.exercise() and "session.send" not in d.calls
                assert d.data["handled"] == ["user"] and not d.data["queued"]
                assert ledger.rows(f, "select state from work_items") == [("attention",)]
            for change in (dict(expectedLastCommandId=None), dict(expectedContractRevision=2)):
                args = dict(key="new", workId=work["id"], sessionId="s1",
                            expectedLastCommandId=d.data["last"], expectedContractRevision=1)
                args.update(change)
                try:
                    d.handle("session.send", args)
                except ValueError as exc:
                    assert str(exc) == "STALE"
                else:
                    raise AssertionError("stale admission")

        exercise.__name__ = f"{target} {fault}"
        cli.run(exercise)

    cases = [("slow_model", "model.analyze"), ("delay", "session.send"), ("interrupt", "session.send"),
             ("malformed", "model.analyze"), ("malformed", "profiles.list"),
             ("identity", "session.send")]
    cases.extend((fault, op) for op in ["session.create", "session.send"]
                 for fault in ("lost", "kill", "host_death", "before", "wrong", "malformed"))
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(check, cases))

if __name__ == "__main__":
    import cli
    repo, state, env = json.load(sys.stdin)
    fixture = cli.Fixture.__new__(cli.Fixture)
    fixture.repo, fixture.state, fixture.env = Path(repo), Path(state), env
    Deck(fixture, sys.argv[1]).exercise("host_death", sys.argv[2])
