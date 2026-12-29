"""Real Git boundary tests. Every invocation has its own temporary state."""
import concurrent.futures
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sqlite3
import shutil

BIN = Path(os.environ.get("FORGE_TEST_BIN", "./deck-forge")).resolve()


class Fixture:
    def __init__(self, root):
        self.repo = root / "répo \n dir"
        self.repo.mkdir()
        self.state = root / "state é\n"
        self.env = dict(PATH="/usr/bin:/bin", HOME=str(root), GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.org",
                        GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org")
        self.git("init", "-q", "-b", "main")
        (self.repo / "a").write_text("start")
        (self.repo / ".gitignore").write_text("secret\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], env=self.env, cwd=cwd or self.repo,
                                       timeout=10)

    def cli(self, *args, code=0, project=None, **env):
        cmd = [BIN, "--state-dir", self.state, "--json"]
        if args[0] != "conventions":
            cmd.append("worktree")
        cmd.extend(args)
        if args[0] not in ("cleanup", "status"):
            cmd.extend(["--project", project or self.repo])
        p = subprocess.run(cmd, capture_output=True, env={**self.env, **env}, timeout=25)
        assert b"SYNTHETIC_VALUE" not in p.stdout + p.stderr
        assert p.returncode == code, (cmd, p.returncode, p.stdout, p.stderr)
        return json.loads(p.stdout)

    def create(self, *args, **kwargs):
        return self.cli("create", "--task", "--help", *args, **kwargs)


def protected(f):
    before = f.git("worktree", "list", "--porcelain", "-z")
    f.create("--branch", "main", code=3)
    assert before == f.git("worktree", "list", "--porcelain", "-z")


def isolated(f):
    (f.repo / "a").write_text("staged")
    f.git("add", "a")
    (f.repo / "a").write_text("dirty")
    old = f.git("status", "--porcelain=v2")
    hook = f.repo / ".git/hooks/post-checkout"
    hook.write_text("#!/bin/sh\ntouch ../hook-ran\n")
    hook.chmod(0o755)
    f.create("--dry-run")
    assert not f.state.exists()
    item = f.create(GIT_DIR="/bad", GIT_WORK_TREE="/bad", GIT_INDEX_FILE="/bad")
    path = Path(item["path"])
    assert not (path.parent / "hook-ran").exists()
    assert (path / "a").read_text() == "start"
    assert f.git("rev-parse", "HEAD", cwd=path) == f.git("rev-parse", "HEAD")
    assert f.git("branch", "--show-current", cwd=path).decode().strip() == item["branch"]
    assert old == f.git("status", "--porcelain=v2")
    assert f.git("branch", "--show-current") == b"main\n"
    assert f.state.stat().st_mode & 0o777 == 0o700
    assert f.cli("list", project=path)[0]["state"] == "clean"
    assert f.create(project=path)["base"] == item["base"]


def dirty(f):
    item = f.create()
    p, i = Path(item["path"]), item["id"]
    (p / "a").write_text("edit")
    (p / "secret").write_text("ignored")
    (p / "a\né").write_text("untracked")
    plan = f.cli("cleanup", i, "--plan")
    assert plan["ignored"] == ["secret"] and plan["discard"]
    confirm = ("cleanup", i, "--confirm", plan["id"])
    f.cli(*confirm, code=3)
    f.cli(*confirm, "--discard", "wrong", code=3)
    for name in ("a", "secret", "a\né"):
        plan = f.cli("cleanup", i, "--plan")
        (p / name).write_text("changed")
        f.cli("cleanup", i, "--confirm", plan["id"], "--discard", plan["discard"], code=3)
        assert (p / name).read_text() == "changed"
    plan = f.cli("cleanup", i, "--plan")
    f.cli("cleanup", i, "--confirm", plan["id"], "--discard", plan["discard"])
    assert not p.exists()
    assert f.git("rev-parse", item["branch"])


def overlaps(f):
    x, y = f.create(), f.create()
    for item in (x, y):
        p = Path(item["path"])
        if item == x:
            f.git("mv", "a", "b", cwd=p)
            f.git("commit", "-qm", "rename", cwd=p)
        else:
            (p / "a").write_text("unstaged")
            (p / "b").write_text("staged")
            f.git("add", "b", cwd=p)
        (p / "é\n").write_text("untracked")
    result = f.cli("overlaps")
    assert not result["unavailable"]
    shared = result["overlaps"]
    assert {v["path"] for v in shared} == {"a", "b", "é\n"}, shared
    assert all(set(v["ids"]) == {x["id"], y["id"]} for v in shared)
    assert f.cli("status", x["id"])["ahead"] == 1
    plan = f.cli("cleanup", x["id"], "--plan")
    assert plan["unmerged"]
    f.cli("cleanup", x["id"], "--confirm", plan["id"], code=3)

def policies(f):
    cfg = Path(f.cli("conventions")["settings"])
    cfg.write_text(json.dumps(dict(protected=["release"], branch="topic/{slug}-{id}",
                                   pr_body="project", pr_title="local {task}")))
    f.git("branch", "exists")
    for branch in ["release", "exists", "master", "--options", "broken..name", "line\nfeed"]:
        f.create("--branch", branch, code=3)
    f.create("--target", "no-such-ref", code=3)
    assert len(f.git("worktree", "list", "--porcelain", "-z").split(b"\0\0")) == 2
    (f.repo / ".github").mkdir()
    template = f.repo / ".github/PULL_REQUEST_TEMPLATE.md"
    template.write_text("repo body")
    f.git("add", ".github")
    f.git("commit", "-qm", "template")
    template.write_text("dirty")
    c = f.cli("conventions")
    assert c["pr_body"]["value"] == "repo body"
    assert c["pr_body"]["source"].startswith("repository")
    assert c["pr_title"]["source"] == "project" and c["commit"]["source"] == "default"
    assert f.create()["branch"].startswith("topic/help-")
    f.git("config", "filter.bad.smudge", "false")
    assert "helper" in f.create(code=3)["error"]


def missing(f):
    other = f.repo.parent / "unmanaged"
    f.git("worktree", "add", "-q", "-b", "other", str(other))
    item = f.create()
    shutil.rmtree(item["path"])
    before = f.git("worktree", "list", "--porcelain", "-z")
    assert f.cli("status", item["id"])["state"] == "missing"
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["discard"] and "missing" in plan["warning"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    assert before == f.git("worktree", "list", "--porcelain", "-z")
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])
    assert not f.cli("list")
    assert f.git("rev-parse", item["branch"]).decode().strip() == item["base"]
    assert (other / "a").read_text() == "start"
    assert str(other).encode() in f.git("worktree", "list", "--porcelain", "-z")


