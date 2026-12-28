#!/usr/bin/python3
"""Installed only on a fixture's PATH. Scripted GitHub GraphQL responses."""
import json
import os
import signal
from pathlib import Path
import sys
import time

home = Path(os.environ["HOME"])
assert os.environ["GH_PROMPT_DISABLED"] == "1"
assert sys.argv[1:5] == ["api", "graphql", "--hostname", "github.com"]
assert sys.argv[5:7] == ["-H", "X-Github-Next-Global-ID: 1"]
if "--input" in sys.argv:
    request = json.load(sys.stdin)
    assert request["query"].count("createPullRequest(input:") == 1 and request["query"].count("mutation ") == 1
    payload = request["variables"]["input"]
    assert payload["repositoryId"] == payload["headRepositoryId"] == "R_repo"
    assert payload["maintainerCanModify"] is payload["draft"] is False
    assert "SYNTHETIC_VALUE" not in payload["body"] and "Closes #1" in payload["body"]
    kill = (home / "kill").read_text() if (home / "kill").exists() else ""
    if kill == "pr-intent":
        os.kill(os.getppid(), signal.SIGKILL)
        sys.exit()
    (home / "input").write_text(json.dumps(payload))
    with (home / "creates").open("a") as log:
        log.write("1")
    head = (home / "origin/refs/heads" / payload["headRefName"]).read_text().strip()
    pr = dict(id="PR_1", number=1, url="https://github.com/owner/repo/pull/1",
              state={"pr-closed":"CLOSED", "pr-merged":"MERGED"}.get(kill, "OPEN"),
              headRefName=payload["headRefName"], baseRefName=payload["baseRefName"], headRefOid="a"*40 if kill == "pr-drift" else head,
              headRepository=dict(id="R_repo"), baseRepository=dict(id="R_repo"),
              author=dict(id="U_other" if kill == "pr-foreign" else "U_owner"),
              body="" if kill == "pr-unmarked" else payload["body"])
    (home / "pr").write_text(json.dumps([pr, dict(pr, id="PR_2")] if kill == "pr-duplicate" else [pr]))
    if kill:
        os.kill(os.getppid(), signal.SIGKILL)
        sys.exit()
    print(json.dumps(dict(data=dict(createPullRequest=dict(pullRequest=dict(id="PR_1"))))))
    sys.exit()
assert all(a in ("-f", "-F") for a in sys.argv[7::2])
fields = dict(arg.split("=", 1) for arg in sys.argv[8::2])
assert fields["label"] == "--help"
query = fields["query"]
assert "$owner" in query and "mutation" not in query
mode = (home / "mode").read_text()
repo = dict(id="R_replaced" if mode == "replaced" else "R_repo",
            owner=dict(id="U_owner", kind="Organization" if mode == "org" else "User"),
            label=dict(id="LA_other" if mode == "recreated" else "LA_label"))
data = dict(repository=repo)
response = dict(data=data)
after = fields.get("after")


def page(nodes, total=None, cursor=None):
    return dict(nodes=nodes, totalCount=len(nodes) if total is None else total,
                pageInfo=dict(hasNextPage=bool(cursor), endCursor=cursor))


published = json.loads((home / "pr").read_text()) if (home / "pr").exists() else []
if mode == "merged":
    published[0]["state"] = "MERGED"
if "ForgeTarget(" in query:
    repo.update(defaultBranchRef=dict(name="main"), ref=dict(target=dict(oid=(home / "base").read_text())))
    data["viewer"] = dict(id="U_owner")
elif "ForgePulls(" in query:
    repo["matches"] = page(published)
elif "ForgePull(" in query:
    data["node"] = next(pr for pr in published if pr["id"] == fields["id"])
elif "ForgeBindings(" in query:
    if "users[]" not in fields and "$users:[ID!]!" in query:
        sys.exit(1)
    if mode == "offline":
        sys.exit(1)
    if mode == "bad_token":
        sys.exit("HTTP 401 SYNTHETIC_VALUE")
    if mode == "unauthenticated":
        sys.exit(4)
    if mode == "proxy":
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
                    "SSL_CERT_FILE", "SSL_CERT_DIR"):
            assert os.environ[key] == "fixture-" + key
    data["users"] = [dict(kind="User", id=v.split("=", 1)[1]) for v in sys.argv if v.startswith("users[]=")]
