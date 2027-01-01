"""Offline eligibility through the production stdio child and a temporary gh."""
import fcntl
from pathlib import Path
import sys
import tempfile
import time

import cli
from ledger import rows
from rpc import Peer

config = dict(owner="owner", repository="repo", repositoryId="R_repo", ownerId="U_owner", ownerType="User",
              label="--help", labelId="LA_label", target="main",
              profileId="dev", profileRevision=1)


def ok(reply):
    assert reply["ok"], reply
    return reply["result"]


def error(reply, code):
    assert reply["error"]["code"] == code and reply["error"]["outcome"] == "not_applied", reply


def start(f, dry=False):
    peer = Peer(f, dry=dry)
    peer.start()
    return peer


def scan(peer, key, trigger="manual", dry=False):
    return peer.call("run", key=key, trigger=trigger, dryRun=dry)


def configure(f):
    peer = start(f)
    assert ok(peer.call("config.get")) == dict(revision=0, enabled=False, config=None)
    args = dict(key="config", expectedRevision=0, config=config)
    for changes in (dict(intervalMinutes=4), dict(intervalMinutes=1441), dict(capacity=3),
                    dict(reviewTimeoutMinutes=4), dict(reviewTimeoutMinutes=1441), dict(reviewers=["BOT_1"]*2),
                    dict(expectedChecks=[dict(context="ci", kind="check")]*2),
                    dict(copyPaths=["../bad"]), dict(extra=True), dict(thresholds=dict(extra=True)),
                    dict(allowedUserIds=["U_allowed"]*33), dict(templates=dict(commit="a"*4097))):
        error(peer.call("config.set", **dict(args, config=dict(config, **changes))), "INVALID")
    assert not f.state.exists()
    for old in (dict(reviewers=[]),dict(allowedUserIds=[]),dict(allowNoChecks=False),dict(expectedChecks=[])):
        error(peer.call("config.set", **dict(args,config=dict(config,**old))),"INVALID")
    result = ok(peer.call("config.set", **args))
    assert result["config"]["intervalMinutes"] == 30
    assert ok(peer.call("config.set", **args)) == result
    error(peer.call("config.set", **dict(args, key="new")), "STALE")
    error(peer.call("config.set", **dict(args, config=dict(config, target="next"))), "CONFLICT")
    for trigger in ("manual", "scheduled"):
        error(scan(peer, "off", trigger), "DISABLED")
    error(scan(peer, "off", "feedback"), "INVALID")
    assert ok(scan(peer, "observe", "reconcile"))["started"] == 0
    peer.close()


def evidence(f, mode):
    before = (f.state / "forge.db").read_bytes()
    receipts = rows(f, "select * from rpc_receipts order by key")
    peer = start(f, True)
    cases = dict(unassigned="not_assigned", other="not_assigned", several="claim_pending",
                 paged="incomplete_evidence", duplicate_assignee="incomplete_evidence",
                 removed="assignment_changed", switched="account_changed", started="started_elsewhere", ref="existing_branch",
                 old_tie="claim_pending", old_reverse="claim_pending", reverse="ambiguous_history",
                 allowed="claim_pending", denied="claim_pending", deleted="claim_pending",
                 bot="claim_pending", tie="ambiguous_history", closed="not_open", long="claim_pending",
                 OPEN="associated_pr", CLOSED="associated_pr", MERGED="associated_pr",
                 mention="review_mention", branch="associated_pr", failed="incomplete_evidence",
                 repeat="incomplete_evidence", truncated="incomplete_evidence", errors="incomplete_evidence",
                 timeout="incomplete_evidence")
    for name, reason in cases.items():
        mode.write_text(name)
        result = ok(scan(peer, name, dry=True))
        assert result["actions"][0]["reason"] == reason, (name, result)
        assert result["queued"] == int(reason == "claim_pending") and result["started"] == 0
        if name == "closed":
            assert result["approved"] == result["assignedToViewer"] == 0
        if name in ("other","unassigned","several","denied","paged","duplicate_assignee","started","ref"):
            assert result["approved"] == 1 and result["assignedToViewer"] == int(name in ("several","denied","started","ref")), result
            assert result["partial"] == (reason == "incomplete_evidence"), result
    for name, reason in dict(legacy="legacy_id", replaced="repository_changed", recreated="label_changed",
                             partial="incomplete_evidence", list_failed="incomplete_evidence",
                             auth="incomplete_evidence", bad="incomplete_evidence").items():
        mode.write_text(name)
        result = ok(scan(peer, name, dry=True))
        assert result["reason"] == reason and result["queued"] == 0, (name, result)
    mode.write_text("multiple")
    assert ok(scan(peer, "multiple", "scheduled", True))["queued"] == 2
    peer.close()
    assert (f.state / "forge.db").read_bytes() == before
    assert rows(f, "select * from rpc_receipts order by key") == receipts


