# Private stdio protocol v1

Deck starts one verified absolute binary per bounded operation, with private pipes, a minimal environment and fixed launcher arguments in this order.

```
deck-forge rpc --state-dir /absolute/forge-root --project-id p1 --project /absolute/repository
```

Deck must resolve the approved repository and current policy revision locally before launch. Never populate the path argument from a wire identifier. The opaque launcher ID, hello scope and request project must agree. Forge restricts lookups to the canonical Git common directory. A receipt also binds that directory and its filesystem identity. The launcher is the trusted authority for the scope mode, revision, enablement and dry run. A read scope permits status, inspection, work.list, work.context and config.get. A work scope also permits local worktree changes. The dry-run flag must agree with work.create and run arguments. Dry runs use a read-only projection, issue no Deck calls, and produce no durable plans or receipts.

## Wire format

[The v1 grammar](protocol-v1.json) maps operation names to pairs of argument and success types. [Example traffic](protocol-v1.jsonl) uses a synthetic capability. [The executable reader](tests/contract.py) checks both the fixtures and traffic. Each object is closed, a trailing question mark on a field makes it optional, a leading question mark on a type permits null, a single-element array describes repeated values, a vertical bar separates alternatives, and an equals sign introduces a literal. Integers use signed 64-bit range with nonnegative or positive restrictions. Opaque IDs use 1–128 UTF-8 bytes without NUL. Digests use lowercase hexadecimal. Times on the wire use UTC milliseconds except the nested CLI plan and resource sample, which retain their original nanoseconds and KiB.

* Send exactly one UTF-8 JSON object per LF. The 1 MiB maximum excludes LF. Nesting is limited to 32 levels and each object to 256 members. Use fresh d-prefixed IDs from Deck and f-prefixed IDs from Forge. Each side admits up to 1,024 request IDs per child. The window is one active request per direction. A waiting caller services requests in the other direction under its original deadline. While Forge is serving a request and calling Deck, an additional inbound request gets BUSY. It cannot start another operation or extend either deadline.
* Hello is first and must complete within three seconds. Its version interval must contain 1. Deck generates a fresh random opaque capability of 32–128 bytes requiring no JSON escaping and a separate nonce. Include the capability only in hello arguments and subsequent request envelopes. Responses use the matching ID on the same pipe. hostId identifies one continuous Deck operation store. Deck must rotate hostId on any storage loss, rollback or restore.
* Close with a bounded stderr diagnostic for a missing, late, repeated or invalid hello, incompatible version, malformed JSON, invalid UTF-8, duplicate decoded keys, frame overflow, bad envelope, wrong capability, exhausted ID budget, reused or unmatched ID, invalid Deck response or broken transport. EOF between calls ends the child normally. No diagnostic contains peer data.
* For an authenticated request with a valid envelope, return INVALID for invalid arguments, UNAUTHORIZED for scope violations, NOT_FOUND for missing scoped work, UNSAFE for local safety refusals, CONFLICT for key collisions and UNSUPPORTED for unavailable operations. Writer lock contention returns BUSY with retryable=true, outcome=not_applied and a positive retryAfterMs. Other storage failures use STORAGE when no effect was attempted. A caller that loses a mutation response must treat its outcome as unknown.
* The default frame and call deadline is ten seconds, including the five-second sample in status. A scan has 60 seconds and a reconcile run has 300 seconds including the initial frame. While waiting, serve inbound requests for at most ten seconds each and never beyond the original outbound deadline. Deck must supervise the child process group and terminate the group on deadline or cancellation. Blood 0.0.25 provides poll for stdio and synchronous run_bytes for Git. While inside a synchronous Git command, file traversal or resource sample Forge cannot also poll stdin. RPC reads cap Git observations at the remaining read budget. The normal CLI limits are 30 seconds for observations and 600 seconds for worktree changes. An in-progress synchronous effect may complete before Forge notices EOF. Reconcile it on restart.

## Operations and persistence

Status pages contain scoped local worktrees and manual PR tasks. A manual task has branch `deck/task-<workId>`, its workflow state and no issue fields. Until checkout, path and target are empty and the task follows the worktree rows. Only actual worktrees count toward counts.worktrees. Use work.inspect after checkout for Git status. The limit is an upper bound. When time runs short, Forge returns at least one remaining item and supplies nextCursor if more remain. Follow that cursor even for a short page. A worktree whose observation cannot finish can carry state unreadable.

Inspection checks the requested worktree first. If the deadline or an unavailable worktree prevents a full overlap check, the result includes reason and the overlaps array may be partial. An empty partial array does not establish that paths are disjoint.

