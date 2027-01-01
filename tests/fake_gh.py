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
assert {"DECK_FORGE_USER_PATH", "SSH_AUTH_SOCK", "GNUPGHOME"}.isdisjoint(os.environ)
store = home / "shared"
if store.exists():
    mode = (home / "mode").read_text()
    if mode == "offline":
        sys.exit(1)
    ref, label_file, started = (store / name for name in ("ref", "label", "started"))
    if (home / "origin").exists():
        ref = home / "origin/refs/heads/deck/issue-1-forge"
        ref.parent.mkdir(exist_ok=True)
    if "--method" in sys.argv and "--input" not in sys.argv:
        assert sys.argv[1] == "api" and sys.argv[3:5] == ["--hostname", "github.com"]
        assert sys.argv[sys.argv.index("--method")+1] == "POST"
        args = dict(arg.split("=", 1) for arg in sys.argv if "=" in arg)
        if sys.argv[2] == "repos/owner/repo/git/refs":
            assert "--include" in sys.argv and args == dict(ref="refs/heads/deck/issue-1-forge", sha=(home/"base").read_text())
            assert label_file.exists()
            if (store / "race").exists():
                (store / (home.name + ".ready")).touch()
                deadline = time.monotonic() + 3
                while not all((store / (name + ".ready")).exists() for name in ("a", "b")):
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            if mode == "before-ref":
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            try:
                with ref.open("x") as f:
                    f.write(args["sha"])
            except FileExistsError:
                print('HTTP/2.0 422 Unprocessable Entity\r\n\r\n{"message":"Reference already exists","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"422"}')
                sys.exit(1)
            if mode == "other-422":
                print('HTTP/2.0 422 Unprocessable Entity\r\n\r\n{"message":"Validation failed"}')
                sys.exit(1)
            if mode == "after-ref":
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            if mode == "lost":
                sys.exit(1)
            print("HTTP/2.0 201 Created\r\n\r\n{}")
        elif "removeLabelsFromLabelable(" in args["query"] or "updateRefs(" in args["query"]:
            deleting = "updateRefs(" in args["query"]
            stage = "delete" if deleting else "unmark"
            assert ref.exists()
            if mode == "before-" + stage:
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            if deleting:
                assert not started.exists() and args["repo"] == "R_repo"
                assert args["ref"] == "refs/heads/deck/issue-1-forge" and args["zero"] == "0"*40
                assert args["base"] == (home / "base").read_text()
                if mode == "race-delete":
                    ref.write_text("f"*40)
                if ref.read_text().strip() != args["base"]:
                    sys.exit(1)
                ref.unlink()
            else:
                assert args["issue"] == "I_1" and args["started"] == "LA_started"
                started.rename(store / "removed")
            if mode == "after-" + stage:
                os.kill(os.getppid(), signal.SIGKILL)
        elif "createLabel(" in args["query"]:
            assert "forge:started" in args["query"] and args["repo"] == "R_repo"
            if label_file.exists():
                sys.exit(1)
            if mode == "before-label":
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            label_file.touch()
            if mode == "after-label":
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            if mode == "label-race":
                sys.exit(1)
        else:
            assert "addLabelsToLabelable(" in args["query"] and ref.exists()
            assert args["issue"] == "I_1" and args["started"] == "LA_started"
            if mode == "reject":
                sys.exit(1)
            if mode == "before-add":
                os.kill(os.getppid(), signal.SIGKILL)
                sys.exit()
            started.write_text("E_second" if (store / "removed").exists() else "E_started")
            if mode == "after-add":
                os.kill(os.getppid(), signal.SIGKILL)
        sys.exit()
def mutation_result(operation):
    result = json.loads((home / "checks").read_text()).get("result")
    if not result:
        return
    (home / "attempted").open("a").write("1")
    if result == "http":
        print("HTTP/2.0 403 Forbidden\r\n\r\n{}")
    elif result == "server":
        print("HTTP/2.0 503 Unavailable\r\n\r\n{}")
    else:
        print("HTTP/2.0 200 OK\r\n")
        print(json.dumps(dict(data={operation: None if result == "graphql" else {"clientMutationId":None}},
                              errors=[dict(type="FORBIDDEN")])))
    sys.exit(1)

