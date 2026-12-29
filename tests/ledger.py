"""The probe is a temporary executable built from production modules."""
import concurrent.futures
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess

import cli


def rows(f, sql):
    with closing(sqlite3.connect(f.state / "forge.db")) as db, db:
        return db.execute(sql).fetchall()


def ledger(f):
    return rows(f, "select state, outcome from work_items join attempts on work_items.id=attempts.work_id")


def migration(f):
    ready, pending, removing = [f.create() for _ in range(3)]
    path = f.state / "forge.db"
    # Recreate the exact v1 schema with real Git registrations on every CI run.
    with closing(sqlite3.connect(path)) as db, db:
        for table in ("authored", "pending", "decisions", "delivery", "workflow", "issues", "automation", "rpc_receipts", "queue", "attempts", "runs", "work_items", "projects"):
            db.execute("drop table if exists " + table)
        db.execute("pragma user_version=1")
    cli.edit_record(f, pending["id"], lambda w: w.update(phase="incomplete", copy_ignored=["secret"]))
    cli.edit_record(f, removing["id"], lambda w: w.update(phase="removing", removing_head=w["base"]))
    before = path.read_bytes()
    assert len(f.cli("list")) == 3
    assert f.cli("status", ready["id"])["state"] == "clean"
    f.create("--dry-run")
    assert before == path.read_bytes()
    (f.state / "kill-migration").touch()
    crash(f, "cleanup", ready["id"], "--plan")
    assert rows(f, "pragma user_version") == [(1,)]
    assert rows(f, "select name from sqlite_master where type='table'") == [("worktrees",)]
    (f.state / "kill-migration").unlink()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("create table attempts(dummy integer)")
    f.cli("cleanup", ready["id"], "--plan", code=4)
    assert rows(f, "pragma user_version") == [(1,)]
    assert rows(f, "select name from sqlite_master where type='table'") == [("worktrees",), ("attempts",)]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("drop table attempts")
    for item in [ready, pending, removing]:
        plan = f.cli("cleanup", item["id"], "--plan")
        assert rows(f, "pragma user_version") == [(8,)]
        f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert not f.cli("list")
    for version in (2, 3, 4, 5):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("drop table authored")
            db.execute("drop table pending")
            db.execute("drop table decisions")
            db.execute("drop table delivery")
            if version < 5:
                db.execute("drop table workflow")
            if version < 4:
                db.execute("drop table issues")
                db.execute("drop table automation")
            if version < 3:
                db.execute("drop table rpc_receipts")
            db.execute(f"pragma user_version={version}")
        if version == 4:
            (f.state / "kill-five").touch()
            crash(f, "create", "--project", f.repo, "--task", "upgrade")
            assert rows(f, "pragma user_version") == [(4,)]
            assert not rows(f, "select name from sqlite_master where name='workflow'")
            (f.state / "kill-five").unlink()
        f.create("--branch", f"migrate-{version}")
        assert rows(f, "pragma user_version") == [(8,)]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("pragma user_version=123")
    before = path.read_bytes()
    f.create(code=3)
    assert path.read_bytes() == before


def boundary(f, marker):
    (f.repo / ".git" / marker).touch()
    crash(f, "create", "--project", f.repo, "--task", marker)
    assert ledger(f) == [("preparing", "intent")]
    assert bool(list(f.state.glob("worktrees/*/*"))) == (marker == "kill-result")
    if marker == "kill-intent":
        item, = f.cli("list")
        assert item["state"] == "creating"
        assert not list(f.state.glob("worktrees/*/*"))
        plan = f.cli("cleanup", item["id"], "--plan")
        f.cli("cleanup", item["id"], "--confirm", plan["id"])
        assert ledger(f) == [("detached", "cancelled")]
        return
    for _ in range(2):
        assert [w["state"] for w in f.cli("list")] == ["clean"]
    assert ledger(f) == [("workspace_ready", "confirmed")]
    assert f.git("worktree", "list", "--porcelain").count(b"worktree ") == 2
    assert len(f.git("branch", "--list").splitlines()) == 2