def concurrent_creates(f):
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        items = list(pool.map(lambda _: f.create(), range(3)))
    assert len({x["branch"] for x in items}) == len(f.cli("list")) == 3


def unusual(f):
    bare = f.repo.parent / "bare"
    empty = f.repo.parent / "empty"
    f.git("init", "-q", "-b", "main", str(empty))
    f.create(project=empty, code=3)
    f.git("init", "-q", "--bare", "-b", "main", str(bare))
    shutil.copytree(f.repo / ".git/objects", bare / "objects", dirs_exist_ok=True)
    f.git("update-ref", "refs/heads/main", f.git("rev-parse", "HEAD").decode().strip(), cwd=bare)
    assert f.create(project=bare)["base"] == f.git("rev-parse", "HEAD").decode().strip()
    f.git("switch", "--detach", "-q")
    assert f.create()["target"] == "refs/heads/main"
    f.git("commit", "--allow-empty", "-qm", "detached")
    assert f.create("--target", "HEAD")["base"] == f.git("rev-parse", "HEAD").decode().strip()


def stale(f):
    item = f.create()
    plan = f.cli("cleanup", item["id"], "--plan")
    f.git("commit", "--allow-empty", "-qm", "advance")
    assert f.cli("status", item["id"])["behind"] == 1
    f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    f.git("worktree", "lock", item["path"])
    f.cli("cleanup", item["id"], "--plan", code=3)
    assert Path(item["path"]).exists()