if "repos/owner/repo/actions/runs/77/rerun-failed-jobs" in sys.argv:
    mutation_result("rerun")
    assert "POST" in sys.argv
    with (home / "effects").open("a") as log:
        print(json.dumps(["retry",77]),file=log)
    sys.exit(1)
if "repos/owner/repo/pulls/1/requested_reviewers" in sys.argv and "POST" in sys.argv:
    mutation_result("rereview")
    assert json.load(sys.stdin) == {"reviewers":["a"]}
    with (home / "effects").open("a") as log:
        print(json.dumps(["request","a"]),file=log)
    (home / "requested").touch()
    sys.exit(1)
assert sys.argv[1:5] == ["api", "graphql", "--hostname", "github.com"]
assert sys.argv[5:7] == ["-H", "X-Github-Next-Global-ID: 1"]
if "--input" in sys.argv:
    request = json.load(sys.stdin)
    for operation in ("addComment", "addPullRequestReviewThreadReply", "resolveReviewThread"):
        if operation+"(input:" in request["query"]:
            mutation_result(operation)
            assert request["query"].count("mutation ") == 1
            with (home / "effects").open("a") as log:
                print(json.dumps([operation, request["variables"]["input"]]), file=log)
            sys.exit(1)  # effect persisted, response lost
    if "createIssue(input:" in request["query"]:
        mode = (home / "mode").read_text()
        payload = request["variables"]["input"]
        assert payload.keys() == {"repositoryId", "title", "body", "assigneeIds"} and payload["repositoryId"] == "R_repo"
        assert payload["assigneeIds"] == ["U_writer"]
        assert "assignees(first:100)" in request["query"]
        assert request["query"].count("createIssue(") == 1
        with (home / "posts").open("a") as log:
            log.write("1")
        if mode == "reject":
            print("HTTP/2.0 422 Unprocessable Entity\r\n\r\n{}")
            sys.exit(1)
        if mode == "throttled":
            print("HTTP/2.0 429 Too Many Requests\r\n\r\n{}")
            sys.exit(1)
        assert "--include" in sys.argv
        print("HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n")
        if mode in ("denied", "limited"):
            kind = "FORBIDDEN" if mode == "denied" else "RATE_LIMITED"
            print(json.dumps(dict(data=dict(createIssue=None), errors=[dict(type=kind)])))
            sys.exit(1)
        node = dict(number=1, title=payload["title"], body=payload["body"], state="OPEN",
                    repository=dict(id="R_repo"), author=dict(id="U_writer"),
                    url="https://github.com/owner/repo/issues/1")
        users = [] if mode in ("no-assignment", "assignment-error") else [dict(id="U_writer")]
        node["assignees"] = dict(nodes=users, totalCount=len(users), pageInfo=dict(hasNextPage=False, endCursor=None))
        (home / "authored").write_text(json.dumps(node))
        if mode == "assignment-error":
            print(json.dumps(dict(data=dict(createIssue=dict(issue=node)), errors=[dict(type="FORBIDDEN")])))
            sys.exit(1)
        if mode == "kill":
            os.kill(os.getppid(), signal.SIGKILL)
        if mode in ("kill", "lost"):
            sys.exit(1)
        print(json.dumps(dict(data=dict(createIssue=dict(issue=node)))))
        sys.exit()
    assert request["query"].count("createPullRequest(input:") == 1 and request["query"].count("mutation ") == 1
    payload = request["variables"]["input"]
    assert payload["repositoryId"] == payload["headRepositoryId"] == "R_repo"
    assert payload["maintainerCanModify"] is payload["draft"] is False
    assert "SYNTHETIC_VALUE" not in payload["body"]
    if not payload["headRefName"].startswith("deck/task-"):
        assert "Closes #1" in payload["body"]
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
if (home / "typed").exists():
    assert "ForgeIssue" not in query and "label(name:" not in query and "users[]=U_allowed" not in sys.argv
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
if published and (home / "checks").exists():
    published[0]["headRefOid"] = (home / "origin/refs/heads" / published[0]["headRefName"]).read_text().strip()
