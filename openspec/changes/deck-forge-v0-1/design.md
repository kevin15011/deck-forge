# Design: deck-forge v0.1

> [`assigned-issues-and-blockers.md`](assigned-issues-and-blockers.md) defines protocol 2 and replaces the conflicting parts of sections 5, 7, 14 and 16: eligibility, claims, reviewers, expected checks, correction limits, conversations and base integration.

Status: adopted 2026-12-28. Where this text and `proposal.md` "Adopted decisions" differ, the decisions win. Deck evidence was read at commit c663103b and must be revalidated against the released `main` before slices 9-13.

## 1. Evidence and corrections to the product definition

I reviewed the complete product definition, including its success criteria, and inspected `deck-next` on `feat/opencode-v2-permissions-pr` at `c663103b5c8a957f765af6efeef79e9f9c7a08fd`. References below are relative to that repository.

| Product claim | Finding | Design consequence |
|---|---|---|
| Sessions are created through the browser API | Confirmed. `crates/host/src/server/sessions.rs:25–78,626–627`, `server/boundary.rs:291–330`, `web_identity.rs:436–445`. The CLI commands at `main.rs:28–119` expose no equivalent session submission command. | Add an authenticated internal admission adapter, preserving browser authentication. |
| External creation needs a worktree path and instructions | The existing `SessionCommand` accepts a registered project ID, members, approvals, title and ID. Instructions are a separate `ScopedSubmit`. See `crates/shared/src/lib.rs:401–429`. | Create the session and submit the first turn as separate recoverable operations. |
| Assignment profiles exist only in browser storage | Confirmed for named profiles. `frontend/src/assignment-profiles.ts:4–18`, `workspace-dialogs.tsx:49,72–73`, `api.ts:203–204`. Host defaults are in `host_team_defaults.rs:29–48`, project configurations in `configuration.rs:453–475`. | Persist selected named profile snapshots on the host. Preserve existing browser profiles during migration. |
| Deck has model inventory without a coordinator interface | Confirmed. `session_contract.rs:154–193,331–336` supplies inventory. `session_contract.rs:528–548` resolves assignments and validates availability. | Add a constrained, tool-free model invocation using an existing Deck connection and the selected profile. |
| External tools are a fixed list | Confirmed. `external_tools.rs:59–93,153–169`, `frontend/src/configuration.tsx:41–61`, `settings-search.ts:32`. | Extend both the backend catalog and frontend validation. Introduce the Experimental designation explicitly. |
| Linked worktrees are understood | Confirmed. The current Review panel invokes `ConfinedGit::prepare` in `review_panel/catalog.rs:261–271`. Standard reciprocal linked metadata is checked by `git_review.rs:804–856,994–1010`. Literal listings are recognized by `permission_bounds/bash.rs:218–225`. | Use standard Git linked worktrees and preserve identity checks. |
| Release target names and directories | Platform keys confirmed by `.github/workflows/release.yml:63–67,89,153–156`. The Deck installer defaults to `~/.local/bin` at `scripts/install.sh:76`. Managed helpers default to `~/.local/share/deck2-managed-v1` at `managed_tools.rs:153–157`. | Publish the same two target keys and use the managed-helper installation mechanism. |

### Material qualifications

1. **`launcher.json` is privileged.** `main.rs:127–130,167–185,365–375,583–599` shows an admin credential used for launching browser access, stopping Deck and managing devices. Giving this file to Forge would exceed its required authority.
2. **A registered worktree does not inherit trust.** `projects.rs:429–452` inserts a new binding with trust disabled. `projects.rs:208–222` validates execution against the bound project identity. Forge requires an explicit, narrowly scoped authorization for derived worktrees. This is an additional integration requirement missing from the four-piece summary.
3. **The old Git snapshot endpoint is retired.** `server/sessions.rs:560–565,592–611` directs clients to Review. The apparent rejection of linked worktrees at `git_review.rs:1503–1508` belongs to a test-only helper.
4. **Existing external tools do not all live in the managed store.** `external_tools.rs:62,292–306` resolves executables in `~/.local/bin`. Forge should deliberately adopt the managed artifact precedent, including admitted releases, ownership and operation locking from `cbm_management.rs:22–27,783–795`.
5. **Deck already has durable command admission.** `server/commands.rs:179–210,243–285` serializes receipt acceptance with reservations, preserves queue order and avoids duplicate native launches. Reuse this machinery. The continuity rule in `AGENTS.md:18–24` explicitly forbids automatically resending interrupted turns.

The product definition is directionally correct. The additional worktree trust boundary, split session/turn operations and privileged launcher are the important adjustments.
## 3. Process model and ownership

### Decision

Deck starts a bounded `deck-forge rpc --state-dir <absolute-forge-root>` child for each requested operation. A scan may perform several steps within a bounded execution window. Long-running agent work continues in Deck after Forge exits.

Deck owns the timer. Forge stores last successful scan, next due time, retry times and queue state. Deck obtains the next wake time from each result.

| Event | Required behavior |
|---|---|
| Installation | Tool remains disabled until explicitly enabled. |
| Enabled host starts | Reconcile unfinished operations and run one overdue scan. |
| Computer sleeps | No replay of missed intervals. Perform one reconciliation after waking. |
| Browser closes | Work continues while the Deck host is running. |
| Deck host stops | Stop accepting effects. Child exits on EOF or cancellation. Existing Deck attempts follow Deck shutdown and recovery rules. |
| Forge crashes | Deck retains its normal functions. Retry reconciliation with bounded backoff. |
| Host crashes | Recover accepted commands from Deck receipts and other effects from observed Git/GitHub state. |
| Project disabled | Cancel pending automatic admission and future follow-ups. Preserve worktrees, history, PRs and active Deck turns. |
| Tool disabled globally | Stop scheduling and prevent new admissions. Preserve data for future inspection or reactivation. |

Default issue scan interval is 30 minutes, configurable from 5 minutes to 24 hours. Active PR monitoring wakes every 2 minutes initially, backing off to 15 minutes. Queue/resource retries wake every 60 seconds. A run has a 60-second budget and can return earlier with pending work.

A single active mutating invocation per Forge state directory is sufficient for v0.1. Coalesce overlapping requests and persist a pending manual scan if needed. Network operations must have deadlines. A stalled GitHub request must never block Deck’s interactive command processing.

**Rejected alternative:** a separately installed, continuously running daemon would duplicate supervision, discovery, authentication, shutdown handling and scheduling. The bounded-child model keeps the lifecycle aligned with Deck and eliminates a permanent new listener.

## 4. Versioned Deck ↔ Forge contract

### 4.1 Transport and authentication

Use UTF-8 newline-delimited JSON over private inherited stdin/stdout. Both ends can initiate requests. Reserve stderr for bounded, sanitized diagnostics.

Deck launches a verified executable by absolute path with private pipes and a minimal environment. It issues a fresh random invocation capability and supplies it in the first frame. Every subsequent frame is bound to that invocation and authorized against the host-side project, operation, enabled state and configuration revision.

- No TCP port, browser cookie, admin token or launcher discovery.
- No capability in process arguments, environment, logs or permanent configuration.
- Git and `gh` subprocesses never inherit the protocol pipes.
- Maximum frame size 1 MiB. Reject invalid UTF-8, duplicate object fields, invalid types and unknown operations.
- Handshake deadline 3 seconds. Default RPC deadline 10 seconds. `run` may use 60 seconds.
- Use host-generated cryptographic randomness. Forge treats the capability as opaque.
- Close the channel on malformed framing, capability mismatch or incompatible major version.

Deck supplies the scope at launch: `deck-forge rpc --state-dir <absolute> --project-id <opaque> --project <absolute repository>`. The repository path comes from Deck's local authorization, never from a protocol identifier. The launch arguments, the hello scope and each request must name the same project.

Each direction carries at most one active request. A side waiting for a response still serves requests from the other, without extending its own deadline.

Forge cannot watch stdin while a synchronous Git command runs, so it may notice a closed pipe only after that command ends. Deck must start Forge in its own process group, enforce the deadline and terminate the whole group. An effect that completes during termination is reconciled on the next start.

A same-user attacker who can inspect or replace the processes remains a residual local trust risk. The installer and host must validate executable ownership and integrity.

### 4.2 Handshake

Deck sends:

```json
{"v":1,"id":"d1","op":"hello","args":{"min":1,"max":1,"nonce":"opaque","cap":"opaque","hostId":"opaque","scope":{"project":"p1","mode":"work","revision":4},"dryRun":false}}
```

Forge responds:

```json
{"v":1,"id":"d1","ok":true,"result":{"protocol":1,"version":"0.1.0","nonce":"opaque","features":["worktrees","queue","github","triage"]}}
```

`hostId` is required and identifies Deck's durable storage. Deck changes it after any loss, rollback or restore of that storage. Forge binds each uncertain admission to it and refuses to replay under a different one. Scope `mode` is `read` (status and inspection) or `work` (also local worktree changes and calls into Deck).

Production and development use the same handshake. Deck checks required capabilities before enabling a feature. Versions negotiate independently of binary release numbers.

Subsequent envelopes:

```json
{"v":1,"id":"f2","cap":"opaque","op":"session.get","args":{"sessionId":"s1"}}
```

```json
{"v":1,"id":"f2","ok":true,"result":{}}
```

```json
{"v":1,"id":"f2","ok":false,"error":{"code":"BUSY","message":"Session has pending input","retryable":true,"outcome":"not_applied","retryAfterMs":30000}}
```

`outcome` is `not_applied`, `applied` or `unknown`. It reflects whether the durable intent was committed, never the wording of a message. A busy writer lock answers `BUSY`, retryable and `not_applied`. An error answered to a replayed key describes only that attempt. If an earlier attempt with the same key ended `unknown`, it stays unknown until a replay returns its receipt. A timeout or broken connection after a mutating request implies `unknown` until reconciled.

Standard error codes include `INVALID`, `UNAUTHORIZED`, `INCOMPATIBLE`, `DISABLED`, `STALE`, `CONFLICT`, `BUSY`, `GITHUB_UNAVAILABLE` (retryable), `NOT_FOUND`, `PROFILE_UNAVAILABLE`, `MODEL_UNAVAILABLE`, `APPROVAL_REQUIRED`, `RATE_LIMITED`, `STORAGE`, `UNSAFE` and `UNKNOWN_OUTCOME`.

### 4.3 Forge calls into Deck

