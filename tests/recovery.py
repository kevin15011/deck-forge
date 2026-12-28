"""Terminate the real CLI after Git returns and before the receipt is written.

Only the temporary build substitutes Git's executable path. The shim delegates
all arguments unmodified and kills the parent or injects a destination after a successful mutation.
"""
import concurrent.futures
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import cli


def instrument(folder):
    git = folder / "git"
    git.write_text("""#!/usr/bin/python3
import os, signal, subprocess, sys
args = sys.argv[1:]
if "ls-files" in args and "--ignored" in args and os.path.exists("secret"):
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(0)
if not any(args[i:i+2] in (["worktree", "add"], ["worktree", "remove"]) for i in range(len(args))):
    os.execv("/usr/bin/git", ["git", *args])
code = subprocess.call(["/usr/bin/git", *args])
if code == 0 and os.path.exists("inject"):
    root = args[-2]
    with open(os.path.join(root, "secret"), "xb") as f:
        f.write(b"existing")
elif code == 0 and not os.path.exists("partial"):
    os.kill(os.getppid(), signal.SIGKILL)
sys.exit(code)
""")
    git.chmod(0o700)
    for source in [*Path.cwd().glob("*.blood"), Path("package.lock")]:
        shutil.copy(source, folder)
    source = folder / "git.blood"
    source.write_text(source.read_text().replace('"/usr/bin/git"', f'"{git}"'))
    subprocess.run(["blood", "build", "--dev", "-o", "probe"], cwd=folder, check=True)
    return folder / "probe"


def crash(f, *args):
    result = subprocess.run([probe, "--state-dir", f.state, "worktree", *args],
                            env=f.env, timeout=30)
    assert result.returncode == -9, result


def recovery(f):
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    item, = f.cli("list")
    assert item["state"] == "clean"
    assert Path(item["path"]).exists()
    plan = f.cli("cleanup", item["id"], "--plan")
    crash(f, "cleanup", item["id"], "--confirm", plan["id"])
    assert not Path(item["path"]).exists()
    assert f.cli("status", item["id"])["state"] == "cleaned"
    assert f.cli("list") == []


def mismatch(f):
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    path, = f.state.glob("worktrees/*/*")
    f.git("commit", "--allow-empty", "-qm", "unexpected", cwd=path)
    item, = f.cli("list")
    assert item["state"] == "creating"
    f.cli("cleanup", item["id"], "--plan", code=3)
    assert path.exists()


def interrupted_copy(f):
    (f.repo / "secret").write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret"])
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    item, = f.cli("list")
    assert item["state"] == "incomplete"
    assert not (Path(item["path"]) / "secret").exists()
    plan = f.cli("cleanup", item["id"], "--plan")
    f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert f.cli("list") == []


def partial_copy(f):
    (f.repo / ".git/partial").touch()
    (f.repo / ".git/info/exclude").write_text(".env\n")
    for name in ["secret", ".env"]:
        (f.repo / name).write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret", ".env"])
    crash(f, "create", "--project", f.repo, "--task", "partial")
    item, = f.cli("list")
    assert item["state"] == "incomplete"
    assert not (Path(item["path"]) / ".env").exists()
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["ignored"] == ["secret"] and plan["discard"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])


def occupied(f):
    (f.repo / "secret").write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret"])
    (f.repo / ".git/inject").touch()
    result = subprocess.run([probe, "--state-dir", f.state, "worktree", "create",
                             "--project", f.repo, "--task", "occupied"],
                            env=f.env, timeout=30, capture_output=True)
    assert result.returncode == 3, result
    item, = f.cli("list")
    assert item["state"] == "incomplete"
    assert (Path(item["path"]) / "secret").read_bytes() == b"existing"
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["discard"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])


with tempfile.TemporaryDirectory() as directory:
    probe = instrument(Path(directory))
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(cli.run, [partial_copy, occupied, interrupted_copy, recovery, mismatch]))