if mode == "merged":
    published[0]["state"] = "MERGED"
if "ForgeIssue" in query:
    assert "viewer{id login}" in query and "assignees(first:100)" in query
    viewer = "U_other" if mode in ("different","colleague") or (mode == "switched" and "ForgeIssue(" in query) else "U_owner"
    data["viewer"] = dict(id=viewer, login="signed-in")
    users = [dict(id="U_owner")]
    if mode == "other":
        users = [dict(id="U_other")]
    if mode == "unassigned" or (mode == "removed" and "ForgeIssue(" in query):
        users = []
    if mode in ("several","colleague"):
        users.insert(0, dict(id="U_other"))
    if mode == "duplicate_assignee":
        users *= 2
    if mode == "paged":
        users.extend(dict(id=f"U_{i}") for i in range(99))
    assignees = page(users, 101, "more") if mode == "paged" else page(users)
if "ForgeDraft(" in query:
    data["viewer"] = dict(id="U_writer")
    other = dict(number=2, title="REPAIR parser", state="CLOSED", url="https://github.com/owner/repo/issues/2")
    repo.update(activeIssues=page([]), closedIssues=page([other] if mode == "duplicate" else []),
                recent=page([dict(other, createdAt="2026-01-01T00:00:00Z")]), hasIssuesEnabled=mode != "disabled")
elif "ForgeFindDraft(" in query:
    assert "assignees(first:100)" in query
    assert fields["since"] == "2026-01-01T00:00:00Z" and "states:[OPEN,CLOSED]" in query
    if mode == "failed":
        sys.exit(1)
    node = json.loads((home / "authored").read_text())
    if mode == "wrong-repo":
        node["repository"]["id"] = "R_other"
    if mode == "unmarked":
        node["body"] = "edited"
    if mode == "foreign":
        node["author"]["id"] = "U_foreign"
    if mode == "closed":
        node["state"] = "CLOSED"
    nodes = [] if mode == "missing" else [node]
    if mode in ("ambiguous", "partial-body"):
        other = dict(node, number=2, url="https://github.com/owner/repo/issues/2")
        if mode == "partial-body":
            del other["body"]
        nodes.append(other)
    if mode == "closed":
        earlier = dict(node, number=2, body="Other work", url="https://github.com/owner/repo/issues/2")
        repo["recent"] = page(nodes if after else [earlier], 2, None if after else "more")
    else:
        repo["recent"] = page(nodes, 2 if mode == "incomplete" else None)
elif "ForgeTarget(" in query:
    repo.update(defaultBranchRef=dict(name="main"), ref=dict(target=dict(oid=(home / "base").read_text())))
    data["viewer"] = dict(id="U_owner")
elif "ForgePulls(" in query:
    repo["matches"] = page(published)
elif "ForgePull(" in query:
    data["node"] = next(pr for pr in published if pr["id"] == fields["id"])