def organization(f, mode):
    mode.write_text("org")
    peer = start(f)
    org = dict(config, ownerType="Organization")
    ok(peer.call("config.set", key="org", expectedRevision=1, config=org))
    ok(peer.call("enabled.set", key="org-first", expectedRevision=2, enabled=True))
    peer.close()
    peer = start(f, True)
    assert ok(scan(peer, "member", dry=True))["actions"][0]["reason"] == "claim_pending"
    peer.close()
    peer = start(f)
    ok(peer.call("enabled.set", key="org-off", expectedRevision=3, enabled=False))
    ok(peer.call("config.set", key="user", expectedRevision=4, config=config))
    assert not ok(peer.call("config.get"))["enabled"]
    mode.write_text("allowed")
    enabled = dict(key="on", expectedRevision=5, enabled=True)
    assert ok(peer.call("enabled.set", **enabled)) == ok(peer.call("enabled.set", **enabled))
    other = Peer(f)
    other.hello["args"]["scope"]["revision"] = 2
    other.start()
    error(scan(other, "stale-policy"), "STALE")
    other.close()
    peer.close()


def paused(f, root, trigger, key):
    peer = start(f)
    peer.send(dict(v=2, id="d2", op="run", cap=peer.cap,
                   args=dict(projectId="p1", key=key, trigger=trigger, dryRun=False)))
    for _ in range(300):
        if (root / f"waiting-{peer.p.pid}").exists():
            return peer
        time.sleep(.01)
    raise AssertionError("reader never reached gh")


def race(f, root):
    mode = root / "mode"
    mode.write_text("pause")
    blocked = paused(f, root, "manual", "stale")
    peer = start(f)
    ok(peer.call("enabled.set", key="disable", expectedRevision=6, enabled=False))
    resume = root / "resume"
    resume.touch()
    error(blocked.receive(), "STALE")
    blocked.close()
    assert not rows(f, "select * from queue")
    assert not rows(f, "select key from rpc_receipts where key='stale'")
    resume.unlink()
    ok(peer.call("enabled.set", key="again", expectedRevision=7, enabled=True))
    manual = paused(f, root, "manual", "manual")
    auto = paused(f, root, "scheduled", "auto")
    resume.touch()
    replies = [manual.receive(), auto.receive()]
    manual.close()
    auto.close()
    for response in replies:
        if not response["ok"]:
            error(response, "BUSY")
    mode.write_text("allowed")
    results = [ok(scan(peer, "manual")), ok(scan(peer, "auto", "scheduled"))]
    assert sorted(r["queued"] for r in results) == [0, 1], results
    for reply, replay in zip(replies, results):
        if reply["ok"]:
            assert reply["result"] == replay
    error(scan(peer, "manual", "scheduled"), "CONFLICT")
    assert rows(f, "select state,reserved from work_items") == [("queued", 0)]
    assert rows(f, "select count(*) from queue") == [(1,)]
    assert not rows(f, "select * from worktrees") and not rows(f, "select * from attempts")
    with (f.state / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        error(scan(peer, "busy"), "BUSY")
    peer.close()


def duplicates(f, root):
    peer = start(f)
    ok(peer.call("config.set", key="rename", expectedRevision=8, config=dict(config, repository="new")))
    ok(peer.call("enabled.set", key="new-on", expectedRevision=9, enabled=True))
    for stage in ("detached", "excluded", "merged", "closed", "cleaned"):
        rows(f, f"update work_items set state='{stage}'")
        assert ok(scan(peer, stage))["actions"][0]["reason"] == "existing_work"
    peer.close()
    f.git("clone", "-q", str(f.repo), str(root / "clone"))
    f.repo = root / "clone"
    peer = start(f)
    ok(peer.call("config.set", key="clone", expectedRevision=0, config=config))
    ok(peer.call("enabled.set", key="clone-on", expectedRevision=1, enabled=True))
    assert ok(scan(peer, "second"))["queued"] == 0
    f.git("worktree", "add", "-qb", "deck/issue-2-forge", str(root / "other"))
    (root / "mode").write_text("multiple")
    assert ok(scan(peer, "local"))["actions"][1]["reason"] == "existing_worktree"
    peer.close()


def install(f, root):
    # The macOS /usr/bin/python3 shim can take longer to start than one gh call allows.
    source = Path(__file__).with_name("fake_gh.py").read_text()
    script = source.replace("#!/usr/bin/python3", "#!" + sys.executable + " -S", 1)
    if (root / "base").exists():
        # Replay only identical reads in static workflow fixtures before creation.
        (root / "respond").write_text(script)
        (root / "respond").chmod(0o700)
        script = r"""#!/bin/sh
IFS= read -r mode < "$HOME/mode"
if [ "$mode" = ok ] && [ ! -e "$HOME/pr" ] && [ "$GH_PROMPT_DISABLED" = 1 ]; then
    case "$8" in
        'query=query ForgeBindings('*) key=bindings ;;
        'query=query ForgeIssue('*) key=issue ;;
        'query=query ForgeTarget('*) key=target ;;
        'query=query ForgePulls('*) key=pulls ;;
    esac
    if [ -n "$key" ] && [ -f "$HOME/$key.cached" ]; then
        { IFS= read -r request && IFS= read -r response; } < "$HOME/$key.cached"
        if [ "$request" = "$*" ]; then
            printf '%s\n' "$response"
            exit
        fi
    fi
fi
exec "$HOME/respond" "$@"
"""
    (root / "gh").write_text(script)
    (root / "gh").chmod(0o700)
    f.env["PATH"] = str(root) + ":/usr/bin:/bin"


def personal(f):
    root = f.repo.parent
    install(f, root)
    mode = root / "mode"
    env = {name: "fixture-" + name for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy",
                                               "http_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR")}
    peer = Peer(f, env=env)
    peer.start()
    args = dict(key="set", expectedRevision=0)
    legacy = dict(config, repositoryId="MDEwOlJlcG9zaXRvcnkxMjM=")
    bad = peer.call("config.set", config=legacy, **args)
    error(bad, "INVALID")
    assert bad["error"]["message"] == "legacy_id"
    ok(peer.call("config.set", config=config, **args))
    enable = dict(key="enable", expectedRevision=1, enabled=True)
    for name, code, retry in [("replaced", "STALE", False), ("offline", "GITHUB_UNAVAILABLE", True),
                              ("unauthenticated", "UNAUTHORIZED", False), ("bad_token", "UNAUTHORIZED", False)]:
        mode.write_text(name)
        response = peer.call("enabled.set", **enable)
        error(response, code)
        assert response["error"]["retryable"] is retry
    mode.write_text("proxy")
    ok(peer.call("enabled.set", **enable))
    first = ok(scan(peer, "first"))
    assert first["approved"] == first["assignedToViewer"] == 1 and first["viewerLogin"] == "signed-in"
    assert first["queued"] == 1 and first["actions"][0]["reason"] == "claim_pending"
    mode.write_text("ref")
    held = ok(scan(peer, "held", "reconcile"))
    assert held["started"] == 0 and held["actions"][0]["reason"] == "existing_branch"
    assert rows(f, "select viewer_id from issues") == [("U_owner",)]
    for scenario, reason in [("different","account_changed"), ("unassigned","assignment_changed")]:
        mode.write_text(scenario)
        rows(f, "update workflow set due=0")
        changed = ok(scan(peer, scenario, "reconcile"))
        assert changed["actions"][0]["reason"] == reason and changed["started"] == 0, changed
        assert not ok(peer.call("work.list",view="pending"))["items"]
    mode.write_text("proxy")
    assert not ok(peer.call("work.list",view="pending"))["items"]
    assert not rows(f, "select * from attempts")
    rows(f, "insert into rpc_receipts values ('work','p','w','work.create','saved')")
    rows(f, """with recursive n(i) as (values(1) union all select i+1 from n where i<99)
               insert into rpc_receipts select 'r'||i,'p','w','run','saved' from n""")
    ok(scan(peer, "overflow"))
    assert rows(f, "select count(*) from rpc_receipts where operation='run'") == [(100,)]
    assert rows(f, "select count(*) from rpc_receipts where operation!='run'") == [(3,)]
    replay = ok(scan(peer, "first"))
    assert replay["runId"] != first["runId"] and replay["queued"] == 0
    peer.close()