elif "ForgeIssues(" in query:
    if mode == "partial":
        response["errors"] = [{"message": "SYNTHETIC_VALUE"}]
    if mode == "auth":
        sys.exit(1)
    if mode == "bad":
        print("{")
        sys.exit()
    if mode == "list_failed" and after:
        sys.exit(1)
    n = 2 if after else 1
    many = mode in ("multiple", "list_failed")
    repo["issues"] = page([dict(id=f"I_{n}", number=n)], 2 if many else 1, "more" if many and not after else None)
    if mode == "progress":
        repo["issues"] = page([dict(id=f"I_{i}", number=i) for i in range(1, 8)])
    if mode == "legacy":
        repo["issues"]["nodes"][0]["id"] = "MDU6SXNzdWU1NjE0MTQwOTg="
else:
    assert "ForgeIssue(" in query and "includeClosedPrs:true" in query
    n = int(fields["number"])
    assert fields["branch"] == f"deck/issue-{n}-forge"
    if mode == "progress":
        with (home / "calls").open("a") as log:
            print(n, file=log)
    if mode == "pause":
        (home / f"waiting-{os.getppid()}").touch()
        for _ in range(400):
            if (home / "resume").exists():
                break
            time.sleep(.01)
    if mode == "timeout":
        time.sleep(12)
    if mode == "first_unreadable" and n == 1:
        mode = "truncated"
    label = dict(id="LA_label")
    event = dict(kind="LabeledEvent", id="E_first", label=label, createdAt="2026-01-01T00:00:00Z",
                 actor=dict(kind="User", id="U_owner"))
    events = [event]
    if mode in ("denied", "allowed", "tie", "org"):
        events.extend([dict(event, id="E_remove", kind="UnlabeledEvent", createdAt="2026-01-01T00:00:01Z"),
                       dict(event, id="E_apply", createdAt="2026-01-01T00:00:01Z" if mode == "tie" else "2026-01-01T00:00:02Z",
                            actor=dict(kind="User", id="U_allowed" if mode in ("allowed", "tie") else "U_other"))])
    if mode in ("old_tie", "old_reverse", "reverse"):
        events.extend([dict(event, id="E_2", kind="UnlabeledEvent", createdAt="2026-01-01T00:00:02Z"),
                       dict(event, id="E_3", createdAt="2026-01-01T00:00:02Z" if mode == "old_tie"
                            else "2026-01-01T00:00:01Z")])
        if mode != "reverse":
            events.append(dict(event, id="E_4", createdAt="2026-01-01T00:00:03Z"))
    if mode == "bot":
        event["actor"]["kind"] = "Bot"
    if mode == "deleted":
        event["actor"] = None
    if mode in ("mention", "another") or (mode == "progress" and n < 7):
        events.append(dict(id="U_other", kind="CrossReferencedEvent", source=dict(kind="PullRequest")))
    if mode == "another":
        events.append(dict(events[-1], id="E_another"))
    timeline = page(events)
    if mode in ("long", "failed", "repeat"):
        if after and mode == "failed":
            sys.exit(1)
        if not after:
            timeline = page([dict(event, id=f"E_{i}", label=dict(id="LA_other")) for i in range(100)],
                            102 if mode == "repeat" else 101, "next")
        elif mode == "long":
            timeline = page(events, 101)
        elif mode == "repeat":
            timeline = page(events, 102, "next")
    if mode == "errors":
        response["errors"] = [{"message": "SYNTHETIC_VALUE"}]
    prs = [dict(id="PR_link", state=mode)] if mode in ("OPEN", "CLOSED", "MERGED") else []
    repo["pullRequests"] = page([dict(id="PR_branch", headRefName=fields["branch"])] if mode == "branch" else [])
    repo["issue"] = dict(id=f"I_{n}", number=n, state="CLOSED" if mode == "closed" else "OPEN",
                         labels=page([label], 2 if mode == "truncated" else 1),
                         closedByPullRequestsReferences=page(prs), timelineItems=timeline)
    if published:
        repo["pullRequests"] = page(published)
        repo["issue"]["closedByPullRequestsReferences"] = page(published)
        events.append(dict(kind="ConnectedEvent", id="E_link", subject=dict(kind="Issue", id="I_1"),
                           source=dict(kind="PullRequest", id="PR_1")))
        repo["issue"]["timelineItems"] = page(events)
    if "state title body" in query:
        repo["issue"].update(title="--help", body="edited" if mode == "edited" else "SYNTHETIC_VALUE\x1b[2J")
if mode == "ok" and not published and (home / "respond").exists():
    name = query.split("(")[0].removeprefix("query Forge").lower()
    if name in ("bindings", "issue", "target", "pulls"):
        (home / (name + ".cached")).write_text(" ".join(sys.argv[1:]) + "\n" + json.dumps(response) + "\n")
print(json.dumps(response))