def ignored_only(f):
    item = f.create()
    (Path(item["path"]) / "secret").write_text("ignored")
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["ignored"] == ["secret"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    assert (Path(item["path"]) / "secret").read_text() == "ignored"


def locations(f):
    f.state = f.repo / "unsafe"
    f.create(code=3)
    assert not f.state.exists()
    link = f.repo.parent / "linked"
    link.symlink_to(f.repo)
    f.state = link / "unsafe"
    f.create(code=3)
    assert not f.state.exists()
    f.state = f.repo.parent / "public"
    f.state.mkdir()
    f.state.chmod(0o755)
    f.create(code=3)
    assert not list(f.state.iterdir())


def unmerged(f):
    item = f.create()
    p = Path(item["path"])
    f.git("commit", "--allow-empty", "-qm", "new", cwd=p)
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["unmerged"] == [f.git("rev-parse", "HEAD", cwd=p).decode().strip()]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    assert p.exists()


def database(f):
    i = f.create()["id"]
    db = f.state / "forge.db"
    with closing(sqlite3.connect(db)) as handle:
        assert handle.execute("pragma integrity_check").fetchone() == ("ok",)
        assert handle.execute("pragma journal_mode").fetchone() == ("wal",)
        assert handle.execute("pragma user_version").fetchone() == (7,)
    before = db.read_bytes()
    f.cli("cleanup", i, "--plan", "--dry-run")
    assert before == db.read_bytes()
    assert f.cli("status", i)["state"] == "clean"


def edit_record(f, work_id, update):
    with closing(sqlite3.connect(f.state / "forge.db")) as db, db:
        data, = db.execute("select record from worktrees where id=?", (work_id,)).fetchone()
        record = json.loads(data)
        update(record)
        db.execute("update worktrees set record=? where id=?", (json.dumps(record), work_id))


def remount(f):
    item = f.create()
    path = Path(item["path"])
    device = path.stat().st_dev

    def change_device(record):
        for key in ("registration", "repository"):
            record[key] = record[key].replace(f"{device}:", f"{device + 1}:")

    edit_record(f, item["id"], change_device)
    assert f.cli("status", item["id"])["state"] == "clean"
    f.cli("cleanup", item["id"], "--plan")
    old = f.repo.parent / "original"
    path.rename(old)
    shutil.copytree(old, path)
    assert f.cli("status", item["id"])["state"] == "identity-mismatch"
    f.cli("cleanup", item["id"], "--plan", code=3)
    common = f.repo / ".git"
    common.rename(f.repo.parent / "old-git")
    shutil.copytree(f.repo.parent / "old-git", common)
    path.rename(f.repo.parent / "copy")
    old.rename(path)
    assert f.cli("status", item["id"])["state"] == "identity-mismatch"


def large(f):
    item = f.create()
    path = Path(item["path"])
    for name in ("secret", "untracked"):
        with (path / name).open("wb") as stream:
            stream.truncate(150_000_000)
        plan = f.cli("cleanup", item["id"], "--plan")
        assert plan["ignored"] == ["secret"]
    with (path / "untracked").open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"x")
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"], code=3)


def partial(f):
    x, y, z = f.create(), f.create(), f.create()
    for item in (x, y):
        (Path(item["path"]) / "same").touch()
    Path(z["path"]).rename(f.repo.parent / "moved")
    result = f.cli("overlaps")
    assert result["unavailable"] == [{"id": z["id"], "state": "missing"}]
    shared, = result["overlaps"]
    assert shared["path"] == "same" and set(shared["ids"]) == {x["id"], y["id"]}
    f.git("branch", "-m", "other", cwd=y["path"])
    assert {v["state"] for v in f.cli("overlaps")["unavailable"]} == {"missing", "identity-mismatch"}