def progress(f, probe):
    root = f.repo.parent
    install(f, root)
    (root / "mode").write_text("allowed")
    peer = start(f)
    ok(peer.call("config.set", key="config", config=config, expectedRevision=0))
    ok(peer.call("enabled.set", key="enable", expectedRevision=1, enabled=True))
    assert ok(scan(peer, "known"))["queued"] == 1
    peer.close()
    (root / "mode").write_text("progress")
    (f.state / "short-scan").touch()
    for i, dry in enumerate([True, False, False, False, False]):
        peer = Peer(f, probe, dry=dry)
        peer.start()
        result = ok(scan(peer, str(i), dry=dry))
        assert result["partial"] and result["examined"] == (4 if i == 4 else 3), result
        assert sum(a["reason"] == "budget_exhausted" for a in result["actions"]) == (3 if i == 4 else 4)
        assert result["queued"] == (1 if i == 3 else 0)
        peer.close()
    assert (root / "calls").read_text().split() == "2 3 2 3 4 5 6 7 2 3".split()
    assert rows(f, "select number from issues order by number") == [(1,), (7,)]


def crash_scan(f, probe):
    root = f.repo.parent
    install(f, root)
    (root / "mode").write_text("allowed")
    peer = start(f)
    ok(peer.call("config.set", key="config", config=config, expectedRevision=0))
    ok(peer.call("enabled.set", key="enable", expectedRevision=1, enabled=True))
    peer.close()
    child = Peer(f, probe)
    child.start()
    child.send(dict(v=2, id="d2", op="run", cap=child.cap,
                    args=dict(projectId="p1", key="crash", trigger="manual", dryRun=False)))
    assert child.p.wait(timeout=8) == -9
    assert not rows(f, "select * from queue")
    assert not rows(f, "select key from rpc_receipts where key='crash'")
    peer = start(f)
    assert ok(scan(peer, "crash"))["queued"] == 1
    peer.close()


if __name__ == "__main__":
    cli.run(personal)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        f = cli.Fixture(root)
        install(f, root)
        configure(f)
        evidence(f, root / "mode")
        organization(f, root / "mode")
        race(f, root)
        duplicates(f, root)
    print("ok github", flush=True)