elif "ForgeEvidence(" in query or "ForgePage(" in query:
    spec = json.loads((home / "checks").read_text()) if (home / "checks").exists() else {}
    mode = spec.get("mode")
    base = (home / "base").read_text()
    head = published[0]["headRefOid"]
    test = "e"*40
    def commit(oid, key):
        return dict(oid=oid, statusCheckRollup=dict(id=key))
    if "ForgeEvidence(" in query:
        repo.update(head=commit(head, "SC_head"), ref=dict(id="REF_1", target=dict(oid=base),
            branchProtectionRule=None, refUpdateRule=None),
            pullRequest=dict(published[0], merged=False, isDraft=False, updatedAt="now",
            mergeable="UNKNOWN" if mode == "unknown" else "MERGEABLE", mergeStateStatus=spec.get("mergeState", "CLEAN"),
            reviewDecision=None, baseRefOid=spec.get("baseRefOid", base), potentialMergeCommit=commit(test, "SC_test") if mode == "merge" else None))
        if mode == "policy":
            del repo["ref"]["refUpdateRule"]
    else:
        key = fields["id"]
        nodes = []
        if key.startswith("SC_") and spec.get("check"):
            check = "FAILURE" if key == "SC_test" else spec["check"]
            run = dict(id="CR_1", kind="CheckRun", context=spec.get("name", "build"), status="COMPLETED",
                       conclusion=check, completedAt="now", isRequired=True,
                       summary=spec.get("text"), checkSuite=dict(app=dict(id="APP_1", databaseId=1),
                       commit=dict(oid=test if key == "SC_test" else head)))
            if mode == "wrong-app":
                run["checkSuite"]["app"].update(id="APP_2")
            nodes.append(run)
            if mode == "status":
                nodes.append(dict(id="ST_1", kind="StatusContext", context="build", state="PENDING",
                                  isRequired=True, author=dict(kind="User", id="U_1"), updatedAt="now",
                                  createdAt="now", commit=dict(oid=head)))
            if spec.get("other"):
                other = spec["other"]
                nodes.append(dict(run, id="CR_2", context="build" if spec.get("duplicate") else "docs",
                                  status="IN_PROGRESS" if other == "PENDING" else "COMPLETED", conclusion=other))
            if spec.get("extra"):
                nodes.insert(0, dict(run, id="CR_2", context="docs", conclusion="SUCCESS"))
        if key == "CR_1":
            for level, message in spec.get("notes", []):
                note = dict(path="a", message=message, title=None)
                if "annotationLevel" in query:
                    note.update(annotationLevel=level)
                nodes.append(note)
        if mode == "thread" and "page:reviewThreads(" in query:
            nodes.append(dict(id="TH_1", isResolved=False, isOutdated=False, path="a", line=1))
        if key == "TH_1":
            nodes.append(dict(id="RC_2" if after else "RC_1", author=dict(kind="User", id="U_a"),
                              commit=dict(oid=head), body="private", createdAt="now", updatedAt="now"))
        if key == "REF_1" and mode == "required":
            nodes.append(dict(id="R_1", kind="REQUIRED_STATUS_CHECKS", parameters=dict(
                requiredStatusChecks=[dict(context="build", integrationId=2)], strictRequiredStatusChecksPolicy=True)))
        if "page:reviews(" in query and (spec.get("human") or spec.get("review")):
            human = spec.get("human")
            nodes.append(dict(id="RV_1", author=dict(kind="User", id="U_a") if human else dict(kind="Bot", id="BOT_1"),
                commit=dict(oid=spec.get("reviewHead", head)), submittedAt="now", updatedAt="now", body=spec.get("body", ""),
                state="CHANGES_REQUESTED" if human else spec["review"]))
            if "olderRejection" in spec:
                nodes.append(dict(nodes[0], id="RV_older", commit=dict(oid=spec["olderRejection"])))
            for i, (state, body) in enumerate(spec.get("tied", [])):
                nodes.append(dict(nodes[0], id=f"RV_extra{i}", state=state, body=body))
        data["node"] = dict(id=key, page=page(nodes, 5 if mode == "missing" else None))
        if key == "TH_1":
            data["node"]["page"] = page(nodes, 2, None if after else "more")
        if mode == "partial":
            response["errors"] = [{"message":"private"}]