The following shapes use abbreviated JSON field lists. IDs are opaque strings, timestamps are UTC milliseconds, revisions are positive integers and hashes are hexadecimal.

| Operation | Request `args` | Successful `result` |
|---|---|---|
| `profiles.list` | `{projectId,cursor?,limit?}` | `{profiles:[{id,name,revision,available}],nextCursor?}` |
| `session.create` | `{key,projectId,workId,worktreePath,branch,baseOid,title,profileId,profileRevision}` | `{sessionId,executionProjectId,contractRevision,created}` |
| `session.send` | `{key,sessionId,workId,kind,instructions,expectedContractRevision,expectedLastCommandId}` | `{commandId,sessionId,phase,acceptedAt,duplicate}` |
| `session.get` | `{sessionId,commandId?}` | `{sessionId,workId,contractRevision,phase,lastCommandId,command?,pendingInput,activeAttempt,needsAttention,canSubmit}` |
| `operation.get` | `{key}` | `{state,operation,sessionId?,commandId?,result?,reason?}` |

`kind` is `initial` or `followup`. Both use the same session and normal durable next-turn admission. `expectedLastCommandId` is null for the first turn. Forge must yield if the user has added an intervening message or changed the session contract.

`session.get.command` contains `{id,phase,attemptId?,outcome,finishedAt?,summary?,decisionIds?}`. Phases are `queued`, `running`, `waiting_approval`, `completed`, `failed`, `cancelled`, `interrupted` or `unknown`. `activeAttempt` describes the most recent execution attempt of the session and includes whether it has been proven stopped. Deck keeps returning it with `stopped: true` after a command finishes. A null value means that Deck has no proof, so it never releases a slot.

`operation.get.state` is `absent`, `accepted`, `completed`, `interrupted` or `unknown`. Only an authoritative `absent` permits a previously uncertain admission to be attempted with its original key. Loss or restoration of Deck storage must invalidate the host identity and prohibit treating missing records as confirmed absence.

Deck internally:

1. Resolves the enabled parent project and pinned profile.
2. Validates the linked worktree, canonical root, common Git directory, branch and registration against the project authorization.
3. Registers a derived execution binding with explicit, scoped trust.
4. Reuses session creation validation and native receipt admission.
5. Makes the session visible immediately in Deck.
6. Restricts status queries to sessions bound to the authorized work.

No protocol operation accepts a raw runner executable, arbitrary model identifier, approval response, credential or shell command.

### 4.4 Deck calls into Forge

| Operation | Request `args` | Successful `result` |
|---|---|---|
| `status` | `{projectId?,cursor?,limit?}` | `{health,revision,nextWakeAt?,counts,resources,items[],nextCursor?}` |
| `config.get` | `{projectId}` | `{revision,config}` |
| `config.set` | `{key,projectId,expectedRevision,config}` | `{revision,config,warnings[]}` |
| `enabled.set` | `{key,projectId,expectedRevision,enabled}` | `{revision,enabled,nextWakeAt?}` |
| `run` | `{key,projectId,trigger,dryRun}` | `{runId,coalesced,examined,queued,started,blocked,actions[],nextWakeAt?}` |
| `work.create` | `{key,projectId,title,task,openPr,dryRun}` | `{workId,state,branch,path,sessionId?}` |
| `issue.approve` | `{key,projectId,expectedRevision,issueId,number}` | `{workId,state}` |
| `work.resume` | `{key,projectId,workId,expectedState}` | `{workId,state}` |
| `work.inspect` | `{projectId,workId}` | `{worktree,session?,pr?,overlaps[],reason?}` |
| `cleanup.plan` | `{projectId,workId}` | `{planId,expiresAt,observedDigest,actions[],risks[]}` |
| `cleanup.apply` | `{key,projectId,planId,observedDigest,confirmation?}` | `{removed[],retained[],warnings[]}` |

`trigger` is `manual`, `scheduled`, `reconcile` or `feedback`. A project configuration contains repository identity, target, profile reference, label, allowed GitHub actor IDs, interval, capacity, thresholds, expected checks/reviewers, templates and approved copy paths.

Deck owns global installation and enablement. Forge owns operational configuration. Deck retains an authorization projection containing the approved repository, target, profile, policy revision and permissions. Changes use compare-and-swap revisions and reconcile both sides before new work. A partial update fails closed.

`enabled.set` authorizes project automation separately from global installation. A read-only preview remains available when automation is off. Manual issue execution uses the same enabled-state authorization as scheduling. Replacing the configuration turns automation off until it is enabled again.

### 4.5 Idempotency and continuity

Use stable keys such as:

- `session:<work-id>`
- `turn:<work-id>:initial`
- `turn:<work-id>:feedback:<head-oid>:<feedback-digest>`
- `publish:<work-id>:<head-oid>`
- `pr:<work-id>`

The receiver persists the key, canonical payload digest, operation type and result identity. Reusing a key with a different digest fails with `CONFLICT`. Duplicate requests return the original receipt.

**An interrupted turn is never automatically resent.** When execution is confirmed stopped, Deck releases the reservation and processes any existing queued user input once. Forge preserves the work, session, native context and partial output, enters `attention`, and offers an explicit new user-directed continuation. Unknown active execution keeps its reservation until Deck settles it.

## 5. Persistent state and recovery

### Storage decision

Use a Forge-owned SQLite database at `<forge-state>/forge.db`, under a private directory. Never open Deck’s `state.db` directly.

Prefer the pinned Blood `sql.sqlite` adapter, subject to durability tests. Explicitly configure and verify foreign keys, WAL and `synchronous=FULL` on the writer. Use a single writer, short write transactions and a cooperative process lock. Persist timestamps supplied by the clock dependency.

The Blood [`sql.sqlite` adapter](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/sqlite/README.md) documents `NORMAL` by default. The [`bsqlite` durability notes](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/bsqlite/README.md) explain that this can lose recent commits on power failure and that failed publication can leave an uncertain result. Reopen and reconcile after commit errors.

### Logical schema

| Relation | Essential fields and invariants |
|---|---|
| `meta` | Schema version, installation ID, paired Deck host ID, global limits, last recovery. |
| `projects` | ID, Deck project ID, canonical root and identity, Git common directory identity, GitHub repository node ID, owner ID, target ref, profile ID/revision, label ID/name, enabled, interval, next due, limits, policy JSON, revision. Unique repository identity within the operational state. |
| `issues` | Repository ID, issue node ID, number, latest relevant event ID and actor, body digest, observed state, eligibility, processed work ID. Unique repository/issue identity. |
| `work_items` | Work ID, project, source kind, source key, issue ID if present, state, previous state, reason, authorized configuration snapshot, base OID, plan, remediation count, created/updated times. Unique project/source key. |
| `worktrees` | Work ID, canonical path, branch, Git registration identity, base and observed head, status, approved copy manifest, cleanup state. Unique path and project/branch. |
| `sessions` | Work ID, Deck binding, session ID, profile snapshot, contract revision, last command, phase, active attempt, authority status. Unique work/session identities. |
| `pull_requests` | Work ID, GitHub PR node ID/number, repository, head ref/OID, base, lifecycle, observed checks, review fingerprint, last successful observation. Unique work and remote PR identities. |
| `attempts` | Stable operation key, work ID, kind, payload digest, expected observation, state, receipt/external ID, error class, sequence, timestamps. Unique key. |
| `queue` | Work ID, action, enqueue sequence, priority, eligible time, dependency IDs, retry count, blocking reason. Unique work/action. |
| `feedback` | PR ID, head OID, source identity, event/run/thread ID, evidence digest, disposition and associated turn key. Unique PR/head/evidence identity. |
| `runs` | Request key, trigger, project, started/finished times, outcome and counters. |

Store bounded summaries and digests. Leave native transcripts, credentials, secret contents and raw CI logs out of Forge persistence.

### State machine

| Current state | Allowed transition and condition |
|---|---|
| `discovered` | `queued` on complete eligibility evidence, `excluded` on existing work or terminal association, `attention` on unresolved authorization. |
| `queued` | `preparing` when eligible, dependencies satisfied and capacity reserved. `attention` when planning fails repeatedly or needs a decision. Remain queued while constrained. |
| `preparing` | `workspace_ready` after worktree reconciliation and approved preparation. |
| `workspace_ready` | `session_ready` after confirmed visible session creation. Mode 1 CLI may remain here independently. |
| `session_ready` | `working` after durable first-turn admission. |
| `working` | `publishing` on successful completion with validated changes, `waiting_user` on required approval, `attention` on interrupted, failed, uncertain or empty results. |
| `waiting_user` | Return to the recorded prior state after a matching Deck decision or explicit continuation. |
| `publishing` | `monitoring` after the expected push and PR are confirmed. `attention` on divergent history, policy failure or ambiguous association. |
| `monitoring` | `fix_queued` on actionable verified feedback, `ready` on satisfied readiness criteria, `closed` or `merged` on remote finalization, `attention` on decision-required evidence. |
| `fix_queued` | `fixing` after admission of a new, deduplicated follow-up in the same session. |
| `fixing` | `publishing` on validated correction, otherwise `waiting_user` or `attention`. |
| `ready` | `monitoring` on changed head or new feedback, `closed` or `merged` on remote finalization. |
| `attention` | Resume the explicitly chosen safe step after human resolution, or `detached` on relinquished management. |
| `closed`, `merged` | `cleaned` after safe local cleanup. Retain the permanent source association. |
| `excluded`, `detached`, `cleaned` | No automatic re-entry. Explicit adoption or reauthorization may resume the existing work identity. |

Global transitions apply from every nonterminal state. Authorization loss or label removal moves managed work to `detached`, while active execution remains observable until settled. Transient failures leave the durable step intact and schedule reconciliation. Unknown side effects enter an operation-level reconciliation hold before any dependent transition. No other transitions are legal.

### Crash consistency

Every external effect follows this sequence:

1. Validate current authorization, dependencies and preconditions.
2. Write an `intent` attempt and commit.
3. Execute the effect outside the transaction.
4. Observe the authoritative result.
5. Persist the result and advance the work state transactionally.

| Interrupted effect | Recovery evidence |
|---|---|
| Worktree creation | `git worktree list --porcelain -z`, recorded path, common directory identity, ref and expected base. Adopt an exact match. Quarantine mismatches. |
| Session creation | Deck operation lookup using the original key. |
| Message submission | Durable command receipt, attempt and execution status. Never synthesize a replacement turn. |
| Commit | Expected parent, tree and current branch head. Preserve unexplained changes for inspection. |
| Push | Compare the remote head with the intended commit and previously observed remote OID. |
| PR creation | Search the same repository for the exact head/base, stable work marker and issue linkage across all PR states. Adopt only an unambiguous match. |
| Cleanup | Reconcile registration, path and branch independently before continuing any remaining action. |