def admission(f):
    f.create()  # Manual work never occupies a reservation.
    def scan(mode):
        return subprocess.check_output([probe, "scan", f.state, mode], env=f.env, timeout=30)
    for mode in ("unknown", "cpu", "memory", "disk", "failed-memory", "failed-disk", "stale"):
        scan(mode)
        assert rows(f, "select count(*) from queue where reason != ''") == [(5,)]
        assert rows(f, "select count(*) from work_items where reserved=1") == [(0,)]
        reason = f.cli("status", "a1")["reason"]
        assert reason == rows(f, "select reason from queue where work_id='a1'")[0][0]
        if mode.startswith("failed-"):
            assert "unknown" in reason and "low" not in reason
        if mode in ("memory", "disk"):
            assert "low" in reason and "unknown" not in reason
    scan("ok")
    def active():
        return rows(f, "select id from work_items where reserved=1 order by id")
    assert active() == [("a2",), ("b",)]
    scan("ok")
    assert active() == [("a2",), ("b",)]
    scan("settle")
    assert active() == [("b",)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(scan, ["ok"] * 4))
    assert active() == [("b",), ("c",)]
    assert rows(f, "select count(*) from work_items") == [(6,)]
    assert rows(f, "select count(*) from queue") == [(2,)]
    assert rows(f, "select sum(started) from runs") == [(3,)]
    with closing(sqlite3.connect(f.state / "forge.db")) as db, db:
        for duplicate in [
            "insert into work_items(id,project_id,source_key,state) select 'new',project_id,source_key,state from work_items where id='a2'",
            "insert into attempts select * from attempts",
            "insert into queue(work_id,action,priority,dependencies,eligible) select work_id,action,priority,dependencies,eligible from queue",
        ]:
            try:
                db.execute(duplicate)
            except sqlite3.IntegrityError:
                continue
            raise AssertionError(duplicate)


def after_intent(f):
    boundary(f, "kill-intent")


def before_commit(f):
    boundary(f, "kill-result")


def unprovable(f):
    (f.repo / ".git/kill-intent").touch()
    crash(f, "create", "--project", f.repo, "--task", "lost", "--branch", "lost")
    f.git("branch", "lost")
    assert f.cli("list")[0]["state"] == "creating"
    assert ledger(f) == [("attention", "held")]
    assert not list(f.state.glob("worktrees/*/*"))


def live(f):
    f.create()
    subprocess.check_call([probe, "scan", f.state, "live"], env=f.env, timeout=45)
    started, reason = rows(f, "select started,reason from runs")[0]
    assert started in (0, 2)
    assert reason in ("capacity", "CPU busy", "memory low", "disk low"), reason
    print("live sample", started, reason, flush=True)


def run(binary, kill):
    global probe, crash
    probe, crash = binary, kill
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(cli.run, [migration, admission, transitions, unprovable, after_intent,
                                before_commit, failed_manual, unavailable, manual_cleanup,
                                pending, reservations, repaired, automatic, automatic_effect, history, detached]))


def pairs():
    # Independent oracle, including guarded resume to the previous safe state.
    edges = dict(discovered="queued excluded attention", queued="preparing attention",
                 preparing="workspace_ready attention queued", workspace_ready="session_ready attention queued",
                 session_ready="working attention queued", working="publishing waiting_user attention",
                 waiting_user="working", publishing="monitoring attention closed merged",
                 monitoring="fix_queued ready closed merged attention", fix_queued="fixing monitoring closed merged attention",
                 fixing="publishing waiting_user attention closed merged", ready="monitoring closed merged attention",
                 attention="working", closed="cleaned", merged="cleaned",
                 excluded="", detached="", cleaned="")
    for old, targets in edges.items():
        for new in edges:
            allowed = new in targets.split() or (new == "detached" and targets and old not in ("merged", "closed"))
            yield old, new, bool(allowed)


def transitions(f):
    f.create()
    subprocess.run([probe, "pairs", f.state], env=f.env, check=True, timeout=30)
    observed = dict(rows(f, "select id,state from work_items where project_id='pairs'"))
    for old, new, allowed in pairs():
        assert observed[old + "-" + new] == (new if allowed else old), (old, new, allowed)


def failed_manual(f):
    lock = f.repo / ".git/refs/heads/feat/x.lock"
    lock.parent.mkdir()
    lock.touch()
    f.create("--branch", "feat/x", code=3)
    lock.unlink()
    other = f.repo.parent / "other"
    f.git("init", "-q", str(other))
    assert f.cli("list", project=other) == []
    assert not list(f.state.glob("worktrees/*/*"))
    item, = f.cli("list")
    assert f.cli("status", item["id"])["state"] == "creating"
    plan = f.cli("cleanup", item["id"], "--plan")
    assert not plan["branch_retained"]
    assert not list(f.state.glob("worktrees/*/*"))
    f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert f.create("--branch", "feat/x")["phase"] == "active"