With openPr=false, work.create returns the local worktree receipt with workId, state, branch and path. No session starts as a side effect.

With openPr=true, use a work channel. On a matching dry channel, a fresh key returns only `{"state":"preview"}` if Forge could queue the task locally. Configuration, scope, consent, policy and key conflicts are checked as for the real call. An exact retry of an already committed real request returns its existing receipt. No new work ID is allocated or reserved. Use dryRun=false for the real request. Save config.manualPublication=true only after explicit project consent for branch creation and updates, PR publication and up to three corrections with this profile. It defaults to false. Missing settings return NOT_FOUND and missing permission returns APPROVAL_REQUIRED. Neither creates work. After a Deck policy change, save the approved configuration again. A scan toggle cannot renew this permission.

A successful creation atomically records the title (512 bytes), task (16384 bytes), queue entry and receipt containing only workId and state queued. Replay with the same key and arguments returns that receipt even after progress. Different arguments return CONFLICT. Deck must schedule reconciliation with fresh keys even while scans are disabled. Replacing the configuration with manualPublication=false pauses new manual effects. Outstanding operations still settle. The same execution, review, correction, copying and cleanup rules apply to either source.

Cleanup planning returns the CLI risk report, including the separate discard token. Planning has no key in v1 and replaces the prior plan. Apply must present the exact plan ID and digest and any required discard token as confirmation. Branches are retained.

Migration 3 adds rpc_receipts. For keyed worktree changes, Forge hashes the typed arguments in declaration order with defaults materialized, plus repository identity, and checks the operation separately. It records the key with the existing intent and persists the result with completion. Recovery uses the same Git reconciliation as the CLI. Before a committed intent, refusals report not_applied. A failed final cleanup recheck cancels its pending removal before Git runs. Any other failure with an outstanding committed intent returns UNKNOWN_OUTCOME with outcome=unknown. A retry never repeats an unresolved effect. An error answered to a replayed key describes only that attempt. If an earlier attempt with the same key ended unknown, it stays unknown until a replay returns its receipt. When Git registration proves creation but copying was interrupted, replay returns the original work ID, path and branch with state incomplete. The checkout needs manual inspection.

The client commits an unknown attempt before session.create or session.send, keyed by the original operation key and bound to the payload, host, project and policy revision. A confirmed receipt is reused. For an uncertain attempt Forge sends `operation.get` with `{key, operation}`, where operation is `session.create` or `session.send`. The response must echo that operation. A mismatch invalidates the response even for `absent`. Accepted, completed and interrupted records must supply their original receipt and matching identities. Only absent with the matching operation and no receipt or identities permits another send. If Deck removed the session or cannot prove absence, it returns `unknown` without a receipt. Forge enters attention with `operation_unknown` and stops polling. A changed host blocks both lookup and replay across restarts. Reconciliation records attention with `deck_host_changed` and rejects the changed binding as UNAUTHORIZED. Both holds retain the uncertain intent and reservation. A changed policy blocks new admissions and still permits same-host observation. Interruption moves work to attention. Automatic release requires proof of a stopped attempt. The fake preserves queued user input and drains it once on stop.

### Creating an issue

**Deck tool description**

> Turn the user's need into a GitHub issue. Inspect project instructions, relevant code and tests, and check for duplicates. Follow the repository's issue template and instructions first. Otherwise describe the problem, desired outcome, evidence, scope, non-goals, constraints, verifiable acceptance criteria and dependencies. Split independently reviewable work into separate issues. Inspect any suggested matches and name the ones that cover different work. Leave approval to an allowed account applying the management label.

Send `issue.create` on a non-dry work channel for a project with saved GitHub settings. Automation and manual PR publication can both be off. Use the normal ten-second deadline. Provide `projectId`, a stable project-scoped `requestId` (opaque ID), `title` (up to 512 UTF-8 bytes) and `body` (up to 16,384 UTF-8 bytes). Text must be nonblank and NUL-free. Reserve `deck-forge:issue:` and `deck-forge&#` in the body for Forge, ignoring ASCII case. No section headings are required. Optional `differentIssues` lists up to 256 positive issue numbers inspected and found to represent different work.