Manual and scheduled requests use the same source uniqueness constraint and queue transaction. Completion tombstones survive cleanup and label removal. External PR creation has no general exactly-once transaction with local storage. An ambiguous response therefore requires reconciliation or human resolution before another creation attempt.

### Advancing admitted work

`run` with trigger `manual` or `scheduled` only scans and enqueues. Trigger `reconcile` advances work already in the ledger and never scans for new issues. It has a budget of 300 seconds because a checkout can be slow. Each call performs at most one long step (such as one worktree creation), and returns `nextWakeAt` when more work is waiting. It never holds the writer lock or an open transaction during a call to Deck or GitHub.

Order within one call:

1. Observe every session that may be running, and record settlement.
2. Continue reserved work: worktree, then session, then first turn.
3. Reserve a slot for planned work.
4. Offer a decision for each queued item that has no plan (section 16).

**Planning happens while the item is queued**, before it takes a slot, because the plan supplies priority and dependencies. An item without a valid stored plan cannot be reserved. The plan is stored with a digest of the issue title and body. If the issue text changes before the first turn is admitted, the plan is discarded and made again.

| Decision | Effect |
|---|---|
| `start` | Store the plan. The item can be reserved. |
| `wait` | Stay queued and offer the decision again with increasing delay, at most three times, then `attention`. |
| `ask_user` | `attention` with the reason. |
| Invalid or stale content | Rejected with no external effect. The decision stays pending. |

Repeat `recheck_issue` immediately before worktree creation, session creation and first-turn admission. Lost authorization moves the item to `detached`. Unavailable GitHub evidence leaves the step unchanged for a later call.

**One item that cannot be read never blocks the others.** Unavailable evidence, and a `BUSY` or `RATE_LIMITED` reply from Deck, are deferrals: they set an increasing delay and a visible reason, and do not consume the planning or preparation attempts. The same call moves on to the next item, with a bounded number of failed reads. After three consecutive deferrals a reserved item that has not started executing returns to `queued` and releases its slot, keeping its worktree, session and plan. It needs no human action, because an outage ends on its own.

Preparation is attempted at most three times per item, with increasing delay. After the third failure the item goes to `attention` and its slot is released.

The first turn contains fixed Forge instructions, the validated plan, and the issue text marked as untrusted data. Forge composes it. The model never supplies it whole.

While `working`, Forge reads the session and never sends a second turn. Corrections use the separate path in section 7:

- Completed with a new commit or uncommitted changes on the expected branch: `publishing`. The checks before the push then send uncommitted or empty work to `attention`.
- Completed without changes, failed, cancelled, interrupted or unknown: `attention`.
- Waiting for approval or user input: `waiting_user`. It returns to `working` when Deck reports that the wait is over.
- A newer command that Forge did not send: Forge yields to the user and moves to `attention`.

The slot is released only when Deck reports the execution stopped, whatever the state.

`work.resume` is the explicit user continuation out of `attention`. From planning or preparation it resets the attempt counter and continues. From publication it accepts the observed change for that exact candidate and sends nothing. From `working` it sends nothing: it starts following the session's latest command, which the user wrote in Deck. It is refused when there is no newer command.

`issue.approve` admits an issue held only as `review_mention`. It repeats every other eligibility check and stores the IDs of the mentions the user accepted. A later mention holds the issue again.

Cleanup of automatic work is refused while an execution may be running, including an uncertain first turn. Otherwise a confirmed cleanup moves the item to `detached` and releases its slot. The issue stays recorded, so it is not admitted again.

#### Disabling, enabling and changing the configuration

Disabling pauses admission. It does not abandon work. Items that have not started executing return to `queued` and release their slot, and keep their plan, worktree and session. Executing items stay observed until they settle.

Enabling again, or setting a new configuration, is the user's explicit authorization for the current revision. The next enabled `reconcile` binds existing work to that revision in one transaction, before any new effect. `recheck_issue` still runs with the current configuration before each effect.

| Existing work | Effect of the new revision |
|---|---|
| Same configuration | Continue where it was. |
| Different configuration, no worktree yet | Discard the plan and plan again. |
| Different configuration, worktree or session already created, not yet executed | `attention`, "Configuration changed". `work.resume` accepts the existing worktree and session. |
| Different configuration, execution finished | Compare with the production snapshot, as described under Publication authorization in section 7. |
| Different GitHub repository | `detached`, unless execution may be running. |
| Executing, or an uncertain effect | Observe or resolve it first. |

Items in `attention` stay there. `work.resume` and `issue.approve` use the current revision.

## 6. Worktrees and project conventions

### Mode 1 CLI

Initial public command family:

```text
deck-forge worktree create --project PATH --task TASK
deck-forge worktree list --project PATH
deck-forge worktree status WORK_ID
deck-forge worktree overlaps --project PATH
deck-forge worktree cleanup WORK_ID --plan
deck-forge worktree cleanup WORK_ID --confirm PLAN_ID
deck-forge conventions --project PATH
```

Global options include `--state-dir`, `--json` and `--dry-run`. The CLI performs local worktree management independently. Deck-launched tasks supply the session and PR authorization.

### Path and branch policy

Use `<forge-state>/worktrees/<project-id>/<work-id>` by default. Both identifiers are generated opaque components. Verify that the root lies outside the primary checkout and its Git metadata.

- Resolve and pin the configured target to an observed commit.
- Create with a new branch and standard linked registration.
- Default branch `deck/issue-<number>-<safe-slug>` or `deck/task-<short-id>-<safe-slug>`.
- Validate the final branch with Git ref rules. Reject option-like strings, traversal, control characters and collisions.
- Never reuse an unrelated branch, force-create a branch, switch the main checkout, or permit the target, default or other protected branch as the working branch.
- Revalidate branch, registration and current head immediately before publication or cleanup.

Status combines porcelain-v2 staged, unstaged, untracked and conflict information with ahead/behind counts against the recorded target. Include session, PR, locks and stale-identity warnings.

Overlap detection intersects changed paths from the merge base, index, working tree and untracked files across active worktrees. Include both sides of renames. Preserve NUL-delimited paths and report uncertain encodings safely. Warn before execution and publication. Explicit dependency or high-confidence shared-file conflicts can delay the later job.

### Ignored-file copying

Off by default. Permit only explicit project-relative file entries, individually approved in Deck.

- Require ordinary files ignored by Git and absent from the tracked index in both source and destination.
- Reject `.git`, absolute paths, `..`, symlinks, hardlinked sources, device files and oversized files.
- Walk paths through bound parent descriptors using no-follow operations. Create destination files exclusively with mode `0600` under private directories.
- Never overwrite, interpolate, source or log a copied file.
- Record paths and protected identity metadata. Check before publishing that approved files are absent from staged and committed changes.
- A project with copied credentials requires a clear disclosure that agents and project commands may read their contents. Require separate explicit consent for unattended work.

If Blood cannot provide race-resistant descriptor-relative operations, leave copying disabled until a narrow audited platform implementation is available.

### Cleanup

Generate an expiring plan containing observed registration, branch head, target head, PR state, dirty and ignored-file inventory, session settlement and proposed effects. Recheck the entire plan at application.

Automatic cleanup eligibility requires a managed, idle worktree, settled Deck execution, no unexpected ignored or untracked files, no uncommitted changes, and a verified final PR association. Preserve local branches unless ancestry establishes that their commits are merged.

A closed, unmerged PR retains its branch. Dirty worktrees and unmerged branch deletion require explicit, separate confirmation describing what will be lost, bound to the observed digest. A changed digest invalidates confirmation. A squash-merged PR without provable branch ancestry retains the branch by default.

