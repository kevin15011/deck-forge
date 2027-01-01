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
    if key.startswith("SC_"):
        for item in nodes:
            if item["kind"] == "StatusContext":
                item["state"] = spec.get("status", "PENDING")
            if "checkSuite" in item:
                if item["conclusion"] == "PENDING":
                    item.update(status="IN_PROGRESS", conclusion=None, completedAt=None)
                item["checkSuite"] = dict(item["checkSuite"], id="CS_" + item["id"], workflowRun=None)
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
            node.update(kind="PullRequestReview", authorCanPushToRepository=spec.get("push", False),
                        editor=None, lastEditedAt=None)
            if spec.get("edited"):
                node.update(editor=dict(kind="User", id="U_other"), lastEditedAt="later")
    if key == "TH_1":
        login = "stranger" if after or not spec.get("trusted") else "writer"
        nodes[0].update(kind="PullRequestReviewComment", editor=None, lastEditedAt=None,
                        author=dict(kind="User", login=login, id="U_"+login),
                        body="trusted" if login == "writer" else "excluded https://example.test")
    if key != "TH_1" and mode != "missing":
        data["node"]["page"] = page(nodes)