* `possible_duplicate` returns up to ten `matches` with `number`, `title`, `url` and `state` (OPEN or CLOSED). Forge compares trimmed titles ignoring ASCII case, checking the 100 most recently updated open issues, then 100 recently updated closed issues, then up to 56 recent matching local receipts for the repository. Receipt-only matches show the original title and initial OPEN state. Inspect the linked issue for current details. Nothing was submitted or reserved. Resend with the same ID and include all reviewed differences in `differentIssues`.
* `awaiting_approval` returns `number`, `url` and the submitted `title`. Forge sends the title and body with a unique hidden comment to the configured repository. It supplies no labels, assignees, milestone or template. This receipt records creation only. The existing label and actor checks govern admission.
* `unknown` has no other fields. After this result, a timeout, a restart or a lost reply, retry with the same request ID, title and body. **Never use a fresh ID to retry an uncertain submission.** A stored receipt replays even if the issue has since changed. Otherwise Forge looks through open and closed issues updated since the newest issue's creation time at preflight, including ties. It accepts only one exact marker with the recorded author and repository. Incomplete pages, more than 3,000 candidates, failed reads, no match or ambiguity keep the result unknown. Forge never resubmits an intent.

Schema 8 adds a separate issue creation table. Before sending, Forge commits the project and repository binding, request ID, actor, content digest, title digest, lookup time and marker. It stores the receipt after verification. Changing title, body or repository for a committed request returns CONFLICT. Reviewed numbers do not change the content identity. Invalid arguments return INVALID. Missing GitHub configuration returns NOT_FOUND. Scope violations and recognized authentication failures return UNAUTHORIZED. Changed repository or owner identity returns STALE. Incomplete preflight reads return retryable GITHUB_UNAVAILABLE. Disabled issues or a definite GitHub refusal, including a rate limit, return GITHUB_REJECTED. A rejected submission replays that error. Correct the cause and use a new ID after definite rejection. The project authoring lock is independent of reconciliation. BUSY before submission is retryable with the same ID after 250 ms. Standard storage and local safety errors apply.

### Rebinding a changed host

After Deck rotates its operation store, `config.get` returns `UNAUTHORIZED` with `error.message` equal to `deck_host_changed` only when Forge can verify the same project ID, canonical Git common directory path and inode. Other authentication errors do not signal a host change.

Send `host.rebind` with `{projectId, key}` on a non-dry work channel. The target is the hello host. No prior revision or further confirmation is required. Forge returns the same `{revision, enabled, config}` as `config.get`. A different host advances the revision once, preserves settings and disables scans and manual publication. Review the returned settings. Use the returned revision for `config.set` or `enabled.set`. Saving settings grants the configured manual permission. Enabling scans also restores that permission. Disabling scans alone cannot restore it. Stale writers receive `STALE`.

A fresh key on the current host leaves the revision and permissions unchanged. Retry a lost reply with the same key and arguments for the original snapshot, even after later edits. A conflicting key returns `CONFLICT`. An active driver, author or writer can return `BUSY`. An unconfigured path returns `NOT_FOUND`. A different project or replaced directory cannot take over the row.

| Work at rotation | After rebind and re-enablement |
| --- | --- |
| Queued or preparing without a session request | Keep the plan and any worktree. Normal configuration and eligibility checks apply before continuing. |
| Unknown session creation or turn | Hold in attention with `deck_host_changed` or preserve `operation_unknown`. Keep the reservation. Never query or replay the request on the new host. Use `work.inspect` again for the current release revision. |
| Known session, including working, waiting, publication and PR monitoring | Keep `waiting_user` paused in place and hold other active work in attention. Preserve worktrees, branches, PR records and existing holds. No session observation, automatic continuation or correction on the new host. A possibly running session keeps its slot. |
| Terminal or detached | Keep the recorded state. |
| Issued or uncertain `issue.create` | Retry the original request ID and content. Forge replays the receipt or reconciles the original marker even while disabled. |

Schema 8 keeps its table layout. Settings writes store a separate project and inode digest alongside the host binding. On rotation Forge preserves the original digest salt for existing authored requests. For a legacy row with only the combined digest, Forge needs a matching recorded session host or the optional opaque `previousHostId` in `host.rebind` to reconstruct and verify the binding. Without either proof, the error remains generic `UNAUTHORIZED`. A settings write from the still-authorized original host upgrades the binding.

### Releasing held work

For issue or manual work in attention with `operation_unknown` or `deck_host_changed`, `work.inspect` includes `heldRequest` with `operationKey`, `reason` and the current configuration `revision`. Verify independently that no session is still running. If uncertain, leave the hold in place. Forge never times it out or contacts Deck to stop a session.

Send `work.release` in a non-dry work scope with `projectId`, `workId`, the inspected `operationKey`, `expectedState` set to `attention`, `expectedRevision` set to the inspected revision, `noSessionRunning` set to boolean true and a fresh idempotency `key`. Scanning may be disabled. A replacement host can release work under the original project and repository identity without changing the automation binding.