def intent(f):
    item = f.create()
    # Reconstruct a pre-add record with a never-created branch and path.
    f.git("worktree", "remove", "--", item["path"])
    edit_record(f, item["id"], lambda r: r.update(phase="creating", registration="", branch="never"))
    assert f.cli("status", item["id"])["state"] == "creating"
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["work"]["state"] == "creating"
    assert f.cli("list")[0]["state"] == "creating"
    f.git("branch", "never")
    err = f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    assert "branch" in err["error"]
    edit_record(f, item["id"], lambda r: r.update(branch="absent"))
    plan = f.cli("cleanup", item["id"], "--plan")
    f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert not f.cli("list")


def interrupted_remove(f):
    item = f.create()
    p = Path(item["path"])
    (p / "a").write_text("staged")
    f.git("add", "a", cwd=p)
    edit_record(f, item["id"], lambda r: r.update(phase="removing", removing_head=item["base"]))
    moved = f.repo.parent / "moved"
    p.rename(moved)
    plan = f.cli("cleanup", item["id"], "--plan")
    assert "moved" in plan["warning"] and plan["discard"]
    assert plan["work"]["changes"] == ["a"]
    admin = f.repo / ".git/worktrees" / item["id"]
    (admin / "gitdir").write_text(str(moved / ".git") + "\n")
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"], code=3)
    assert (admin / "HEAD").exists() and moved.exists()
    (admin / "gitdir").write_text(str(p / ".git") + "\n")
    plan = f.cli("cleanup", item["id"], "--plan")
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])
    assert not admin.exists() and (moved / "a").exists()


def filters(f):
    nested = f.repo / "d"
    nested.mkdir()
    attrs = nested / ".gitattributes"
    attrs.write_text("*.bin filter=fake\n")
    (nested / "a.bin").write_text("POINTER")
    f.git("add", ".")
    f.git("commit", "-qm", "filtered")
    f.git("branch", "filtered")
    attrs.write_text("*.bin text=auto eol=lf linguist-generated=true\n")
    f.git("commit", "-qam", "plain")
    (f.repo.parent / ".gitconfig").write_text('[filter "fake"]\n smudge = touch ran\n clean = cat\n')
    before = f.git("branch", "--list")
    assert "filter" in f.create("--target", "filtered", code=3)["error"]
    assert not f.state.exists() and before == f.git("branch", "--list")
    info = f.repo / ".git/info/attributes"
    info.write_text("*.bin filter=lfs\n")
    assert "filter" in f.create(code=3)["error"]
    info.write_text("*.bin -filter\n")
    (f.repo.parent / "ignore").write_text("editor.tmp\n")
    f.git("config", "--global", "core.excludesFile", str(f.repo.parent / "ignore"))
    item = f.create()
    assert item["phase"] == "active"
    (Path(item["path"]) / "editor.tmp").touch()
    assert "? editor.tmp" in f.cli("status", item["id"])["changes"]
    assert not list(f.repo.parent.rglob("ran"))


def approve(f, paths, unattended=False):
    settings = Path(f.cli("conventions")["settings"])
    settings.write_text(json.dumps(dict(copy_ignored=paths, allow_unattended_copy=unattended)))


def unsafe_copy(f):
    outside = f.repo.parent / "outside"
    outside.write_text("SYNTHETIC_VALUE")
    (f.repo / "secret").symlink_to(outside)
    (f.repo / "link").symlink_to(f.repo.parent)
    (f.repo / "plain").touch()
    (f.repo / "dir").mkdir()
    os.mkfifo(f.repo / "fifo")
    os.link(outside, f.repo / "hard")
    (f.repo / "large").write_bytes(b"x" * 1048577)
    (f.repo / ".git/info/exclude").write_text("link/\nfifo\nhard\nlarge\na\n.env\n")
    (f.repo / ".env").touch()
    before = f.git("branch"), f.git("worktree", "list")
    for path in ["secret", "link/outside", "a", "plain", "dir", "fifo", "hard", "large", "missing",
                 "../outside", ".GIT/config", "sub/.git/file", "/etc/passwd", "*", ".", ".Env"]:
        approve(f, [".env", path])
        f.create(code=3)
    approve(f, [str(i) for i in range(33)])
    f.create(code=3)
    assert before == (f.git("branch"), f.git("worktree", "list"))