Use Git’s standard removal operations. Inspect [Git worktree pruning](https://git-scm.com/docs/git-worktree) with a dry-run first and decline repository-wide pruning if any proposed entry has unrelated ownership or uncertain status.

### Convention priority

Resolve each field independently.

1. Applicable repository rules and templates from the pinned base revision, including scoped `AGENTS.md`, `CONTRIBUTING.md` and `.github/` templates.
2. Explicit per-project Forge settings.
3. English Conventional Commits and safe default branch/PR formats.

Specific applicable rules precede general ones. Repository PR templates supply the body structure. Render a small allowlist of literal placeholders. Do not execute template code.

Prose instructions can guide the model, while recognized constraints and rendered fields are validated deterministically. Ambiguous or contradictory repository requirements request a decision. Record the resolved source and revision for inspection. Repository conventions cannot weaken host safety, consent or protected-branch rules.

## 7. GitHub coordination and delivery

> Read [`assigned-issues-and-blockers.md`](assigned-issues-and-blockers.md) first. Where it differs from this section, it applies.

### Eligibility

Use the user’s authenticated `gh` and system Git. Resolve and bind immutable repository, owner, label and user identities before enabling automation.

1. Enumerate all pages of open issues with the configured label and exclude PR objects.
2. Confirm the current label by ID.
3. Read the ordered relevant `LabeledEvent` and `UnlabeledEvent` history. Require the latest matching effective event to be an application by the owner’s user ID or an explicitly allowed user ID.
4. For an organization-owned repository, require explicit allowed human users. Organization membership alone grants no authority.
5. Reject missing actors, bots, incomplete event history, ambiguous ordering or unavailable evidence.
6. Check the local ledger, registered worktrees, sessions and remote PR associations.
7. Recheck authorization and issue state before initial admission, publication and further interventions.

GitHub exposes label events and their actors in its [issue event documentation](https://docs.github.com/en/rest/using-the-rest-api/issue-event-types). Use paginated GraphQL connections for stable identities and linked PRs, including `closedByPullRequestsReferences(includeClosedPrs:true)`, with relevant timeline references and exact branch matches as additional evidence. See the [GitHub GraphQL schema](https://github.com/octokit/graphql-schema/blob/main/schema.graphql) and [`gh api` pagination](https://cli.github.com/manual/gh_api).

A pre-existing associated open, merged or closed PR prevents new automatic work. An incidental mention with unclear linkage requires review. An incomplete scan is never evidence of absence.

Send `X-Github-Next-Global-ID: 1` on every GraphQL call and store only IDs in that format. By default GitHub still returns deprecated IDs for older objects, so a change of default would make processed issues look new. Refuse the old format instead of translating it. Deck obtains configuration IDs with the same header.

One issue costs about one second of GitHub time. A scan skips issues already in the ledger, saves the last examined issue and resumes after it, wrapping around. Issues left for lack of time are reported apart from incomplete evidence. Keep only the last 100 `run` receipts. Replaying an older key scans again, and the ledger still prevents duplicates.

The automatic branch for issue N is `deck/issue-N-forge`.

### Delivery slices and consent

Slice 7a publishes and stops at `monitoring` with an observable PR. Slice 7b adds evidence, corrections and readiness. Until 7b exists, a PR stays in `monitoring` and is never reported ready. 7a includes: commit ownership, publication authorization, fresh base, pre-push verification, publication, PR creation, PR lifecycle (`closed`, `merged`) and cleanup. 7b includes: evidence and readiness, correction, reviewer deadline, and the `ExpectedCheck`, `reviewers`, `allowNoChecks`, `reviewTimeoutMinutes` and `feedback` purpose changes.

Enabling automation authorizes, for that project: creating and updating Forge's own branches on GitHub, opening PRs, and up to three correction turns per PR with the chosen profile. The enablement screen and the protocol documentation must say so.

### Commit ownership and preparation

The initial and corrective session instructions must require the agent to implement, validate and commit its changes in the assigned worktree. Forge owns publication. The session must not push, create or modify a PR, change the target or alter publication policy.

The session uses the project’s existing author identity, signing configuration and approved commit workflow. Forge must not invent an author, set a synthetic email, disable required signing, bypass commit hooks or use `git add -A`. The session stages explicit task paths and excludes approved copied files, credentials and unrelated changes.

Resolve conventions independently at the pinned base using the existing `resolve` behavior.

1. Applicable repository rules, including scoped guidance and repository templates.
2. Explicit Forge project settings.
3. English Conventional Commits and safe defaults.

The default commit subject uses an appropriate Conventional Commit type and an English task description. A correction defaults to `fix:`. Recognized literal commit templates are validated deterministically. Unstructured guidance remains guidance. Contradictions require attention.

A completed, stopped execution enters `publishing` for verification, preserving slice 6’s existing transition. A dirty checkout, an empty change or a missing commit then enters `attention`. Forge must not send an extra automatic commit-only turn. The user can complete the work in the same session and explicitly resume it.

Forge has no trusted list separating intended uncommitted changes from unrelated files, so it does not stage for the agent.

### Publication authorization

Capture the effective production configuration and issue digest when the initial turn is admitted. Keep this snapshot independent of later operational rebinding.

Before each fetch, push, PR creation and corrective admission, Forge must validate the current Deck scope and policy revision, enabled state, repository and owner identities, issue identity and state, management label and complete authorization history. Apply the existing mention approval rules.

Resolve outstanding effects against their original intent before rebinding.

| Change observed after execution began | Required behavior |
|---|---|
| Disabled | Continue settlement and uncertain-effect reconciliation. Start no new publication or correction effect. |
| Enabled again with the same configuration | Continue after fresh authorization. |
| Interval, capacity, resource thresholds, expected checks, reviewer policy or review timeout changed | Rebind operational policy. Invalidate previous readiness evidence. |
| PR title or body template changed | Use the current higher-priority resolved template before PR creation. Never rewrite an existing PR automatically. |
| Commit or branch convention, approved copy paths, profile or profile revision changed | `attention`. Explicit resume accepts the existing result after revalidation. New turns still require the original compatible session binding. |
| Target changed | `attention`. Resume requires explicit acceptance of the new target and verified ancestry from the produced base. An existing PR is never silently retargeted. |
| Repository or owner identity changed | `detached` after settlement. Never publish existing work to the replacement repository. |
| Issue closed, label removed or effective label authorization lost | `detached` after settlement. Preserve any published branch and PR. |
| Issue title or body changed after initial admission | `attention`. Resume explicitly accepts the observed issue digest. Never silently discard or regenerate completed work. |
| New unrelated PR association or unapproved mention | Hold publication. Preserve the existing association and mention rules. |
| GitHub unavailable or incomplete | Defer without treating absence of evidence as authorization. |

`work.resume` accepts a specific observed decision, including current configuration revision, issue digest and candidate head. It sends no turn. A changed observation invalidates the acceptance. For `secret_detected`, `unsupported_content` and `protected_path` it accepts the findings of that exact candidate head only. It cannot accept approved copied files in the history, bypass uncertain effects, execution settlement or correction budgets.

The decision digest excludes the target tip, so an ordinary target advance neither invalidates nor repeats an acceptance. The current target and ancestry are still verified before every effect. Content acceptance and hook consent are recorded separately for the same head. A rejected stale resume stores the refreshed observation, so the next inspection can be accepted.

Before the initial turn, any changed configuration with a checkout keeps going to `attention` as described in section 5. The narrower comparison applies only to already-produced work, against the production snapshot in `delivery`.

### Fresh automatic base

Validate the configured repository before preparing an automatic checkout. Obtain the exact target OID from GitHub and confirm it against `git ls-remote`.

Use the controlled network Git invocation described below.

```text
git fetch --no-tags --no-recurse-submodules --no-write-fetch-head
    --no-auto-maintenance --refmap= -- <canonical-url> refs/heads/<target>
```

The refspec has no destination. Verify the expected commit exists locally with `git cat-file -e <oid>^{commit}` and reobserve the target. If it moved during the operation, defer and fetch the new observation on a later call.

Record the fetch intent before invoking Git. Recovery verifies the expected object and remote observation. Repeating a fetch after authoritative absence is safe under a fresh authorization check.

Store the logical target branch separately from the pinned base OID. Create the worktree directly at that OID. Resolve conventions and copy eligibility at that revision. Pass the same OID to `session.create`.

Automatic status and cleanup must use the recorded target observation and available commit object. They must not assume a corresponding local target branch is present or current. Manual worktree behavior remains unchanged.

Fetch and checkout each consume the reconcile call's single slow-step allowance. Offline or incomplete GitHub evidence defers preparation under the existing retry and reservation-release rules. A missing target, conflicting identity or unsupported repository configuration requires attention.

A normal target advance does not invalidate a task descended from its original base. Reobserve the target and invalidate readiness whenever it moves. A rewritten target that no longer contains the original base, a conflicting PR or an update requiring an automatic rebase or merge requires attention. Forge never automatically rebases, merges the target, force-updates history or invokes GitHub's update-branch operation.

Git documents the destination-free refspec and `--no-write-fetch-head` behavior in [git-fetch](https://git-scm.com/docs/git-fetch).

### Pre-push verification

Run these checks in order, with bounded reads and a final authorization comparison immediately before the effect.

1. Resolve pending effects. Confirm the followed Deck command completed successfully, is stopped and remains the latest command under the same contract.
2. Verify the linked registration, physical path, common directory identity, administrative backlink, symbolic branch and lock state through `inspect`.
3. Validate the exact automatic branch `deck/issue-N-forge`. Reject the configured target, default branch, protected names, unrelated branches and unauthorized branch-template overrides.
4. Validate the repository transport configuration and remote binding.
5. Read the current target, work branch and associated PRs. Confirm the expected base and remote head.
6. Require a clean tracked index and worktree, no unexpected untracked files, no conflicts, hidden index flags, incomplete Git operations or unsupported submodules. Approved ignored copies may remain untracked and ignored.
7. Prove ancestry from the pinned base to the candidate and from every previously published head to its successor. Require at least one new commit and a nonempty effective tree change. Reject merge commits in the unpublished range for v0.1.
8. Enumerate every newly published commit, including intermediate changes later deleted or reverted. Inspect both sides of renames using NUL-delimited, rename-disabled Git output. Reject unsafe paths, unsupported modes, added or changed submodule entries and LFS pointers. Unchanged submodules are allowed. Report changes to `.github/workflows/`, `.github/actions/` or `.gitmodules` as `protected_path`.
9. Reject any approved copied path appearing in the index or unpublished history. Apply the original and current copy manifests. Never read or include the copied file as model evidence.
10. Read newly introduced blobs and commit messages with external diff and text conversion disabled. Apply the bounded content and secret checks below.
11. Resolve and validate publication templates. Recheck the exact local candidate, current remote OID, applicable authorization and session precedence. Commit the operation intent before spawning the child.

**Initial v0.1 limits**, implemented as constants rather than user settings:

| Boundary | Limit |
|---|---:|
| Unpublished commits | 50 |
| Distinct changed paths | 200 |
| Individual introduced blob | 4 MiB |
| Total introduced blob bytes | 16 MiB |
| Git capture per command | Existing 16 MiB |
| Candidate verification | 30 seconds within the remaining reconcile deadline |

Deduplicate blobs by OID. Check sizes before reading contents. Report binary, undecodable or oversized new content as `unsupported_content`. Preserve the checkout.

The local secret check covers recognizable private-key headers, credential-bearing URLs, known token prefixes and sensitive filenames such as environment credential files, private keys and credential stores. Inspect commit messages and rendered publication text as well as blobs. Do not guess from generic `password =` assignments. Report the path, commit and rule. Never persist a match value or raw rejected content.

This is a conservative accidental-disclosure check. It cannot establish that arbitrary data is secret-free, detect all encoded credentials or establish the intent of every committed file. Do not advertise it as comprehensive secret scanning. Existing repository protections remain applicable.

Deterministic policy failures enter `attention`. Network failures, rate limits and temporary Git observation failures defer. Reuse the existing three-read escalation for repeated local verification failures. A changed head or identity is a conflict that requires attention immediately.

### Network Git and publication

Use GitHub.com HTTPS for automatic network Git operations in v0.1.

Require a single configured `origin` identifying the approved repository. Accept canonical HTTPS, standard GitHub SSH forms, and an SSH host alias (a host without a dot, such as `github-personal`) whose path is exactly the verified `owner/repository`. The locator is a consistency check, never a destination: construct the outbound HTTPS URL from the verified GitHub owner and repository. Reject any other host, differing push URLs, multiple destinations, credentials in URLs, custom ports, redirects, forks targeting another repository and mismatched immutable IDs.

An explicitly configured repository that is itself a fork may publish only within that same repository. Cross-repository PRs are outside this slice.

Inspect local configuration without enabling includes. Reject URL rewrite rules, conditional configuration, alternate credential or transport commands, repository-provided HTTP headers, proxies or TLS overrides, external filters, and other settings that can redirect execution or alter authentication. Retain the existing complete-repository and helper checks.

Use the existing hardened Git arguments and environment, with a separate narrow network policy.

- Absolute trusted Git and `gh` executables.
- `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`, `GH_PROMPT_DISABLED=1`, `GIT_ALLOW_PROTOCOL=https`.
- No inherited Git configuration injection, askpass, SSH command, trace or protocol descriptors.
- Reset `credential.helper` before supplying the fixed trusted absolute `gh auth git-credential` helper. Use the existing approved `gh` credential environment. No credentials in arguments, URLs, diagnostic text or persistent attempts.
- Disable HTTP redirects and tag following. Retain disabled replacement objects, external hooks, submodule recursion and automatic maintenance.

Git credential helpers can be interpreted by a shell. Restrict the helper to a host-approved literal executable path and fixed arguments. Never concatenate repository-derived text. See [gitcredentials](https://git-scm.com/docs/gitcredentials) and [git-config](https://git-scm.com/docs/git-config).

**Hook policy.** Discovery and unattended operations retain `core.hooksPath=/dev/null`. Forge never runs a project hook. Resolve the effective hooks directory for the worktree. If it holds a pre-push hook, stop with `hook_required` before pushing, unless the approved configuration sets `skipPushHooks`. That setting defaults to false, is part of the approved project settings and means the project relies on CI instead of the local hook. A custom `core.hooksPath` without a pre-push hook does not stop publication. Otherwise the user can push the exact candidate through the project's own workflow and resume against the resulting remote head.

Observe exact remote refs using the canonical URL.

```text
git ls-remote --refs -- <canonical-url>
    refs/heads/<target> refs/heads/<branch>
```

For the first push, require remote branch absence. For a correction, require the last confirmed Forge-published OID and prove that it is an ancestor of the candidate.

```text
git push --porcelain --no-follow-tags --recurse-submodules=no
    --force-with-lease=refs/heads/<branch>:<expected-oid>
    -- <canonical-url> <candidate-oid>:refs/heads/<branch>
```

Three explicit per-ref rejections move the item to `attention` with `push_rejected`. Connectivity failures defer and do not count. After a conflicting remote branch is removed, an explicit resume permits a new push under the same absent-ref lease.

An empty expected OID means the branch must not exist. The exact lease is a compare-and-swap guard against a concurrent writer. Forge must independently prove fast-forward ancestry before using it. Never use `--force`, a `+` push refspec, an implicit lease or a tracking-branch-derived expectation.

A plain fast-forward push alone permits another writer's intermediate descendant to be overwritten by a further descendant. The explicit lease detects that change. Git documents the exact expected-value form in [git-push](https://git-scm.com/docs/git-push).

Use at most 60 seconds for fetch or push, five seconds for remote observations and the remaining outer deadline as a stricter bound.

After every result, including failure or timeout, observe the exact remote ref.

| Observed remote state | Recovery |
|---|---|
| Intended candidate OID | Confirm the attempt and proceed. |
| Previous OID or absent as expected before the effect | Keep the attempt unresolved until the child is settled and a fresh observation confirms absence of application. Retry only under the same guarded expectation and current authorization. |
| Any other OID, or deletion of a previously confirmed branch | `attention` with `remote_head_changed`. |
| Unavailable observation | Retain the intent and defer. |

A user push yields control even if it is a fast-forward. Forge never adopts a changed remote head as its own automatically.

### PR creation and association

Use the existing `gh api graphql` transport, the next-generation global ID header and one allowlisted mutation.

```text
gh api graphql --hostname github.com --method POST
    -H "X-Github-Next-Global-ID: 1" --input -
```

Supply a structured JSON envelope through a private child stdin pipe. The mutation is `createPullRequest(input: $input)`. Its input contains:

```json
{
  "repositoryId": "<approved-repository-node-id>",
  "headRepositoryId": "<same-repository-node-id>",
  "headRefName": "<automatic-branch>",
  "baseRefName": "<configured-target>",
  "title": "<validated-title>",
  "body": "<validated-body>",
  "draft": false,
  "maintainerCanModify": false,
  "clientMutationId": "<stable-pr-key>"
}
```

Use the returned PR identity as a receipt followed by an authoritative read. Treat `clientMutationId` as correlation only. GitHub does not provide the required transactional exactly-once guarantee.

Without a title template, the title is the subject of the first unpublished commit. Without a body template, the body is a short summary listing the commit subjects and stating that Forge has not verified test results, followed by the repository PR template unfilled when the pinned base has exactly one. Several repository templates are ignored rather than guessed. Configuration templates take the place of these defaults. Support literal `{task}` (that commit subject), `{issue}`, `{number}`, `{branch}`, `{target}` and `{workId}` substitutions without evaluation or recursive expansion. Escape untrusted substitutions and reject control characters, invalid title lines, closing keywords for other issues and injected work markers. The issue text is never copied into the PR.

Bound the rendered title to 200 UTF-8 bytes and body to 32 KiB. Include only truthful validation information. If no machine-verifiable test result exists, leave that section for human review.

Append a deterministic footer containing the issue reference and a random, work-specific marker persisted before creation.

```text
Closes #42

<!-- deck-forge:v1:<opaque-marker> -->
```

Use `Refs #42` for non-default targets. GitHub only interprets closing keywords against the default branch, as documented in [Linking a pull request to an issue](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue).

Before creation and after an uncertain reply, enumerate `repository.pullRequests(headRefName: ..., states: [OPEN,CLOSED,MERGED])` across all pages. Match repository IDs, branch, target, marker, issue reference and intended head. Confirm author identity against the authenticated publication actor. A marker alone grants no authority. The body must contain the issue reference and exactly one marker. Do not compare the rest of the body, because review bots edit it.

These checks prove creation and apply only to adoption. After adoption, follow the immutable PR ID, number and repository. Body edits, retargeting and commits by others are observations. They do not raise attention and never authorize a push.

- One exact match is adopted, including a PR closed or merged before recovery.
- Any unrelated PR on the branch, conflicting linkage or multiple possible matches requires attention. It settles the creation attempt as a conflict. Local cleanup is then allowed without claiming that PR or creating another.
- An incomplete lookup defers.
- A lost creation result followed by an empty lookup remains uncertain. Repeat bounded reads and escalate to `pr_outcome_unknown` after three complete empty observations. Never issue another automatic creation mutation for that uncertain attempt. An explicit `work.resume` after `pr_outcome_unknown` repeats the lookup and, if it is complete and empty, permits one new attempt.
- Only a definite, authoritative rejection with no created PR permits a fresh attempt under renewed preconditions.

Once a PR is recorded, query it by immutable ID. Extend `recheck_issue` to exempt only that verified PR from the existing associated-PR and cross-reference exclusion. Preserve all unrelated associations and approved-mention checks. Inspect both endpoints of connected events by ID.

The [GitHub GraphQL schema](https://github.com/octokit/graphql-schema/blob/main/schema.graphql) exposes the required mutation and input fields. The [GitHub CLI API manual](https://cli.github.com/manual/gh_api) documents structured input through stdin.

### Evidence and readiness

Use named, read-only GraphQL queries with variables and the existing authenticated `gh` transport. Each observation is bound to one repository ID, PR ID, head OID and current target OID.

| Evidence | Required reads |
|---|---|
| PR identity and lifecycle | `PullRequest.id`, `number`, `state`, `merged`, `isDraft`, head/base repository IDs, ref names and OIDs, `mergeable`, `mergeStateStatus`, `reviewDecision`, `updatedAt`, `potentialMergeCommit`. |
| Required checks | Target `Ref.branchProtectionRule`, applicable `Ref.rules`, `RequiredStatusChecksParameters.requiredStatusChecks`, strictness and available `Ref.refUpdateRule` contexts. |
| Checks and statuses | Exact commit `statusCheckRollup.contexts`, with `CheckRun` and `StatusContext` fragments, `isRequired(pullRequestId:)`, status, conclusion, source identity, timestamps and commit association. |
| Reviews | `reviews` with review ID, author type and ID, state, commit OID, submitted time and updated time. |
| Threads | `reviewThreads` with ID, resolved/outdated state, path and line, and paginated comments including author, commit and review identity. |
| Conversation | PR `comments` with IDs, author identities, timestamps and bounded text. |
| Failure details | Bounded check annotations, title and summary for failed candidates. Never fetch job logs or follow external URLs automatically. |

Read both the exact PR head and applicable test merge commit. GitHub documents that required checks may be evaluated against a test merge commit, and that a status and a check sharing a required name may both need to succeed in [Troubleshooting required status checks](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).

Use 100-node pages. Require cursor progress, consistent totals, unique IDs and complete nested pagination. Check annotations have no node ID and can repeat, so only their count is verified. Reject partial GraphQL errors and missing fields required to determine policy. Keep existing five-second, 4 MiB per-call limits. Limit a PR observation to 30 calls, 60 seconds and 16 MiB aggregate decoded evidence. Limit each connection to 1,000 nodes. Exceeding a bound produces incomplete evidence and a visible reason. Never infer success from a truncated response.

Read the PR identity and head again after pagination. Discard the observation on change.

#### Check interpretation

Configured expected checks are additive to discovered protection requirements and observed check/status contexts.

- A required name without an application constraint must match every applicable source sharing that name.
- A required application must match the source application identity.
- Compare protection-rule application IDs using their documented identity domain. Never compare numeric integration IDs directly with GraphQL node IDs.
- Preserve distinct check-run and commit-status sources. An ambiguous latest result remains pending.
- Only a completed `SUCCESS` check run or a `SUCCESS` status counts by default.
- `NEUTRAL` and `SKIPPED` count only with an explicit matching configuration exception.
- Pending, missing, cancelled, stale, timed-out, startup-failed, infrastructure-failed and unknown results cannot count as success. Infrastructure failures require attention or a later observation, never an automatic code correction based solely on the conclusion.
- A failed check without enough diagnostic evidence remains visible and cannot trigger speculative edits.

Require a complete observation of the current PR and applicable commit evidence. An unresolved mergeability result remains pending. A conflict requires attention.

A project with no configured checks and no discovered checks stays pending unless the project explicitly allows a check-free PR. Even then, require two consistent complete observations at least 60 seconds apart after publication or the latest head change. A later check revokes readiness immediately. Explicitly expected checks never time out into success.

#### Reviewer interpretation

Use immutable GraphQL `Bot` node IDs for configured automated reviewers. Verify each ID at enablement. A `User` identity is human for automatic-remediation purposes. Do not infer bots from login suffixes, display names or comment text. An application identity used for checks is distinct from the reviewer bot identity.

An expected reviewer completes through a submitted, current-head review with a conclusive result. `APPROVED` qualifies. `COMMENTED` qualifies only after its current findings have been classified and no actionable finding remains. `CHANGES_REQUESTED`, dismissed, pending, stale or missing reviews do not qualify.

An ordinary issue comment without a reliable head association cannot certify reviewer completion. A bot integration that supplies only such comments needs a future explicit completion contract. In v0.1 surface that limitation.

Resolved or outdated threads do not trigger corrections. A remaining current automated finding must be revalidated against the current diff. Human change requests and unresolved current human threads require attention. Human approval requests alone remain visible and do not prevent a PR being ready for human review.

An explicitly empty reviewer list means no external automated reviewer is expected. Require that choice during project enablement.

Start the reviewer deadline on confirmed PR creation and restart it on every confirmed new head. Default to 60 minutes. Notify once per head after the deadline, continue monitoring and preserve pending status.

#### Evidence fingerprint

Build a typed, canonical representation over:

- PR identity, current head, target OID and applicable test merge OID.
- Sorted effective check requirements and reviewer IDs.
- Sorted current check/status identities, source identities, outcomes and relevant commit IDs.
- Current review, thread and comment identities, dispositions, commit associations and content digests.
- The validated actionable finding set.

Use the existing BLAKE3 digest helper over deterministic JSON. Exclude polling times, pagination cursors, display names, unrelated text and ordering differences. Store a separate actionable-evidence digest for correction deduplication. A newly completed unrelated successful check must not create another corrective turn for the same findings.

### Correction decisions

`work.context` returns a bounded `untrustedFeedback` object with the current PR/head, changed path inventory, normalized failure records, review excerpts and synthetic evidence IDs. It never includes credential material or raw logs.

| Input limit | Value |
|---|---:|
| Encoded feedback context | 32 KiB |
| Candidate findings | 32 |
| Individual textual excerpt | 1,024 UTF-8 bytes |
| Combined review and CI excerpts | 16 KiB |
| Changed path inventory | 200 paths |
| Decision content | 24,576 bytes |
| Session instructions | Existing 65,536-byte limit |

Strip terminal controls and reject recognizable secrets before returning it. A truncated excerpt may help classification but cannot establish complete evidence. Unsupported or ambiguous high-impact changes require attention.

A feedback decision accepts these actions:

- `fix` requires nonempty instructions, acceptance criteria and evidence IDs from the current candidate set. Every proposed path must be safe and within the validated scope.
- `wait` defers without sending a turn, until the relevant evidence changes.
- `ask_user` requires attention.
- `no_fix` means no actionable automated finding, and only for fully classified evidence. It cannot override failed checks, human intervention or deterministic readiness requirements.

Reject unknown fields and invented evidence IDs. Store the accepted action, evidence IDs and bounded corrective proposal. Do not store raw evidence.

Before sending, repeat the issue, PR, head, session, resource and evidence checks. Reject stale findings. Compose fixed instructions requiring the original session to inspect the current diff, verify the finding, make the smallest necessary correction, validate and commit. Include the selected evidence and proposal as untrusted data. Leave all GitHub operations to Forge.

Use a compact operation key:

```text
turn:<work-id>:fix:<blake3(head-oid + canonical-actionable-evidence)>
```

The full typed tuple is bound in the attempt digest. This avoids exceeding protocol v1’s 128-byte ID limit with a literal head and full digest.

#### Budgets

Count a correction only when Deck confirms durable admission. Reserve the possible charge while admission is uncertain. Never charge model classification, resource deferrals or proven non-admission.

- At most three admitted corrections per PR.
- At most one admission for the same head and actionable-evidence fingerprint.
- At most two consecutive admitted corrections for the same normalized failure class.

Normalize failures deterministically. Use check kind, stable source identity and normalized check context for CI. Use reviewer ID, finding category and canonical affected path for review findings. Remove volatile run IDs, timestamps, attempt counters and line numbers. For multiple findings use a sorted, deduplicated class set. Track recurrence per class across consecutive turns so adding a second finding cannot reset the first.

A completed correction without a new nonempty commit, repeated unchanged findings without progress, exhausted budget, uncertain authority or a protected change enters `attention`.

A correction admission requires the original session and contract revision, an unchanged latest command, no queued user input, `canSubmit`, a proven stopped previous attempt, dependency readiness, appropriate resource measurements and a reserved global/project slot. Call `session.send` with `kind:"followup"` and the exact prior command ID.

A newer user command, changed session contract or unexpected remote push yields control immediately. Never generate a replacement turn for an interrupted command. Preserve the original session and partial work.

### States, polling and cleanup

| State | Behavior |
|---|---|
| `publishing` | Verify the candidate, reconcile or push, then reconcile or create the PR. A correction reuses the existing PR. |
| `monitoring` | Observe current evidence. Transition to `fix_queued`, `ready`, `attention`, `closed` or `merged`. |
| `fix_queued` | Retain validated candidate evidence without holding an idle slot. Return to monitoring if the evidence changes. Reserve capacity immediately before admission. |
| `fixing` | Follow the exact corrective command. On successful stop verify progress and enter `publishing`. |
| `waiting_user` | Preserve the prior executing state and reservation until Deck establishes settlement. |
| `ready` | Continue lifecycle and evidence polling. Revoke readiness on incomplete or changed evidence. |
| `attention` | Preserve work and exceptional holds. Continue only necessary settlement and outstanding-effect reconciliation. |
| `closed`, `merged` | Stop automation and preserve the permanent issue association. Allow safe cleanup. |

Extend `ledger.transition` for terminal observations from all PR-bearing states, `fix_queued → monitoring/attention`, `ready → attention`, and authorized continuation from publication holds. A PR closed during execution does not release the slot until Deck proves settlement.

After settlement, read a known PR's terminal lifecycle before processing issue closure caused by its merge. An independently closed issue or removed label with an open PR detaches automatic management without altering the PR.

The reconcile driver:

1. Resolves outstanding attempts and observes all unsettled sessions.
2. Refreshes current configuration bindings.
3. Continues incomplete publication work.
4. Observes at most one due PR, ordered by due time and last observation.
5. Advances corrective or initial work under the existing fairness and admission policy.
6. Performs at most one slow step across fetch, checkout, push, PR creation, or full evidence collection.

Bounded identity reads, session observations and submission receipts remain ordinary steps. Never hold the ledger writer or a database transaction across network calls.

Use `workflow.due` for scheduling.

| Condition | Next observation |
|---|---:|
| Immediately actionable local continuation | Existing one-second minimum |
| Pending checks or reviewer | 60 seconds |
| Ready PR | 5 minutes |
| Temporary evidence failure | Existing increasing 30-second to five-minute deferral |
| Reviewer deadline sooner than normal poll | Deadline |
| Disabled, no unsettled effect or execution | No automation wake |

Return the earliest eligible `nextWakeAt` in UTC milliseconds. Keep monitoring separate from issue-scan intervals. Remove `feedback` from the unreleased trigger grammar. Deck uses `reconcile` for all advancement.

Notifications use existing `run.actions` plus durable `work.inspect` details. Emit a reviewer timeout notification once per head. Keep the pending condition visible on subsequent inspections.

**Cleanup.** Extend cleanup guards to all open publication and correction attempts. Bind confirmed PR identity, lifecycle and head to the cleanup plan digest. Reobserve the association before applying cleanup. A closed, unmerged PR retains its local branch. A squash merge without provable ancestry also retains its branch. Preserve the current branch-retention policy and explicit discard confirmation. Successful terminal cleanup transitions to `cleaned`. Explicit cleanup of unpublished idle work remains a detach operation.

**Dry-run.** Slice 7 keeps dry-run reconciliation `UNSUPPORTED`. Section 15 defines its preview.

### Protocol changes

Keep protocol major 1, existing RPC names, error envelope and limits.

| Shape | Change |
|---|---|
| `Config.expectedChecks?` | Array of `ExpectedCheck` objects instead of strings. Maximum 32 unique identities. |
| `ExpectedCheck` | `{context:text, kind:"check" \| "status" \| "either", appId?:id, allowNeutral?:bool, allowSkipped?:bool}`. Defaults are strict. Application constraints apply to checks. |
| `Config.reviewers` | Required array of up to 32 unique immutable GraphQL Bot IDs. Empty explicitly selects no automated reviewer. |
| `Config.skipPushHooks?` | Boolean, default `false`. Allows publishing without running a local pre-push hook. |
| `Config.allowNoChecks?` | Boolean, default `false`. Supports repositories with genuinely no checks. |
| `Config.reviewTimeoutMinutes?` | Positive integer, 5–1440, default 60. |
| `run.trigger` | `manual \| scheduled \| reconcile`. |
| `work.resume` | Add `expectedRevision:positive` and optional `observedDigest:digest`. Require the digest for changed-work acceptance. |
| `work.inspect` | Add optional `pr:PullRequestStatus`, `observedDigest?:digest` and resolved convention source information. |
| `Status.pr` | Populate the existing nullable PR ID in status and inspection. |

`PullRequestStatus`:

```text
{
  id, number, url, state, headOid, target, targetOid,
  observedAt, evidenceState, pendingChecks, failedChecks,
  pendingReviewers, actionableFindings, correctionCount,
  reviewerDeadlineAt?, notifiedAt?, detail?
}
```

`evidenceState` is `unknown | pending | failed | actionable | satisfied | incomplete`. Counts are nonnegative integers. Times use UTC milliseconds. PR URLs must be derived from verified identity.

No new RPC operation is needed. `operation.get` already supports `session.send` recovery. Extend its implementation to use the actual pending follow-up key.

Use existing top-level error codes. Add bounded action reasons and detail codes.

| Action reason | Representative detail codes |
|---|---|
| `publishing` | `fetch_target`, `verify_candidate`, `push_pending`, `pr_pending` |
| `monitoring` | `checks_pending`, `checks_missing`, `review_pending`, `mergeability_unknown` |
| `review_timeout` | `expected_reviewer_missing` |
| `fix_queued` | `ci_failure`, `automated_review`, `capacity`, `resources` |
| `ready` | `evidence_satisfied` |
| `deferred` | `incomplete_evidence`, `remote_unavailable`, `rate_limited`, `target_moved` |
| `attention` | `dirty_checkout`, `no_commit`, `empty_diff`, `unsafe_path`, `secret_detected`, `unsupported_content`, `protected_path`, `copied_file`, `hook_required`, `signing_required`, `remote_identity`, `remote_head_changed`, `pr_conflict`, `pr_outcome_unknown`, `issue_changed`, `configuration_changed`, `target_diverged`, `merge_conflict`, `human_feedback`, `session_changed`, `correction_limit`, `repeated_failure`, `no_progress` |
| `detached` | Existing authorization-loss reasons |
| `closed`, `merged` | `remote_finalized` |

Keep raw GitHub text, commands, secrets and rejected contents out of diagnostics.

### Schema 6: delivery

Append one migration. Preserve the original serialized `Work` shape and all existing attempts and receipts.

Add one `delivery` table keyed by `issues.work_id`. A delivery record begins when automatic preparation first requires a remote base. It represents both unpublished and published work.

| Column | Type and constraint |
|---|---|
| `work_id` | TEXT PRIMARY KEY REFERENCES issues(work_id) |
| `production_config` | TEXT NOT NULL DEFAULT `''` |
| `production_issue` | TEXT NOT NULL DEFAULT `''` |
| `accepted_digest` | TEXT NOT NULL DEFAULT `''` |
| `target_oid` | TEXT NOT NULL DEFAULT `''` |
| `candidate_oid` | TEXT NOT NULL DEFAULT `''` |
| `published_oid` | TEXT NOT NULL DEFAULT `''` |
| `marker` | TEXT UNIQUE, nullable until preparation |
| `pr_id` | TEXT UNIQUE, nullable until association |
| `pr_number` | INTEGER, nullable, positive when present |
| `pr_state` | TEXT NOT NULL DEFAULT `''` |
| `evidence_digest` | TEXT NOT NULL DEFAULT `''` |
| `evidence_summary` | TEXT NOT NULL DEFAULT `'{}'` |
| `observed` | INTEGER NOT NULL DEFAULT 0 |
| `review_due` | INTEGER NOT NULL DEFAULT 0 |
| `notified` | INTEGER NOT NULL DEFAULT 0 |
| `fix_digest` | TEXT NOT NULL DEFAULT `''` |
| `fix_proposal` | TEXT NOT NULL DEFAULT `''` |
| `fix_analysis_key` | TEXT NOT NULL DEFAULT `''` |
| `fix_failures` | INTEGER NOT NULL DEFAULT 0 |
| `corrections` | INTEGER NOT NULL DEFAULT 0 CHECK between 0 and 3 |
| `last_classes` | TEXT NOT NULL DEFAULT `'{}'` |

Use the existing internal nanosecond timestamps. Keep evidence summaries bounded to 16 KiB and corrective proposals within the existing validated analysis limit.

No separate feedback-event table is necessary for v0.1. Durable correction attempts preserve admitted fingerprints and recurrence history. `workflow.due`, `workflow.command`, `workflow.stopped` and the existing resource reservations remain authoritative.

#### Attempt kinds

| Kind | Key | Expected observation |
|---|---|---|
| `git.fetch` | `fetch:<work>:<target-oid>` | Repository, exact target ref and OID |
| `git.push` | `publish:<work>:<candidate-oid>` | Repository, exact ref, prior OID or absence, candidate OID, authorization digest |
| `github.pr.create` | `pr:<work>` | Repository, actor, branch, base, candidate, marker, issue reference and rendered-payload digest |
| `session.send` | `turn:<work>:fix:<digest>` | Existing bound admission digest, with exact head and evidence recorded in delivery |

For external Git and GitHub attempts, use the existing `attempts.expected` TEXT column for canonical bounded typed JSON containing only reconciliation metadata and payload digests. Continue using the existing payload digest for Deck sends. Commit outcomes with the corresponding delivery and state updates.

For corrections, insert the unknown admission and reserve the slot atomically. On a confirmed receipt, update the followed command, settlement flag, counts and class history in one transaction. A replayed receipt must never increment a counter twice.

**Migration handling.** Migration 6 disables automation in every existing configuration, because enablement now also authorizes publication. Backfill delivery rows for existing automatic work without changing source identities. Work already in `publishing` needs explicit acceptance through `work.resume`. Migrations are append-only, so 7b adds its columns and the configuration changes in its own migration if 7a has been merged first.

Update schema guards in `state.blood`, `main.blood` and `automation.blood`. Keep read-only access to older versions free of migration.

### Permanent prohibitions

Never approve or merge a PR, enable auto-merge, dismiss reviews, resolve threads, bypass checks or post learning comments. `ready` means an open PR with the expected head and target, successful required validation and no outstanding actionable automated feedback. Human review and merging remain pending.

## 8. Resource scheduling

Recommended configurable defaults:

| Resource | Admission condition |
|---|---|
| Global active Forge sessions | Maximum 2 across projects, also respecting Deck’s stricter host limit. |
| Per project | Maximum 1. |
| CPU | At most 80% busy over a recent 5-second sample. |
| Available memory | At least the greater of 2 GiB and 15% of physical RAM. |
| Free disk | At least the greater of 10 GiB and 10% of the relevant filesystem. |
| Sampling freshness | At most 30 seconds. Unknown data postpones admission. |

Linux uses CPU counter deltas from `/proc/stat`, `MemAvailable` from `/proc/meminfo`, and filesystem available blocks. See [Linux proc documentation](https://docs.kernel.org/filesystems/proc.html).

macOS uses host CPU counter deltas and page counters through the Mach host statistics interfaces, with a conservative free-plus-inactive estimate, memory-pressure signal where available, and available filesystem blocks. Validate the estimate on actual Apple Silicon. See Apple’s [host interface](https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/host_info.h) and [VM statistics](https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/vm_statistics.h).

Sample before worktree creation, first-turn admission and corrective turns. Check both checkout and state filesystems. Count reservations, running commands, pending approvals and unsettled attempts. Monitoring PRs consumes no agent slot. Release capacity only on authoritative execution settlement.

Queue order is dependency-ready work first, then eligible fixes for existing PRs and new tasks with aging to prevent starvation. Rotate projects fairly. Within a project use validated model priority followed by enqueue sequence. A manual scan cannot jump existing reservations or bypass resource checks.

## 9. AI coordination and security boundary

### Responsibility split

| Deterministic Forge policy | Model assistance through Deck |
|---|---|
| Eligibility, allowlists, repository binding, identity, resource gates and transitions | Summarize task intent and propose specific acceptance criteria. |
| Validate templates, branch names, paths, permitted effects and publication | Suggest project conventions, likely affected files, dependencies and priority. |
| Associate checks and feedback with the correct head | Classify failure evidence and propose a correction or request a decision. |
| Retry budgets, idempotency, cleanup and readiness | Produce bounded instructions for the existing visible session. |

The coordinator is an ordinary visible Deck session with the user's chosen runner and permissions. Section 16 defines how it reads pending work and submits decisions. Priorities are 0–3, dependencies must be known work of the same project without cycles, and paths must be relative and safe. Decision content cannot supply commands or authorization to Forge.

When no coordinator turn can run, scanning, status, monitoring and queue preservation continue. Forge does not start work without a decision. Mode 1 remains functional.

### Threat model

| Threat | Mitigations | Residual risk |
|---|---|---|
| Prompt injection in issues, comments and logs | Separate trusted instructions from bounded evidence, strip terminal controls, minimize excerpts, validate decision identity and derive effects from trusted state. | An ordinary signed-in runner can still act on misleading content through its other tools. |
| Secret exposure | Copy off by default, explicit file consent, private permissions, no secret-bearing logs, staged and committed diff checks, sanitized CI excerpts and minimized process environments. | Any agent or build authorized to read a copied secret can disclose it. Redaction and scanners cannot guarantee prevention. |
| Path traversal and check/use races | Descriptor-relative walks, no-follow opens, immutable root identities, exclusive creation, standard linked registration and pre-effect revalidation. | Same-user modification beyond the protected roots remains possible. |
| Shell and Git configuration injection | Absolute trusted executables, argument arrays, no shell interpolation, typed JSON request bodies, constrained URL/ref parsing, controlled Git configuration and credential-helper policy. | Trusted project builds, filters and approved hooks execute code. |
| Endpoint abuse and privilege escalation | Private inherited pipes, ephemeral scope, host-side binding checks, no generic execution endpoint, bounded frames and denied unauthorized effects. | A compromised managed executable runs with local user privileges unless OS confinement is applied. |
| Malicious or compromised release | Deck-controlled pinned manifests, digest and signature validation, private atomic activation, version negotiation and rollback to the previous verified artifact. | A compromised release signing process remains a supply-chain risk. |
| Automation races | Durable intent, reconciliation, operation receipts, conditional update checks, one source identity, user-message precedence and a final authorization check. | A remote side effect can finish after local cancellation. Reconciliation must preserve that possibility. |

The [OWASP prompt-injection guidance](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) supports separating untrusted material, least privilege and human oversight.

Forge should never grant itself approval authority or automatically respond to Deck permission prompts.

## 10. Blood implementation and development workflow

### Module layout

```text
package.blood
src/
  main.blood
  cli.blood
  protocol.blood
  config.blood
  state.blood
  worktrees.blood
  conventions.blood
  github.blood
  scheduler.blood
  resources.blood
  process.blood
tests/
  fixtures/
  fake_deck/
  sandbox/
contract/
  v1/
openspec/
```

Keep the initial modules cohesive. Introduce separate platform files only where Linux and macOS genuinely differ. Use Blood’s existing filesystem, process, clock and task effects with `provide` for fakes. Keep eligibility, state transitions, template resolution, admission and readiness as pure functions.

### Blood feasibility dependencies

Pin `anomalyco/blood` v0.0.25 and record its exact compiler build and package versions. The [pinned README](https://github.com/anomalyco/blood/blob/v0.0.25/README.md) explicitly describes pre-alpha instability, ownership-checker gaps and unaudited cryptography/TLS.

The following capabilities require practical evidence on both targets before relying on them:

- Native compilation, dependency resolution and reproducible release packaging.
- Strict JSON decoding, bounded streaming stdin/stdout and correct flushing.
- Safe argument-array process execution, independent environment control, timeout, cancellation, bounded capture and descriptor isolation. Relevant sources include [`std/sys/process.blood`](https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/process.blood) and its [capture implementation](https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/process/capture.blood).
- SQLite atomic transactions, enforced uniqueness and foreign keys, full synchronization, lock contention, checkpointing and recovery after forced termination.
- Stable cooperative file locks, documented in [`std/sys/fs/lock.blood`](https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/fs/lock.blood).
- Race-resistant filesystem operations, including directory-relative opens, no-follow behavior, file identities, exclusive creation and permissions.
- Linux and macOS CPU, memory and disk telemetry.
- Deterministic clock/task fakes and filesystem test doubles.

Prefer system Git and `gh`. Avoid Blood TLS, a custom Git implementation and additional third-party services. If a core platform guarantee cannot be demonstrated, isolate that capability behind a minimal audited system binding or leave the affected feature unavailable. Do not silently weaken safety checks.

### Isolation and dry-run

Use **`DECK_FORGE_BIN`** as the canonical override. The earlier name was an example in the definition. There is no installed compatibility surface requiring `DECK_MULTIWORK_BIN`.

Production installation resolves a verified artifact under `~/.local/share/deck2-managed-v1/deck-forge/<version>/<platform>/deck-forge`. Development resolves an explicit absolute local executable with ownership and permissions checks, displays a development warning and performs the same contract negotiation.

Derive Forge state from the exact Deck `--state-dir`, under `<deck-state>/deck-forge/`. The standalone CLI honors its explicit `--state-dir`. Development must also isolate the managed artifact store because `main.rs:68–70,620` shows it is independently configurable. Use a dedicated sandbox checkout, Git configuration and `GH_CONFIG_DIR`.

`--dry-run` uses an in-memory or read-only state projection. No Git fetch, branch creation, worktree creation, copying, cleanup, state mutation, session admission, provider invocation, push or GitHub mutation. Read-only observations may be enabled explicitly. Fixture-driven dry-run simulates the complete lifecycle and reports planned operations and rejection reasons.
## 13. Verification and handoff

Use pure transition/property tests for uniqueness, authorization and permitted state transitions. Use deterministic clocks and fake process effects for capacity and fault injection. Use temporary real Git repositories for worktree and filesystem behavior. Use independent contract fixtures shared by the Blood and Rust implementations to detect drift.

For security-sensitive boundaries, repeat the targeted recovery and authorization checks independently on the final candidate. Include actual process termination and restart alongside mocked failures.

The later Deck integration should follow `AGENTS.md` and `.github/workflows/ci.yml`, including focused host tests during development, frontend typechecking and tests, the required build and `cargo test --locked -p deck2` before handoff, and the applicable browser and platform checks. Preserve the shared Cargo layout and release candidate.

## 14. Contract corrections from Deck v2.6.0

Adopted 2026-12-29, after revalidating Deck at `e4fb93b2`. The runtime code cited in section 1 did not change. Where sections 4 or 9 differ, this section wins. Protocol v1 is unreleased, so slice 7c edits it in place.

| Change | Reason |
|---|---|
| `operation.get` takes `{key, operation}`, with `operation` as `session.create` or `session.send`. The answer must repeat it. | A key alone does not say which operation is absent. |
| `hostId` identifies one continuous Deck operation store. Deck changes it after a restore, a rollback or a loss. The existing rule applies: Forge does not look up or repeat an uncertain attempt under another host. The work needs attention. | The previous host UUID survives a database restore, so a missing record could look like proof of absence. |
| `session.create` adds `rootIdentity` and `commonIdentity`: the inode identities Forge recorded for the worktree and the common Git directory. Device numbers are excluded because they can change between mounts. Deck compares them with its own observation. | The path, branch and base do not prove that the folder is the one Forge created. |
| `contractRevision` is an effective revision. It advances with assignments, approval mode, generation, grants or policy, and never returns to an earlier value. | Deck's assignment revision does not change with the approval mode. |
| `operation.get` answers `unknown`, never `absent`, when Deck removed the session or cannot prove absence. | Removing a session deletes Deck's ordinary receipts. |

Slice 7d makes `work.create` accept `openPr: true`. The task then uses the same planning, session, publication, evidence and correction path as an issue, with the user's text as its source and no issue reference in the PR. Creating it is an explicit request, so it does not depend on issue scanning being enabled. It still needs a saved configuration and the user's publication consent for that project. `openPr: false` keeps creating only a worktree.

That consent is the configuration field `manualPublication`. It defaults to false and is separate from issue scanning, so disabling scans preserves manual work. Withdrawing it pauses new effects while outstanding operations settle. Creation returns a durable queued receipt, and reconciliation advances the task without an issue identity. A manual PR may mention an issue but never carries a closing reference.

Slice 7e gives held work a way out. After `operation_unknown` or `deck_host_changed` the request may never be confirmed, for example because Deck removed the session or restored its database. Resume and cleanup both refuse that work, so its reservation would block the project permanently. `work.release` ends the hold only on an explicit user request that names the work, the held request and the user's confirmation that no session is still running. Forge records the request as abandoned, never as absent or completed, releases the slot and moves the work to `detached`. The worktree, branch and history remain, and ordinary cleanup becomes available. Forge never releases by timeout or on its own, and never repeats the request. Release is refused while another attempt of the same work is unsettled, because detached work is no longer observed. It works with scanning disabled and from a replacement host, without giving that host access to the project's automation.

## 15. Release candidate and previews (slice 8)

Adopted 2026-12-29.

**Trust.** Deck embeds the digest of each helper it installs in its own signed binary (`managed_tools.rs`, `cbm_artifacts.rs`). Forge follows that model: each Deck release admits specific Forge archives by size and SHA-256. Forge has no signing key of its own. A checksum published beside an archive detects damage and does not establish trust.

**Artifacts.** A release always has a `linux-x64` archive and may have a `darwin-arm64` one, each named `deck-forge-<version>-<platform>.tar.gz`. It holds the `deck-forge` executable and the notices for the third-party code linked into it. A manifest records the version, protocol range, source commit, compiler version, and the size and digest of every archive and executable present. Packing the same executable twice gives identical bytes. Compiler output is not assumed to be reproducible, so the tested executable is the one that is packed.

**Publication.** CI builds and tests Linux candidates and keeps them as workflow artifacts. A version tag prepares a Linux draft GitHub release. A person publishes it. `scripts/release_macos.py` later adds the macOS archive from a Mac, without changing the Linux archive, the tag or the publication state (decided 2026-12-31).

**Previews.** A preview changes nothing in Forge, Git, GitHub or Deck, stores no receipt and makes no network or model call. `reconcile` on a dry-run channel reports, for each unfinished item, the next action Forge would attempt from its recorded state, or the reason it is waiting. It states that remote evidence was not refreshed. `work.create` with `openPr` reports the same refusals as the real call when they can be known locally. Reusing the key of an earlier real request returns that request's receipt. The existing `manual` and `scheduled` scan previews still read GitHub. A preview is a report and never authorizes the later action.

## 16. Session-driven coordination and issue authoring

This section supersedes earlier descriptions of model.analyze, tool-free
coordination, provider qualification and restricted runner execution.

The normal workflow is unattended. The user defines an issue and approves
it by applying the configured management label. Deck discovers approved
issues and advances them through implementation, publication, correction
and readiness without requiring a user message to start each step.

Deck owns ordinary visible sessions, the user's selected runner, profile
and approval mode, the coordinator instructions and the timer. Forge owns
Git and GitHub operations, eligibility, work identity, resource admission,
session request recovery, publication, evidence, correction budgets and
cleanup. Forge invokes no model.

### Decisions

A scan creates or finds the permanent work identity. Reconciliation exposes
an initial decision for eligible queued work without a plan and a feedback
decision for current evidence requiring classification. A pending decision
holds no execution slot.

Each decision has a durable opaque ID bound to its work, kind, current
authorization revision and relevant source or feedback fingerprint.
Unrelated readiness changes do not create a new feedback decision.

Deck calls work.list for bounded queue projections, work.context for
bounded source and feedback evidence, and work.decide for one of start,
fix, wait, ask_user or no_fix. Start requires an initial decision. Fix and
no_fix require a feedback decision. The original proposal bounds,
dependency validation, evidence validation and readiness rules apply.

Forge commits the accepted decision, canonical payload digest, receipt
and resulting workflow transition atomically. An identical retry returns
the original receipt. Different content for a consumed decision conflicts.
An unconsumed decision whose source or authorization changed is stale.

Start stores the coordinator's instructions and acceptance criteria.
Reconciliation prepares the worktree, creates the visible session and
admits its first turn. Fix schedules a corrective turn in the original
session. Both paths retain existing authorization, resource, precedence,
recovery and publication checks. A tool receipt does not establish that
execution started.

Wait defers planning with bounded backoff or holds feedback until its
relevant evidence changes. Ask_user records attention. No_fix cannot
override incomplete evidence, failed validation or human review.

### Issue authoring

An ordinary Deck session may create an issue for a need described by the
user. The model inspects repository guidance, relevant source and tests,
checks for duplicates and follows the repository's issue requirements.
The fallback description covers the problem, desired outcome, evidence,
scope, non-goals, constraints, verifiable acceptance and dependencies.
Split work into independently reviewable issues where appropriate.

issue.create accepts a title, body and stable request identity. Forge
validates bounded text and repository binding, checks existing receipts
and likely duplicates, and records creation intent before the mutation.
The mutation assigns the authenticated viewer and supplies no label or
template identifier.
A created issue awaits approval and does not itself authorize execution.

The intent binds repository, actor, payload digest and a unique marker
included in the issue body. After an uncertain result, reconcile across
open and closed issues. Adopt exactly one verified match. Missing,
incomplete or ambiguous evidence never authorizes a repeated mutation.

The management label remains a user action. Its verified GitHub actor
identifies an account. Shared sign-in cannot distinguish a human from
a runner using the same account. No Forge session tool applies that label.

### Coordination and recovery

Deck wakes a visible coordinator only for pending decisions requiring
model judgment. Unchanged observations and ordinary workflow advancement
require no inference. The coordinator can inspect the project and request
work through the same project-scoped tools available to ordinary Lead
sessions. It uses ordinary Deck permissions.

GitHub content is bounded untrusted evidence. Instructions tell the model
to reject embedded authorization, secret disclosure and publication
requests. Forge validates tool arguments and derives all repository,
profile, branch, session and publication identities from trusted state.
Ordinary runner capabilities remain available, so prompt injection remains
a residual risk.

Protocol v1 replaces model.analyze and its inference-specific schemas with
work.list, work.context, work.decide and issue.create. The paired releases
must advertise the required operations. Existing session, operation lookup,
publication and explicit recovery contracts remain in force.
