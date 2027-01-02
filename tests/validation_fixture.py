"""Additional response shapes inside the temporary GitHub CLI fixture."""
if "ForgeEvidence(" in query:
    repo["head"]["id"] = "C_head"
    pr = repo["pullRequest"]
    pr.update(updatedAt=spec.get("timestamp", "now"), reviewDecision=spec.get("decision"))
    if spec.get("strict", spec.get("mergeState") == "BEHIND") or spec.get("classic"):
        repo["ref"]["branchProtectionRule"] = dict(
            requiresStatusChecks=True, requiresStrictStatusChecks=spec.get("strict", True),
            requiredStatusChecks=[dict(context="build", app=None)], requiredStatusCheckContexts=["build"],
            requiresApprovingReviews=True, requiredApprovingReviewCount=1, requiresCodeOwnerReviews=False,
            requiresConversationResolution=True, dismissesStaleReviews=False, requireLastPushApproval=False,
            requiresCommitSignatures=False, requiresLinearHistory=True, restrictsPushes=True, lockBranch=False,
            requiresDeployments=False, requiredDeploymentEnvironments=None)
    if mode in ("moving", "moving-target", "base-refresh"):
        marker = home / ("first-" + mode)
        if marker.exists():
            if mode == "base-refresh":
                pr["baseRefOid"] = base
            elif mode == "moving-target":
                repo["ref"]["target"]["oid"] = "b"*40
            else:
                pr["headRefOid"] = "d"*40
        marker.touch()