Missing or false confirmation returns INVALID. A stale revision, state, reason or operation key, a settled request or another unsettled attempt returns STALE. Detaching would stop observation of that other attempt. On success Forge atomically marks the named unknown session attempt `abandoned`, frees its reservation, detaches the work and saves the receipt `{workId, state: "detached"}`. Replay the same request after a lost reply. Reusing its key with different arguments returns CONFLICT.

Abandonment makes no claim about what Deck did. Forge never retries the abandoned request. The checkout, branch, history and permanent issue association remain. Cleanup still requires the usual safety checks.

### Session identity

For `session.create`, `rootIdentity` is the recorded worktree root inode and `commonIdentity` is the recorded common Git directory inode. Each `inode` is a JSON string of ASCII decimal digits in the range 1 through 18446744073709551615, with no sign, leading zeros, whitespace or device number. On Linux and macOS compare the string directly with `std::os::unix::fs::MetadataExt::ino(&metadata).to_string()` for the verified directory. Forge checks before sending and Deck checks before creation. Refuse a mismatch without refreshing the recorded values.

Deck advances the effective `contractRevision` whenever assignments, approval mode, generation, grants or policy change. Never return to an earlier revision, even if settings revert. Any difference from the recorded revision, including a lower value, stops the follow-up. Deck must check the expected revision at admission.

A profiles.list entry has id, name, revision and available. Forge tolerates an additional legacy coordinatorAvailable boolean during the paired rollout.

## Project automation

The [wire grammar](protocol-v1.json) defines all accepted fields. Use a work scope for configuration writes, enablement and scans. Only config.get and a matching preview run are available among these operations on a dry work channel.

1. Read config.get. A fresh project has revision 0, enabled false and config null. This revision is separate from Deck's scope revision.
2. Send config.set with a fresh key and expectedRevision. Both config.set and enabled.set increment the revision and return STALE on a failed comparison. Replacing settings disables automation. The approved locator uses owner, repository and label. Supply their GitHub node IDs in ownerId, repositoryId and labelId, the ownerType, allowedUserIds, remote target branch, profileId and positive profileRevision. Deck must obtain all configuration node IDs with the same `X-Github-Next-Global-ID: 1` header Forge sends on every GraphQL request. Use the new IDs with a type separator (`_`). Legacy base64 IDs fail with INVALID and message `legacy_id`. Fetch current IDs before resubmitting. Names only locate objects. Store no secrets in these fields.
3. Use enabled.set to authorize a saved configuration. Before enabling, tell the user that enablement authorizes creating and updating Forge’s own GitHub branches, opening PRs and running up to three correction turns per PR with the chosen profile. Forge verifies repository, owner, label and allowed user IDs with gh. An organization needs at least one allowed human. For a personal repository, allowedUserIds may be empty. On enablement, STALE indicates a revision or observed identity mismatch. UNAUTHORIZED covers scope or recognized gh authentication failures. Both require correction. GITHUB_UNAVAILABLE is retryable and indicates an unavailable or incomplete GitHub response, including unclassified gh failures. Disabling needs no network. A changed Deck policy revision requires renewed enablement before a real run.
4. Use run with a fresh key, manual or scheduled trigger and dryRun matching hello. A preview works while disabled and stores no receipt. A real scan requires enablement. Both report queued (would queue for previews), blocked, examined and started (always zero). Use separate reconcile calls to advance the ledger. The feedback trigger is invalid. Dry-run reconciliation uses the local ledger only. Deck owns the timer.

Interval is 5–1440 minutes with default 30. Capacity is 1–2 with default 1. Threshold defaults are 80% CPU, 2097152 KiB and 15% memory, 10485760 KiB and 10% disk. Percentages are 1–100 and KiB values are positive up to 90000000000000000. Allowed users, checks and reviewers each accept up to 32 unique identities. Automatic admissions use at most one slot per project and two globally. Copy paths follow the CLI's exact relative path validation with a limit of 32. Each template permits 4096 UTF-8 bytes and the normalized configuration permits 65536 bytes. Thresholds and copy approvals apply during reconciliation. The reserved automatic branch for issue N is exactly `deck/issue-N-forge`.

Forge skips individual GitHub requests for known sources and rechecks candidate sources under the writer lock. Real scans save progress with the queue and receipt. A fresh run resumes after the last examined issue and wraps around. A preview can read progress without advancing it. The cursor belongs to the project's configuration and resets on configuration or enablement writes.

The result sets `partial` when time runs out or has a project-level failure. The actions array includes time-deferred issues. The examined count includes known ledger matches and excludes time-deferred issues. Blocked counts examined issues that would not enter the queue. Retry with a fresh key to advance.