def target_copy(f):
    approve(f, ["secret"])
    secret = f.repo / "secret"
    secret.write_text("fixture")
    f.git("add", "-f", "secret")
    f.git("commit", "-qm", "occupied")
    f.git("rm", "-q", "secret")
    (f.repo / ".gitignore").write_text("")
    f.git("commit", "-qam", "exposed")
    (f.repo / ".gitignore").write_text("secret\n")
    f.git("commit", "-qam", "ignored")
    secret.write_text("SYNTHETIC_VALUE")
    before = f.git("branch"), f.git("worktree", "list")
    for target in ["HEAD~2", "HEAD~1"]:
        f.create("--target", target, code=3)
    assert before == (f.git("branch"), f.git("worktree", "list"))
    parent = f.repo / "nested"
    mixed = f.repo / "Nested"
    mixed.mkdir()
    (mixed / "tracked").touch()
    f.git("add", "Nested")
    f.git("commit", "-qm", "mixed case")
    f.git("rm", "-qr", "Nested")
    parent.symlink_to(f.repo.parent)
    f.git("add", "nested")
    f.git("commit", "-qm", "linked parent")
    parent.unlink()
    parent.mkdir()
    (parent / "secret").touch()
    approve(f, ["nested/secret"])
    before = f.git("branch"), f.git("worktree", "list")
    f.create("--target", "HEAD~1", code=3)
    f.create(code=3)
    assert before == (f.git("branch"), f.git("worktree", "list"))


def copy_files(f):
    (f.repo / ".deck-forge.json").write_text(json.dumps(
        dict(copy_ignored=["secret"], allow_unattended_copy=True)))
    f.git("add", ".")
    f.git("commit", "-qm", "untrusted")
    (f.repo / "secret").write_text("SYNTHETIC_VALUE")
    other = Path(f.create()["path"])
    assert not (other / "secret").exists()
    assert not f.cli("conventions")["allow_unattended_copy"]
    settings = Path(f.cli("conventions")["settings"])
    os.link(f.repo / ".deck-forge.json", settings)
    f.create(code=3)
    settings.unlink()
    paths = [".env", "nested/secret"]
    (f.repo / ".git/info/exclude").write_text(".env\n")
    (f.repo / "nested").mkdir()
    for name in paths:
        (f.repo / name).write_bytes(b"SYNTHETIC_VALUE\x00\xff")
    approve(f, paths)
    assert f.create("--dry-run")["copy_ignored"] == paths
    assert not f.cli("conventions")["allow_unattended_copy"]
    approve(f, paths, True)
    assert f.cli("conventions")["allow_unattended_copy"]
    assert f.create("--dry-run")["copy_ignored"] == paths
    item = f.create(project=other)
    path = Path(item["path"])
    assert not (path / "secret").exists()
    for name in paths:
        assert (path / name).read_bytes() == (f.repo / name).read_bytes()
        assert (path / name).stat().st_mode & 0o777 == 0o600
    assert b"SYNTHETIC_VALUE" not in (f.state / "forge.db").read_bytes()
    plan = f.cli("cleanup", item["id"], "--plan")
    assert sorted(plan["ignored"]) == paths and plan["discard"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], code=3)
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])


def run(case):
    with tempfile.TemporaryDirectory() as directory:
        case(Fixture(Path(directory)))
    print("ok", case.__name__, flush=True)


if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(run, [copy_files, unsafe_copy, target_copy, protected, isolated, dirty, overlaps, policies, missing,
                            concurrent_creates, unusual, stale, ignored_only, locations, unmerged, database,
                            remount, large, partial, intent, interrupted_remove, filters]))