elif "ForgeBindings(" in query:
    assert "users[]" not in fields and "users:nodes" not in query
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
    if (home / "authored").exists() and mode != "allowed":
        repo["issues"] = page([])
    if mode == "progress":
        repo["issues"] = page([dict(id=f"I_{i}", number=i) for i in range(1, 8)])
    for item in repo["issues"]["nodes"]:
        item["assignees"] = assignees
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
    assert "ref(qualifiedName:$ref)" in query and fields["ref"] == "refs/heads/" + fields["branch"]
    assert "labels(first:100)" in query and "nodes{id name}" in query
    repo["ref"] = dict(target=dict(oid="a"*40)) if mode == "ref" else None
    repo["issue"]["assignees"] = assignees
    if store.exists():
        if mode == "renew":
            event["id"] = "E_renewed"
        if ref.exists():
            repo["ref"] = dict(target=dict(oid=ref.read_text().strip()))
            if mode == "withdraw" or (store / "withdraw").exists():
                repo["issue"]["assignees"] = page([])
            if mode == "unapprove":
                repo["issue"]["labels"] = page([])
        repo["startedLabel"] = dict(id="LA_started") if label_file.exists() else None
        if (store / "removed").exists():
            mark = dict(id="LA_started", name="forge:started")
            events.extend([dict(event, id=(store / "removed").read_text(), label=mark),
                           dict(event, id="E_removed", kind="UnlabeledEvent", label=mark)])
            repo["issue"]["timelineItems"] = page(events)
        if mode == "reapprove":
            events.extend([dict(event, id="E_old", kind="UnlabeledEvent", createdAt="2026-01-01T00:00:01Z"),
                           dict(event, id="E_new", createdAt="2026-01-01T00:00:02Z")])
        if (store / "pr-exists").exists():
            repo["issue"]["closedByPullRequestsReferences"] = page([dict(id="PR_late")])
        if mode == "redacted":
            events[:] = [e for e in events if e["id"] != "E_removed"]
        if mode in ("reassign", "someone", "redacted"):
            assert "ASSIGNED_EVENT" in query and "on AssignedEvent" in query
            events.append(dict(kind="AssignedEvent", id="E_assignment", assignee=dict(id="U_owner" if mode != "someone" else "U_other")))
        repo["issue"]["timelineItems"] = page(events)
        if started.exists():
            if mode == "marked":
                if (store / "read").exists():
                    os.kill(os.getppid(), signal.SIGKILL)
                    sys.exit()
                (store / "read").touch()
            mark = dict(id="LA_started", name="forge:started")
            repo["issue"]["labels"] = page([*repo["issue"]["labels"]["nodes"], mark])
            events.append(dict(event, id=started.read_text(), label=mark))
            repo["issue"]["timelineItems"] = page(events)
        if mode in ("early-approval", "early-assignment"):
            if mode == "early-approval":
                changes = [dict(event, id="E_old", kind="UnlabeledEvent", createdAt="2026-01-01T00:00:01Z"),
                           dict(event, id="E_new", createdAt="2026-01-01T00:00:02Z")]
            else:
                changes = [dict(kind="UnassignedEvent", id="E_lost", assignee=dict(id="U_owner")),
                           dict(kind="AssignedEvent", id="E_assignment", assignee=dict(id="U_owner"))]
            # Restoration precedes removal of forge:started, even on later scans.
            index = len(events) - int((store / "removed").exists())
            events[index:index] = changes
            repo["issue"]["timelineItems"] = page(events)
    if mode == "started":
        repo["issue"]["labels"] = page([label, dict(id="LA_started", name="forge:started")])
    if published:
        repo["pullRequests"] = page(published)
        repo["issue"]["closedByPullRequestsReferences"] = page(published)
        events.append(dict(kind="ConnectedEvent", id="E_link", subject=dict(kind="Issue", id="I_1"),
                           source=dict(kind="PullRequest", id="PR_1")))
        repo["issue"]["timelineItems"] = page(events)
    if "state title body" in query:
        repo["issue"].update(title="--help", body="edited" if mode == "edited" else "SYNTHETIC_VALUE\x1b[2J")
if store.exists() and "ForgeTarget(" in query:
    data["viewer"] = dict(id="U_other" if mode == "colleague" else "U_owner")
    if mode == "move" and ref.exists():
        repo["ref"]["target"]["oid"] = "b"*40
if mode == "ok" and not published and (home / "respond").exists():
    name = query.split("(")[0].removeprefix("query Forge").lower()
    if name in ("bindings", "issue", "target", "pulls"):
        (home / (name + ".cached")).write_text(" ".join(sys.argv[1:]) + "\n" + json.dumps(response) + "\n")
print(json.dumps(response))