def unavailable(f):
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    other = f.repo.parent / "other"
    f.git("init", "-q", str(other))
    moved = f.repo.rename(f.repo.parent / "moved")
    f.cli("list", project=other)
    assert ledger(f) == [("preparing", "intent")]
    moved.rename(f.repo)
    item, = f.cli("list")
    assert item["state"] == "clean"
    assert ledger(f) == [("workspace_ready", "confirmed")]
    f.cli("cleanup", item["id"], "--plan")


def manual_cleanup(f):
    item = f.create()
    plan = f.cli("cleanup", item["id"], "--plan")
    f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert ledger(f) == [("detached", "confirmed")]


def drive(f, mode):
    return subprocess.check_output([probe, "scan", f.state, mode], env=f.env, timeout=30)


def pending(f):
    f.create()
    assert sorted(json.loads(drive(f, "ok"))) == ["a2", "b"]
    assert sorted(json.loads(drive(f, "ok"))) == ["a2", "b"]
    assert rows(f, "select sum(started) from runs") == [(2,)]


def reservations(f):
    f.create()
    drive(f, "ok")
    drive(f, "fail")
    assert rows(f, "select id from work_items where reserved=1") == []
    drive(f, "ok")
    assert rows(f, "select id from work_items where reserved=1") == [("a3",)]
    result = subprocess.run([probe, "scan", f.state, "resume"], env=f.env, capture_output=True)
    assert result.returncode == 3 and b"capacity" in result.stderr
    assert rows(f, "select state,reserved from work_items where id='a2'") == [("attention", 0)]
    drive(f, "release")
    drive(f, "resume")
    assert rows(f, "select id from work_items where reserved=1") == [("a2",)]


def automatic(f):
    f.create("--dry-run")
    f.state.mkdir(mode=0o700)
    (f.state / "project").write_text(str(f.repo))
    kill = f.repo / ".git/kill-intent"
    kill.touch()
    result = subprocess.run([probe, "scan", f.state, "automatic"], env=f.env, timeout=30)
    assert result.returncode == -9
    assert ledger(f) == [("preparing", "intent")]
    kill.unlink()
    (f.repo / ".git/partial").touch()
    assert f.cli("list")[0]["state"] == "creating"
    assert not list(f.state.glob("worktrees/*/*"))
    for _ in range(2):
        drive(f, "automatic")
    assert ledger(f) == [("workspace_ready", "confirmed")]
    assert rows(f, "select id,source_key,reserved from work_items") == [("abc1234567", "automatic:1", 1)]
    assert len(f.git("branch", "--list").splitlines()) == 2


def repaired(f):
    crash(f, "create", "--project", f.repo, "--branch", "original", "--task", "interrupt")
    path, = f.state.glob("worktrees/*/*")
    f.git("branch", "-m", "renamed", cwd=path)
    assert f.cli("list")[0]["state"] == "creating"
    assert ledger(f) == [("attention", "held")]
    f.git("branch", "-m", "original", cwd=path)
    assert f.cli("list")[0]["state"] == "clean"
    assert ledger(f) == [("workspace_ready", "confirmed")]

def detached(f):
    f.create()
    drive(f, "ok")
    drive(f, "detach")
    assert rows(f, "select state,reserved from work_items where id='a2'") == [("detached", 1)]
    drive(f, "settled")
    assert rows(f, "select state,reserved from work_items where id='a2'") == [("detached", 0)]


def history(f):
    f.create()
    with closing(sqlite3.connect(f.state / "forge.db")) as db, db:
        db.executemany("insert into runs values(?,0,0,'old')", [(str(i),) for i in range(200)])
    drive(f, "ok")
    assert rows(f, "select count(*),sum(started) from runs") == [(100, 2)]
    assert rows(f, "select id from runs order by rowid limit 1") == [("101",)]


def automatic_effect(f):
    f.state.mkdir(mode=0o700)
    (f.state / "project").write_text(str(f.repo))
    result = subprocess.run([probe, "scan", f.state, "automatic"], env=f.env, timeout=30)
    assert result.returncode == -9
    assert ledger(f) == [("preparing", "intent")]
    path, = f.state.glob("worktrees/*/*")
    inode = path.stat().st_ino
    drive(f, "automatic")
    assert ledger(f) == [("workspace_ready", "confirmed")]
    assert path.stat().st_ino == inode
    assert rows(f, "select sum(started) from runs") == [(1,)]