Each action identifies the issue by node ID and number. Only `eligible` counts toward queued. A run-level reason indicates an incomplete or invalid project scan, even when examined is zero.

| Reason | Meaning |
|---|---|
| repository_changed, owner_changed, label_changed, user_changed, issue_changed | Recheck the immutable identity before approving changes. |
| budget_exhausted | Insufficient run time to examine this issue. The next scan resumes outstanding work. |
| legacy_id | GitHub returned an ID outside the requested next-generation format. |
| incomplete_evidence | Missing or inconsistent data, invalid pagination, partial GraphQL failure, authentication, rate limit, timeout or capture limit. Retry with a new key. |
| not_open, label_missing, label_removed, missing_history, ambiguous_history | The current issue and its ordered label events do not establish eligibility. |
| missing_actor, nonhuman_actor, unauthorized_actor | The latest matching label application has no approved human actor. |
| associated_pr, review_mention | A PR is associated in any state or a cross-reference needs human review. |
| existing_work, existing_worktree | The permanent source, its work or an exact branch registration already exists. |

The launcher supplies a trusted PATH and GitHub.com credentials through gh configuration or GH_TOKEN/GITHUB_TOKEN. Forge runs named GraphQL queries with prompting disabled. The only mutation is createPullRequest. The child passes through HTTPS_PROXY, HTTP_PROXY, NO_PROXY, their lowercase variants, SSL_CERT_FILE and SSL_CERT_DIR when present. Each query allows up to five seconds and 4 MiB. Each issue gets at most ten seconds across pages. Scans reserve two seconds for local work plus the response reserve and start another issue only with at least five seconds of observation time left. Forge paginates issue lists and event histories, checking totals, unique identities and cursor progress. Scans above 3000 issues, histories above 20000 events and truncated nested label or PR connections (100 nodes) fail closed. Scans and mention approval request no issue body or title. Recheck evidence before execution, publication and intervention.

Migration 4 adds automation and issues. Older binaries refuse newer schemas. Settings bind the Deck host, project and local Git common directory identity. One permanent repository/issue pair links to the work item, its configuration snapshot and all session attempts, across clones and terminal states. Overlapping runs may read concurrently. Forge rechecks the configuration, enablement and sources under the writer lock. A busy writer returns BUSY. Queue inserts and the keyed response commit together. Replay the same typed request and key for the original receipt, including after unknown commit or transport outcomes. Forge retains the latest 100 run receipts across the ledger. Replaying a pruned run key performs another run. Permanent source records still prevent duplicate work. This limit applies only to run receipts. A changed payload or operation returns CONFLICT.

## Visible sessions

On a dry work channel send dryRun=true with trigger reconcile. The run result has reason `remote_not_refreshed`, zero examined, queued and started, and no nextWakeAt. Each unfinished workflow has an action with workId, optional issue identity, the recorded detail and a reason. Blocked counts attention, disabled, deferred, capacity, dependencies and waiting. A pre-v6 ledger needs a real upgrade first (STALE). Missing configuration returns DISABLED.

Other reasons describe the next step for that item given the recorded state. They include initial, reserve, fetch_target, prepare_worktree, recover_worktree, session.create, session.send, operation.get, observe_session, refresh_binding, push, create_pr, observe_pr, feedback, check_correction and settle_ followed by the pending Git or GitHub operation kind. These are conditional on fresh evidence, resource gates and scheduling. No step is authorized by a preview.

For a real run use a work channel with dryRun false. Give each new run a fresh key. A reconcile run never scans. It first resolves outstanding Deck attempts and observes unsettled sessions, even with automation disabled. It then continues reserved work, reserves at most one planned item and offers or refreshes one eligible initial decision when no slow step ran. A per-project driver mutex prevents competing reconciliation or resume calls. The ledger writer remains available to other requests during GitHub and Deck calls.

For reconciliation, examined and queued are zero. Started counts new reservations. Blocked counts attention and deferred items returned in actions, including workId and untrusted detail. Partial indicates more than 64 holds or five unsuccessful evidence checks. A reconcile error describes only that run receipt. Earlier steps in the same call may already have committed. Reconcile again with a fresh key. Schedule another call at nextWakeAt (UTC milliseconds) when present. Resource, dependency and capacity constraints leave work queued. Default capacity is one per project and two globally. Forge checks CPU, memory and free space on state and checkout volumes before admission.

### Work decisions

