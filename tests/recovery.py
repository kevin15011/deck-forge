"""Build a temporary CLI with a Git shim, transaction kill points and a
driver for internal ledger operations. No test paths enter the release CLI.
"""
import concurrent.futures
import os
from pathlib import Path
import sys
import shutil
import subprocess
import tempfile

import cli
import ledger
import fake_deck
import github
import rpc
import workflow


def instrument(folder):
    git = folder / "git"
    git.write_text("""#!/usr/bin/python3
import os, signal, subprocess, sys
args = sys.argv[1:]
if "boundary" not in args and any(os.path.exists(name) for name in ("automatic", ".git/automatic", "../../../short-scan")):
    os.execv("/usr/bin/git", ["git", *args])
parent = f"/proc/{os.getppid()}"
if os.path.isdir(parent) and b"rpc" in open(parent + "/cmdline", "rb").read().split(bytes(1)):
    pipes = {os.readlink(parent + "/fd/" + str(n)) for n in (0, 1)}
    for fd in os.listdir("/proc/self/fd"):
        try:
            assert os.readlink("/proc/self/fd/" + fd) not in pipes
        except FileNotFoundError:
            pass
if "boundary" in args or ("add" in args and os.path.exists("kill-intent")):
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(0)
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
elif code == 0 and not os.path.exists("partial") and not os.path.exists("kill-result"):
    os.kill(os.getppid(), signal.SIGKILL)
sys.exit(code)
""")
    git.write_text(git.read_text().replace("/usr/bin/python3", sys.executable + " -S"))
    git.chmod(0o700)
    network = folder / "network"
    shutil.copy("tests/network.sh", network)
    network.chmod(0o700)
    for source in [*Path.cwd().glob("*.blood"), Path("package.lock")]:
        shutil.copy(source, folder)
    source = folder / "git.blood"
    source.write_text(source.read_text().replace('"/usr/bin/git"', f'(if mutation || args.contains("boundary") || args.contains("--ignored") {{ "{git}" }} else {{ "/usr/bin/git" }})'))
    source = folder / "delivery.blood"
    point = '\n        let _ = db.exec("COMMIT")?\n    })?\n}'
    before, finish = source.read_text().split("priv fn finish_step(")
    assert finish.count(point) == 1
    finish = finish.replace("needs {", "needs { std.sys.Process,", 1).replace(point, """
        if outcome == "confirmed" && (std.sys.Fs.exists("${flow.common}/before-${d.kind}") ?? false) {
            let _ = git(flow.common, ["boundary"]) ?? ""
        }
        """ + point, 1)
    source.write_text(before + "priv fn finish_step(" + finish)
    source = folder / "network.blood"
    before, transport = source.read_text().split("priv fn network(")
    assert transport.count('"/usr/bin/git"') == 1
    source.write_text((before + "priv fn network(" + transport.replace('"/usr/bin/git"', f'"{network}"'))
                      .replace('if std.sys.Fs.exists(path) ?? false', 'if path.ends_with("/gh")'))
    source = folder / "pulls.blood"
    assert source.read_text().count("trusted_gh()?") == 1
    source.write_text(source.read_text().replace("trusted_gh()?", '"gh"'))
    # Model a verified claim and trusted review source in the isolated probe
    # so downstream workflow and recovery cases still reach their boundaries.
    source = folder / "queue.blood"
    source.write_text(source.read_text().replace(" AND i.claim_state='marked' AND i.revoked_at IS NULL", ""))
    source = folder / "decisions.blood"
    source.write_text(source.read_text().replace("$OFFER_CLAIM", "(? IS NOT NULL)"))
    source = folder / "github.blood"
    source.write_text(source.read_text().replace('if reason == "eligible" { "claim_pending" } else { reason }','reason'))
    source = folder / "evidence.blood"
    source.write_text(source.read_text()
        .replace('if review.state == "CHANGES_REQUESTED"', 'if author.kind != "Bot" && review.state == "CHANGES_REQUESTED"')
        .replace('if review.state == "COMMENTED"', 'if author.kind == "Bot" && one_of(review.state,"COMMENTED CHANGES_REQUESTED")')
        .replace('            e.blocked = true\n        }\n    }\n    for thread',
        '            candidate_finding(review,"review",author.id,mut e,"",review.body ?? "")?\n        }\n    }\n    for thread'))
    source = folder / "workflow.blood"
    code = source.read_text()
    # Opt in to real acquisition, leases and the closed feedback/readiness gates.
    source.write_text(code.replace("priv struct Job {", "priv struct Job { simulate: bool = false,")
        .replace("list.push(Job {", 'list.push(Job { simulate: !(std.sys.Fs.exists("${flow.opts.state}/claim") ?? false),')
        .replace("priv fn automation_hold(job: Job) -> str {",
                 'priv fn automation_hold(job: Job) -> str { if job.simulate { return "" }'))
    source.write_text(source.read_text().replace("measure(flow.opts.state, flow.opts.until, flow.config.thresholds)",
        "Sample { taken: std.sys.Clock.wall().ns, busy: 1, memory: Space { available: 100, total: 100 }, disk: Space { available: 100, total: 100 } }"))
    shutil.copy("tests/probe.txt", folder / "probe.blood")
    shutil.copy("tests/client.txt", folder / "client.blood")
    source = folder / "admission.blood"
    source.write_text(source.read_text().replace("needs { std.sys.Fs, std.sys.Clock }",
                                                 "needs { std.sys.Fs, std.sys.Clock, std.sys.Process }"))
    code = source.read_text()
    for point, marker in [('return (true, "")', 'before-followup'),
                          ('let _ = db.exec("COMMIT")?\n        (false, receipt.clone())', 'before-charge'),
                          ('(false, receipt.clone())', 'after-charge')]:
        assert code.count(point) == 1
        guard = 'if fix && (std.sys.Fs.exists("${ch.state}/' + marker + '") ?? false) { let _ = git(".", ["boundary"]) ?? "" }\n        '
        code = code.replace(point, guard + point)
    # Host delivery can race a duplicate receipt. Repeat the exact admission
    # journal operation and require the already committed result.
    point = "if record.state == \"interrupted\" ||"
    assert code.count(point) == 1
    source.write_text(code.replace(point, """
    if recovering && a.key.contains(":fix:") {
        let (_, replay) = journal(ch,a,std.json.encode(r),true)?
        if replay != saved { fail invalid() }
    }
    """ + point))
    source = folder / "protocol.blood"
    source.write_text(source.read_text().replace("handshake(mut ch)?", """handshake(mut ch)?
    if std.sys.Fs.exists("${ch.state}/client") ?? false {
        probe_client(mut ch) catch { _ => fail invalid() }
    }"""))
    # Treat the optional-work reserve as already reached, without shortening the
    # real deadline: a slow machine must not turn this case into a timeout.
    source = folder / "rpc.blood"
    reserve = "let extra = opts.until.saturating_sub(750_000_000)"
    text = source.read_text()
    assert text.count(reserve) == 1
    source.write_text(text.replace(reserve, """let extra = if std.sys.Fs.exists("${opts.state}/budget") ?? false { 0 } else { opts.until.saturating_sub(750_000_000) }"""))
    source.write_text(source.read_text().replace("measure(opts.state, opts.until)", """
        if std.sys.Fs.exists("${opts.state}/budget") ?? false {
            Sample { taken: 0, busy: 0, memory: Space {}, disk: Space {} }
        } else { measure(opts.state, opts.until) }"""))
    source = folder / "automation.blood"
    source.write_text(source.read_text().replace("enqueue(mut db, Request", """
                    if !std.sys.Fs.exists("${opts.state}/short-scan")? { let _ = git(common, ["boundary"])? }
                    enqueue(mut db, Request"""))
    source.write_text(source.read_text().replace("        result\n    })?", """
        if one_of(opts.rpc, "work.create work.release host.rebind") && std.sys.Fs.exists("${opts.state}/kill-after-commit")? { let _ = git(common, ["boundary"])? }
        result
    })?"""))
    # Advance the observation clock to its deadline after two issue reads. Start past the normal ten seconds.
    source.write_text(source.read_text()
                      .replace("let start: u64 = 0", "let fetched: u64 = 0\n    let start: u64 = 0")
                      .replace("a.last = item.number", "fetched += 1\n            a.last = item.number")
                      .replace("let now = std.sync.wait_clock_ns()",
                               "let now = if fetched >= 2 { until } else { std.sync.wait_clock_ns()+12_000_000_000 }"))
    source = folder / "cleanup.blood"
    checkpoint = "if current != fingerprint"
    source.write_text(source.read_text().replace(checkpoint, """
    if std.sys.Fs.exists("${item.common}/expire") ?? false { item.planned = 0 }
    """ + checkpoint))
    source = folder / "main.blood"
    hook = """
    if args.len() >= 2 && (args[0] == "scan" || args[0] == "pairs") {
        return (if args[0] == "scan" { probe_scan(args[1], args[2])? } else { probe_pairs(args[1])? }) catch {
            Problem { message, .. } => { std.sys.Stdio.eprintln(message)
                return 3 },
            std.sys.IoError { .. } => return 4,
            e => { std.sys.Stdio.eprintln(bsqlite.error_text(e))
                return 5 },
        }
    }
"""
    source.write_text(source.read_text().replace("let args = std.os.args()", "let args = std.os.args()" + hook))
    for file, point, root, marker in [
        ("state", 'let _ = db.exec("PRAGMA user_version=2;', '"."', "kill-migration"),
        ("ledger", 'let _ = db.exec("COMMIT")? // result', "item.common", "kill-result"),
    ]:
        source = folder / (file + ".blood")
        check = f'if std.sys.Fs.exists("{marker}") ?? false {{ let _ = git({root}, ["boundary"]) ?? "" }}\n    '
        if file == "ledger":
            check = check.replace('"kill-result"', '"${item.common}/kill-result"')
        fn = "prepare" if file == "state" else "finish_creation"
        before, after = source.read_text().split("priv fn " + fn + "(")
        assert point in after
        source.write_text(before + "priv fn " + fn + "(" +
                          after.replace("needs {", "needs { std.sys.Process,", 1).replace(point, check + point))
    source = folder / "state.blood"
    commit = 'let _ = db.exec("PRAGMA user_version=5; COMMIT")?'
    source.write_text(source.read_text().replace(commit,
        'if std.sys.Fs.exists("kill-five") ?? false { let _ = git(".", ["boundary"]) ?? "" }\n        ' + commit))
    subprocess.run(["blood", "build", "--dev", "-o", "probe"], cwd=folder, check=True)
    return folder / "probe"