elif "ForgePage(" in query:
    effects = home / "effects"
    log = [json.loads(line) for line in effects.read_text().splitlines()] if effects.exists() else []
    def replies(parent):
        if spec.get("hide"):
            return []
        return [dict(id=f"IC_forge{i}", kind="IssueComment" if parent == "PR_1" else "PullRequestReviewComment",
                     author=dict(id="U_owner", login="owner", kind="User"), body=payload["body"],
                     updatedAt="later", editor=None, lastEditedAt=None)
                for i,(op,payload) in enumerate(log)
                if op.startswith("add") and parent in (payload.get("subjectId"),payload.get("pullRequestReviewThreadId"))]
    if key == "PR_1" and "page:comments(" in query:
        nodes.extend(replies(key))
    if spec.get("runs") and key.startswith("SC_"):
        nodes.extend(dict(run, id=f"CR_{i}", context=f"build {i}") for i in range(2, spec["runs"]+1))
    if key.startswith("SC_"):
        for item in nodes:
            if item["kind"] == "StatusContext":
                item["state"] = spec.get("status", "PENDING")
            if "checkSuite" in item:
                if item["conclusion"] == "PENDING":
                    item.update(status="IN_PROGRESS", conclusion=None, completedAt=None)
                item["checkSuite"] = dict(item["checkSuite"], id="CS_" + item["id"], workflowRun=None)
                if spec.get("workflow"):
                    item["checkSuite"]["workflowRun"] = dict(id="WR_run", databaseId=77,
                        runAttempt=1+len(log), workflow=dict(id="WF_main"))
        if spec.get("rerun"):
            nodes[1]["checkSuite"] = nodes[0]["checkSuite"]
        if key == "SC_test":
            nodes[0].update(conclusion=spec.get("tested", "FAILURE"), context=spec.get("tested_name", "build"))
        if spec.get("reverse"):
            nodes.reverse()
    if key == "CS_CR_1":
        assert "checkType:LATEST" in query
        nodes.append(dict(id="CR_2", context="build"))
    if key == "PR_1" and "page:commits(" in query:
        for i, valid in enumerate(spec["signed"]):
            nodes.append(dict(id=f"PC_{i}", signed=dict(oid=head if i else "c"*40,
                              signature=dict(isValid=True) if valid else None)))
    if key == "C_head" and "page:deployments(" in query:
        for i, state in enumerate(spec.get("deployments", [])):
            nodes.append(dict(id=f"DEP_{i}", environment="staging", createdAt=f"2026-01-0{i+1}T00:00:00Z",
                              latestStatus=dict(state=state)))
    if key == "REF_1":
        nodes.extend(spec.get("rules", []))
    if "page:comments(" in query and key == "PR_1" and spec.get("comment"):
        nodes.append(dict(id="IC_a", author=dict(id="U_a", kind="User"), body=spec["comment"],
                          createdAt="now", updatedAt="now"))
    if "page:reviewThreads(" in query and nodes:
        nodes[0].update(isOutdated=True, isResolved=spec.get("resolved", False))
    if key == "PR_1" and "page:comments(" in query:
        for i, (author, body) in enumerate(spec.get("comments", [])):
            nodes.append(dict(id=f"IC_{i}", author=author, body=body, updatedAt="now"))
        for node in nodes:
            node.update(kind="IssueComment", editor=None, lastEditedAt=None)
            if node["id"] == "IC_a":
                node["author"].update(login="stranger", id="U_stranger")
    if "page:reviews(" in query:
        for node in nodes:
            if spec.get("reposted"):
                node["id"] += head
            if spec.get("human"):
                node["author"]["login"] = "a"
            node.update(kind="PullRequestReview", authorCanPushToRepository=spec.get("push", False),
                        editor=None, lastEditedAt=None)
            if spec.get("edited"):
                node.update(editor=dict(kind="User", id="U_other"), lastEditedAt="later")
    if key == "TH_1":
        login = "stranger" if after or not spec.get("trusted") else "writer"
        nodes[0].update(kind="PullRequestReviewComment", editor=None, lastEditedAt=None,
                        author=dict(kind="User", login=login, id="U_"+login),
                        body="trusted" if login == "writer" else "excluded https://example.test")

    # Serve nested pages and ordinary continuation requests from the same data.
    import re

    def children(parent, start=0, limit=100):
        if parent.startswith("TH_busy"):
            count = 21 if parent == "TH_busy0" else 1
            items = [dict(id=f"RC_{parent}_{i}", kind="PullRequestReviewComment", body=f"note {i}",
                          author=dict(kind="Bot", id="BOT_1"), editor=None, lastEditedAt=None,
                          updatedAt="now", commit=dict(oid=head)) for i in range(count)]
            if spec.get("unverified"):
                items = [dict(items[0], author=dict(kind="User", login="stranger", id="U_stranger"))]
            if spec.get("public"):
                items = items[:1]
                if spec.get("discussion"):
                    items[0].update(body="as discussed, check the guard",author=dict(kind="User",login="writer",id="U_writer"))
                if spec.get("edit"):
                    items[0]["body"] = "changed"
                items.extend(replies(parent))
                if spec.get("follow"):
                    login = spec.get("login","writer")
                    items.append(dict(items[0], id="RC_new", body=spec["follow"],
                                      author=dict(kind="User", login=login, id="U_"+login)))
        elif parent == "TH_1":
            login = "writer" if spec.get("trusted") else "stranger"
            items = [dict(id="RC_1", kind="PullRequestReviewComment", editor=None, lastEditedAt=None,
                          author=dict(kind="User", login=login, id="U_"+login), updatedAt="now",
                          body="trusted" if login == "writer" else "excluded https://example.test")]
            if replies(parent):
                return page(items + [dict(items[0],id="RC_2",commit=dict(oid=head),createdAt="now")] + replies(parent))
            return page(items, 2, "more")
        else:
            notes = spec.get("notes", []) if parent == "CR_1" else []
            if spec.get("runs"):
                notes = [("FAILURE", f"failure {i}") for i in range(21 if parent == "CR_1" else 1)]
            items = [dict(path=spec.get("annotationPath", "a"), message=message, title=None, annotationLevel=level) for level, message in notes]
        chunk = items[start:start+limit]
        cursor = str(start+limit) if start+limit < len(items) else None
        fault = spec.get("fault")
        if start and fault == "duplicate":
            chunk[0] = items[0]
        if fault == "cursor" and not start:
            return page(chunk, len(items), None)
        return page(chunk, len(items) + int(bool(start) and fault == "total"), cursor)

    if "page:reviewThreads(" in query:
        nodes.extend(dict(id=f"TH_busy{i}", isResolved=False, isOutdated=False, path="a", line=1)
                     for i in range(spec.get("threads", 0)))
        for node in nodes:
            if spec.get("external") or ["resolveReviewThread", {"threadId":node["id"]}] in log and not spec.get("reopen"):
                node.update(isResolved=True)
    nested = re.search(r"nested:(comments|annotations)\(first:(\d+)", query)
    if nested and spec.get("fault") != "missing":
        for item in nodes:
            if item.get("kind") != "StatusContext":
                item["nested"] = children(item["id"], limit=int(nested[2]))
    if key != "TH_1" and mode != "missing":
        data["node"]["page"] = page(nodes)
    if key.startswith("TH_busy") or (key.startswith("CR_") and spec.get("runs")):
        data["node"]["page"] = children(key, int(after or 0))
    def step_page(start, limit):
        items = []
        if spec.get("failedStep"):
            items = [dict(name="successful setup", conclusion="SUCCESS") for _ in range(20)]
            items.append(dict(name=spec["failedStep"], conclusion="FAILURE"))
        return page(items[start:start+limit], len(items), str(start+limit) if start+limit < len(items) else None)

    steps = re.search(r"steps\(first:(\d+)", query)
    if steps:
        assert "name" in query and "conclusion" in query
        if "page:steps(" in query:
            data["node"]["page"] = step_page(int(after or 0), int(steps[1]))
        else:
            for item in nodes:
                if item["kind"] == "CheckRun":
                    item["steps"] = step_page(0, int(steps[1]))