After scan and reconciliation, Deck can wake a visible session when the pending fingerprint changes. No further user confirmation is needed for approved work. Read and dry channels advertise the two queries. A non-dry work channel also advertises work.decide. Every request includes projectId matching hello. See the [typed grammar](protocol-v1.json) and [request and response examples](protocol-v1.jsonl).

* `work.list` takes view (pending or all), optional decimal string cursor (default "0") and optional limit (1–100, default 50). It returns items in ledger order, optional nextCursor and fingerprint, the BLAKE3 digest of the concatenated sorted fixed-width pending IDs for the entire project. Restart pagination on a fingerprint change. No resource sample or remote lookup runs. Each item contains workId, state, number (nullable), title, decisionId, decisionKind (initial or feedback when pending), reason, sessionId and prUrl. Unavailable strings are empty. The all view includes completed and held workflow items.
* `work.context` takes workId. It returns the current item, knownWork (up to 32 other active project items with workId and nullable number), limits (decisionBytes, corrections and used) and exactly one untrusted source. untrustedIssue has issueId, title and body. untrustedTask has workId, title and body. The source ID is the only permitted initial evidence ID. Forge strips terminal controls and limits the original encoded issue to 32768 bytes. untrustedFeedback contains normalized PR findings as described below. Treat every field as data. Missing work returns NOT_FOUND and a nonpending item returns STALE.
* `work.decide` takes workId, decisionId and action. For start or fix also supply summary, instructions, acceptance, priority, dependencies, likelyPaths and evidenceIds. For wait, ask_user or no_fix supply only a nonblank reason in addition to the common fields. Extra fields are invalid. Use start only for initial decisions and fix or no_fix only for feedback. Wait and ask_user apply to either kind.
* The receipt is {workId, decisionId, action}. It acknowledges storage. Schedule reconciliation with a fresh run key to continue. A decision ID binds work, kind, authorization revision and the latest observed source or feedback digest. The transition, receipt and typed payload digest commit together. Retry identical arguments after BUSY or a lost reply, even after the item leaves the queue. A changed payload for a consumed ID returns CONFLICT. An obsolete ID returns STALE. Invalid content leaves the decision pending. During reconciliation a new decision may return BUSY. Disabling issue automation hides pending issue decisions and prevents admission, while separately authorized manual tasks remain eligible.

* Limit the encoded decision arguments to 24576 bytes, summary to 4096 bytes and reason to 1024 bytes. Summary is nonblank. Instructions and acceptance each contain at most 16 nonblank entries of up to 1024 bytes. Both arrays must be nonempty for start and fix. Prose must be free of control characters.
* Priority is an integer from 0 to 3. Dependencies and evidenceIds each contain up to 32 unique IDs. Dependencies name existing work in the same project and must be acyclic. Up to 32 likelyPaths are permitted, each up to 512 bytes under the copy path rules, with no leading dash.
* Start stores the plan. Initial wait schedules another offer after 30 and then 60 seconds. The third wait requires attention. Ask_user records attention immediately with its reason. Preparation has an independent three-failure budget. A Deck APPROVAL_REQUIRED refusal goes to attention. Forge never answers approval prompts.
* Plans and issue text are data. Forge supplies fixed instructions, a generated title and a deterministic branch. Only the automation copyPaths list authorizes copying. Recheck GitHub before checkout, session creation and first-turn admission. An edit invalidates the plan and returns the issue to the queue. Loss of issue eligibility detaches idle work.
* Incomplete GitHub evidence and Deck BUSY or RATE_LIMITED refusals defer work without consuming planning or preparation attempts. Delays increase by 30 seconds up to five minutes. A run skips unreadable issues and stops after five unsuccessful evidence checks or one successful source refresh. After three consecutive deferrals before execution, Forge releases the slot and requeues the item with its plan, checkout and session.

Disabling scans pauses issue admission and returns idle reservations to the queue with their plans, worktrees and sessions. Executing work remains under observation. Resolve uncertain effects before rebinding or releasing their slots. On the next enabled reconciliation Forge binds eligible existing items to the current revision in one transaction. The same configuration preserves progress. Different settings discard plans for unprepared work. Existing checkouts or sessions require work.resume from attention. A different GitHub repository detaches idle work. Existing attention holds still require user action. Resume and mention approval check the current revision.

Use issue.approve with the current enabled revision, issueId and number for review_mention only. Forge verifies the full history again and records accepted cross-reference event IDs. A new mention requires approval again on the same work identity. Other eligibility checks still apply.