def crash(f, *args):
    result = subprocess.run([probe, "--state-dir", f.state, "worktree", *args],
                            env=f.env, cwd=f.state if f.state.exists() else None, timeout=30)
    assert result.returncode == -9, result


def recovery(f):
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    item, = f.cli("list")
    assert item["state"] == "clean"
    assert ledger.ledger(f) == [("workspace_ready", "confirmed")]
    assert Path(item["path"]).exists()
    plan = f.cli("cleanup", item["id"], "--plan")
    crash(f, "cleanup", item["id"], "--confirm", plan["id"])
    assert not Path(item["path"]).exists()
    assert f.cli("status", item["id"])["state"] == "cleaned"
    assert ledger.ledger(f) == [("detached", "confirmed")]
    assert f.cli("list") == []


def mismatch(f):
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    path, = f.state.glob("worktrees/*/*")
    f.git("commit", "--allow-empty", "-qm", "unexpected", cwd=path)
    item, = f.cli("list")
    assert item["state"] == "creating"
    assert ledger.ledger(f) == [("attention", "held")]
    f.cli("cleanup", item["id"], "--plan", code=3)
    assert path.exists()


def interrupted_copy(f):
    (f.repo / "secret").write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret"])
    crash(f, "create", "--project", f.repo, "--task", "interrupt")
    item, = f.cli("list")
    assert item["state"] == "incomplete"
    assert ledger.ledger(f) == [("attention", "held")]
    assert not (Path(item["path"]) / "secret").exists()
    plan = f.cli("cleanup", item["id"], "--plan")
    f.cli("cleanup", item["id"], "--confirm", plan["id"])
    assert f.cli("list") == []
    assert ledger.ledger(f) == [("detached", "cancelled")]