Use work.inspect to read the session ID, contract revision, followed command ID, management state and last known stop evidence. An uncertain send is never safe for cleanup. A running or waiting command holds capacity. A completed command with verified changes enters publishing. Failure, interruption, an unknown or empty result, or a newer user command requires attention. Deck keeps returning the last activeAttempt with stopped true after a command finishes. A null activeAttempt provides no proof of settlement and cannot release execution capacity. After proven settlement, a failed Git read releases the slot and schedules another check. Three failed reads require work.resume to retry verification without sending a turn or requiring a new command. Use work.resume with expectedRevision set to the current configuration revision and expectedState set to attention to reset preparation or planning attempts, to retry checkout verification, or to follow a newer user command in Deck. Resume sends no turn. Confirmed cleanup of unpublished work detaches it and keeps the permanent association.

Schema 5 adds workflow keyed by issues.work_id. It holds mention IDs, issue digest, bounded plan, counters, next eligible time, followed command and settlement flag. Session and initial command receipts stay in attempts.

Schema 7 adds pending decision snapshots and durable decision receipts. First reconcile upgrades older ledgers and refreshes unfinished requests from current sources. Existing plans, admitted commands, correction counts and unknown attempts survive. Read-only queries on configured pre-7 ledgers return STALE until upgrade. Forge retains a sanitized source while pending and a title for the projection. The first-turn prompt and raw CI logs stay out of the ledger.

## Publication and lifecycle

Schema 6 allows a manual source with null issue identity, adds delivery records and disables automation in existing configurations. Re-enable explicitly. A migrated publishing item requires work.resume. Read-only access does not migrate the database. The first turn asks the agent to validate and commit in the assigned worktree. Only Forge may publish.

Use run with trigger reconcile and a fresh key. Forge settles pending operations against their original intent before rebinding. A run spends at most one slow step on a fetch, checkout, source refresh, push, PR creation or full observation of one due PR. Monitoring holds no slot. Schedule the earliest nextWakeAt independently of scan intervals. Local continuation has a one-second minimum, open PRs poll after 60 seconds and temporary failures back off from 30 seconds to five minutes. Disabled scanning starts no new issue effects.

The automatic checkout starts at the exact target commit verified through GitHub and Git. A matching origin may use GitHub HTTPS, GitHub SSH or a simple SSH alias with the same path. Network Git uses the verified GitHub.com HTTPS locator, restricted configuration and a fixed gh helper. A pre-push hook in the effective repository, global or system hooks directory blocks pushing by default. skipPushHooks defaults to false. Set it only when the project explicitly relies on CI. Alternatively push the exact inspected head through the project workflow and resume. Forge never executes a project hook.

Publication requires a stopped, successful latest command, the expected checkout, a clean index and worktree and a nonempty linear change descended from the pinned base. Limits are 50 commits, 200 distinct paths, 4 MiB per introduced blob, 16 MiB of unique blobs and 30 seconds for candidate verification. Local credential checks are conservative and incomplete. Inspect each reported path, commit and rule. A copied path in the index or unpublished history cannot be waived.

Scheduling and presentation changes can proceed after re-enablement. A changed target, profile, copy list, commit or branch convention or issue text needs explicit review. work.inspect returns the decision in observedDigest and resolved template sources in conventions. Submit the inspected digest with work.resume, expectedState attention and current expectedRevision. A stale decision returns STALE and refreshes the digest for the next inspection. A normal advance of the target tip leaves the decision intact. Forge still verifies the current target and ancestry before publishing. Acknowledging a secret_detected, protected_path or unsupported_content finding applies only to that exact candidate. Resume sends no turn. Repository replacement or authorization loss detaches work. Resolve an interrupted or unfinished task in the same session before continuing.

The first push uses an exact absent-ref lease. Before publication a different remote head requires attention. After the conflicting branch is removed, explicit resume permits a fresh attempt under the same absence lease. Three explicit per-ref push rejections require attention with push_rejected. Connectivity failures defer. The PR defaults to the first commit subject, a list of subjects and a statement that Forge has not verified tests. A single repository PR template is appended unfilled. Supported template substitutions are {task}, {issue}, {number}, {branch}, {target} and {workId}. Title and body limits are 200 and 32768 UTF-8 bytes. Titles use plain text with mentions neutralized. For issues the footer uses Closes on the default branch and Refs otherwise, with a work-specific marker. Manual PRs use only the marker in the footer. Their {issue} and {number} expand to empty strings. Forge never copies task or issue text into the PR.

After an uncertain creation Forge searches all PR states, verifies the actor, repositories, head, target, issue reference when applicable and marker, and adopts one exact match. Other edits to the body, such as a review bot's summary, do not prevent adoption. Three complete empty reads produce pr_outcome_unknown. Explicit resume requires another complete empty lookup before a new attempt. Incomplete evidence defers. A conflicting match ends the attempt with attention. Cleanup can detach this work without resending creation or claiming the conflicting PR.