def partial_copy(f):
    (f.repo / ".git/partial").touch()
    (f.repo / ".git/info/exclude").write_text(".env\n")
    for name in ["secret", ".env"]:
        (f.repo / name).write_text("SYNTHETIC_VALUE")
    cli.approve(f, ["secret", ".env"])
    crash(f, "create", "--project", f.repo, "--task", "partial")
    item, = f.cli("list")
    assert item["state"] == "incomplete"
    assert ledger.ledger(f) == [("attention", "held")]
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
    assert ledger.ledger(f) == [("attention", "held")]
    assert (Path(item["path"]) / "secret").read_bytes() == b"existing"
    plan = f.cli("cleanup", item["id"], "--plan")
    assert plan["discard"]
    f.cli("cleanup", item["id"], "--confirm", plan["id"], "--discard", plan["discard"])


def run(binary):
    global probe
    probe = binary

    def rpc_case(test):
        def exercise(f):
            test(f, probe)
        exercise.__name__ = test.__name__
        return exercise
    with concurrent.futures.ThreadPoolExecutor(2) as clients:
        tree = clients.submit(cli.run, rpc_case(workflow.crash_tree))
        result = clients.submit(fake_deck.verify, probe)
        ledger.run(probe, crash)

        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            rpc_cases = [github.progress, github.crash_scan, rpc.crash_replay, rpc.incomplete, rpc.budget, rpc.unproven, rpc.expired]
            list(pool.map(cli.run, [ledger.live, partial_copy, occupied, interrupted_copy,
                                    recovery, mismatch, *map(rpc_case, rpc_cases)]))
        tree.result()
        result.result()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run(instrument(Path(directory)))