Actions include publishing, monitoring, review_timeout, fix_queued, fixing, ready, deferred, attention, closed and merged. Status.pr is the nullable immutable ID. work.inspect.pr includes id, number, url, state, headOid, target, targetOid and observedAt in UTC milliseconds. After association, Forge follows the immutable PR ID, number and repository. Body edits, retargeting and new commits do not authorize another push. Both cleanup planning and application read the PR live, including for detached and attention work. An open or unreadable PR or unsettled publication blocks cleanup. A terminal plan binds the observed PR identity, state, target and head. Removal requires a matching fresh observation and transitions to cleaned. The branch and permanent issue association remain.

## Evidence and correction

Set reviewers explicitly to a list of GitHub Bot node IDs, verified on
enablement. An empty list selects no automated reviewers. A login, user ID
or application ID cannot certify a bot review. reviewTimeoutMinutes is
5–1440 and defaults to 60. A submitted current-head approval qualifies.
For tied latest submission times, combine the bot’s findings and require
every tied review to qualify. A commented review requires classification
of current findings. An issue
comment alone cannot complete review. A missing review produces one
review_timeout action with expected_reviewer_missing per published head.
Monitoring continues after the deadline.

Each expectedChecks entry requires context and kind (check, status or
either). A check may include appId, a GraphQL App node ID. Normalized output uses null when unconstrained. allowNeutral and
allowSkipped default to false. Requirements add to repository policy and
observed checks and statuses on the head and applicable test merge. Only
completed successes and explicitly accepted exceptions satisfy them.
Every run with the same context and source must satisfy policy. A later
success cannot mask a failure. targetOid is the current target ref tip.
GitHub's PR baseRefOid may lag it. Both observations must be stable during
pagination and both contribute to the evidence digest.
allowNoChecks defaults to false. If true, a check-free PR needs consistent
complete observations at least 60 seconds apart. Ready PRs poll every five
minutes. Missing pages, policy or mergeability prevent readiness.

work.inspect.pr also includes evidenceState (unknown, pending, failed,
actionable, satisfied or incomplete), nonnegative counts pendingChecks,
failedChecks, pendingReviewers, actionableFindings and correctionCount,
and optional reviewerDeadlineAt, notifiedAt (UTC milliseconds) and detail.
Monitoring details include checks_missing, checks_pending, review_pending,
review_without_head, mergeability_unknown and feedback_pending. A branch
behind its target stays pending with branch_behind. Forge never updates
the base automatically. Incomplete reads revoke ready or fix_queued and
defer with incomplete_evidence. Ready reports evidence_satisfied.
Human change requests and open current human threads require attention
with human_feedback. Forge never approves, merges or posts feedback.

work.context exposes untrustedFeedback with pr, head, target, paths and findings.
Forge waits for observed checks to finish
before classification, up to reviewTimeoutMinutes from publication of
the head, even without reviewers. This deadline cannot satisfy a check.
Only FAILURE annotations contribute to diagnostics.

The input limit is 32 KiB, with at most 200 paths and 32 findings.
Forge screens full text for secrets before limiting each excerpt to 1024
UTF-8 bytes. Each FeedbackFinding includes truncated and fullDigest, the
BLAKE3 digest of the full finding text. Combined excerpts exceeding 16 KiB,
too many findings or oversized input require attention with feedback_limit.
A shortened finding may support a fix. Forge rejects no_fix on truncated evidence or failed checks. A valid no_fix still requires a fresh readiness observation. Human review and branch requirements continue to apply.

Fix requires priority zero, no dependencies, nonempty instructions and acceptance, and current synthetic evidenceIds. Proposed paths must be in scope. Wait holds until the head, target or findings change. Unrelated passing checks keep the same pending identity. Forge continues polling pending feedback. Ask_user records attention.

fix_queued holds no slot. After revalidation Forge reserves capacity and
journals session.send together, using kind followup, the original contract
revision, expectedLastCommandId and turn:<work>:fix:<digest>. A lost reply
is reconciled via operation.get. Only confirmed admission charges the budget.
The same findings on one head cannot trigger another turn. Two consecutive
corrections of a recurring failure class or three corrections per PR stop
further corrections with repeated_failure or correction_limit. A correction
without a new nonempty commit reports no_progress. A changed command,
queued input or a foreign head stops automation. The correction follows the
same publication checks and exact fast-forward lease on the existing PR.
