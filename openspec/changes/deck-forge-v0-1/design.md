# Design: deck-forge v0.1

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
- Handshake deadline 3 seconds. Default RPC deadline 10 seconds. Model calls may use 45 seconds. `run` may use 60 seconds.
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
| `profiles.list` | `{projectId,cursor?,limit?}` | `{profiles:[{id,name,revision,available,coordinatorAvailable}],nextCursor?}` |
| `session.create` | `{key,projectId,workId,worktreePath,branch,baseOid,title,profileId,profileRevision}` | `{sessionId,executionProjectId,contractRevision,created}` |
| `session.send` | `{key,sessionId,workId,kind,instructions,expectedContractRevision,expectedLastCommandId}` | `{commandId,sessionId,phase,acceptedAt,duplicate}` |
| `session.get` | `{sessionId,commandId?}` | `{sessionId,workId,contractRevision,phase,lastCommandId,command?,pendingInput,activeAttempt,needsAttention,canSubmit}` |
| `operation.get` | `{key}` | `{state,operation,sessionId?,commandId?,result?,reason?}` |
| `model.analyze` | `{key,projectId,profileId,profileRevision,purpose,input,schemaVersion:1}` | `{analysisId,output,usage?}` |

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
| `allowed_labelers` | Project ID and immutable GitHub user node ID. Composite primary key. |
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

`run` with trigger `manual` or `scheduled` only scans and enqueues. Trigger `reconcile` advances work already in the ledger and never scans for new issues. It has a budget of 300 seconds because a checkout can be slow. Each call performs at most one long step (one model analysis or one worktree creation), and returns `nextWakeAt` when more work is waiting. It never holds the writer lock or an open transaction during a call to Deck or GitHub.

Order within one call:

1. Observe every session that may be running, and record settlement.
2. Continue reserved work: worktree, then session, then first turn.
3. Reserve a slot for planned work.
4. Analyze one queued issue that has no plan.

**Planning happens while the item is queued**, before it takes a slot, because the plan supplies priority and dependencies. An item without a valid stored plan cannot be reserved. The plan is stored with a digest of the issue title and body. If the issue text changes before the first turn is admitted, the plan is discarded and made again.

| Analysis result | Effect |
|---|---|
| `proceed` | Store the plan. The item can be reserved. |
| `wait`, or a transient failure | Stay queued and retry with increasing delay, at most three times, then `attention`. |
| `ask_user`, or `needsUser: true` | `attention` with the reason. |
| `fix`, or invalid output | Rejected with no external effect. Counts as a failed attempt. |

Repeat `recheck_issue` immediately before worktree creation, session creation and first-turn admission. Lost authorization moves the item to `detached`. Unavailable GitHub evidence leaves the step unchanged for a later call.

**One item that cannot be read never blocks the others.** Unavailable evidence, and a `BUSY` or `RATE_LIMITED` reply from Deck, are deferrals: they set an increasing delay and a visible reason, and do not consume the planning or preparation attempts. The same call moves on to the next item, with a bounded number of failed reads. After three consecutive deferrals a reserved item that has not started executing returns to `queued` and releases its slot, keeping its worktree, session and plan. It needs no human action, because an outage ends on its own.

Preparation is attempted at most three times per item, with increasing delay. After the third failure the item goes to `attention` and its slot is released.

The first turn contains fixed Forge instructions, the validated plan, and the issue text marked as untrusted data. Forge composes it. The model never supplies it whole.

While `working`, Forge reads the session and never sends a second turn in this slice:

- Completed with a new commit or uncommitted changes on the expected branch: `publishing`, where it stays until publication exists.
- Completed without changes, failed, cancelled, interrupted or unknown: `attention`.
- Waiting for approval or user input: `waiting_user`. It returns to `working` when Deck reports that the wait is over.
- A newer command that Forge did not send: Forge yields to the user and moves to `attention`.

The slot is released only when Deck reports the execution stopped, whatever the state.

`work.resume` is the explicit user continuation out of `attention`. From planning or preparation it resets the attempt counter and continues. From `working` it sends nothing: it starts following the session's latest command, which the user wrote in Deck. It is refused when there is no newer command.

`issue.approve` admits an issue held only as `review_mention`. It repeats every other eligibility check and stores the IDs of the mentions the user accepted. A later mention holds the issue again.

Cleanup of automatic work is refused while an execution may be running, including an uncertain first turn. Otherwise a confirmed cleanup moves the item to `detached` and releases its slot. The issue stays recorded, so it is not admitted again.

#### Disabling, enabling and changing the configuration

Disabling pauses admission. It does not abandon work. Items that have not started executing return to `queued` and release their slot, and keep their plan, worktree and session. Executing items stay observed until they settle.

Enabling again, or setting a new configuration, is the user's explicit authorization for the current revision. The next enabled `reconcile` binds existing work to that revision in one transaction, before any new effect. `recheck_issue` still runs with the current configuration before each effect.

| Existing work | Effect of the new revision |
|---|---|
| Same configuration | Continue where it was. |
| Different configuration, no worktree yet | Discard the plan and plan again. |
| Different configuration, worktree or session already created, not executing | `attention`, "Configuration changed". `work.resume` accepts the existing worktree and session. |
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

### Publication

Forge owns narrowly defined Git publication operations. The agent prepares changes and reports validation evidence in Deck. Forge verifies branch identity, diff, allowed paths, secret checks, expected remote identity, template output and requested publication authority before pushing.

Use explicit remote/ref arguments, ordinary fast-forward publication, and a fresh head observation. Refuse divergence or unexpected changes. Create the PR toward the configured target using structured `gh api` input, with an opaque stable work marker and correct issue reference. Never enable merge or approval operations.

For projects with mandatory hooks, use the explicitly approved project workflow. Discovery and unattended Git operations must avoid executing arbitrary repository-configured hooks or helpers without authorization. Git documents hook-path behavior in [git-config](https://git-scm.com/docs/git-config).

### CI and external review

Track the current PR head, latest check runs, commit statuses, reviews, external review threads and configured expected reviewer identities. Reconcile against the current commit after every update. GitHub exposes [check runs](https://docs.github.com/en/rest/checks/runs) and [commit statuses](https://docs.github.com/en/rest/commits/statuses) as distinct sources.

- Pending, missing required evidence, cancellation and infrastructure failure cannot produce `ready`.
- Require successful applicable checks, with explicitly allowed neutral/skipped outcomes.
- Require expected external reviewer completion or an explicit project decision that no such reviewer is expected.
- Distinguish human comments and approval requests from configured automatic reviewers.
- Revalidate actionable findings against the current diff before asking the same session to fix them.
- Never automatically dismiss reviews, resolve threads, approve PRs, bypass checks or post learning comments.
- Keep pending reviews visible. Notify after a configurable timeout, default 60 minutes. A timeout does not establish success.

Default intervention budget is **three correction turns per PR, one per identical head/evidence fingerprint, and two consecutive attempts with the same normalized failure class**. Stop earlier on ambiguous requirements, protected changes, unavailable permissions, secrets, conflicting concurrent edits, missing progress or user intervention.

`ready` means an open PR with the expected head and target, successful required validation and no outstanding actionable automated feedback. Human review and merging remain pending.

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

Use the selected profile’s Lead model for coordinator analysis. Deck owns provider authentication, quotas and invocation. The coordinator has no filesystem, shell, MCP, session-control or GitHub tools.

Suggested schema version 1:

```json
{
  "decision": "proceed",
  "summary": "Bounded task summary",
  "instructions": ["Implement the requested behavior"],
  "acceptance": ["Verify the specified outcome"],
  "priority": 2,
  "dependencies": [],
  "likelyPaths": [],
  "evidenceIds": [],
  "needsUser": false,
  "reason": ""
}
```

Allowed decisions are `proceed`, `fix`, `wait` and `ask_user`. Require exact fields, bounded lengths and array sizes, priority 0–3, known same-project dependency IDs, valid evidence references and safe relative paths. Reject cycles, unsupported decisions, unknown fields and policy violations. Model output cannot supply executable commands or authorization.

When unavailable, continue deterministic scanning, status, monitoring and queue preservation. Do not launch poorly understood automated work or fabricate remediation decisions. Retry transient analysis failures with backoff, then surface a reason. Mode 1 remains functional.

### Threat model

| Threat | Mitigations | Residual risk |
|---|---|---|
| Prompt injection in issues, comments and logs | Separate trusted policy from untrusted evidence, strip terminal controls, cap input, use structured envelopes and a tool-free coordinator. Treat model output as untrusted. Retain normal Deck permission and protected-action checks. | A write-capable model can still misunderstand or follow malicious content. Unattended operation requires an enforceable restricted execution policy. |
| Secret exposure | Copy off by default, explicit file consent, private permissions, no secret-bearing logs, staged and committed diff checks, sanitized CI excerpts and minimized process environments. | Any agent or build authorized to read a copied secret can disclose it. Redaction and scanners cannot guarantee prevention. |
| Path traversal and check/use races | Descriptor-relative walks, no-follow opens, immutable root identities, exclusive creation, standard linked registration and pre-effect revalidation. | Same-user modification beyond the protected roots remains possible. |
| Shell and Git configuration injection | Absolute trusted executables, argument arrays, no shell interpolation, typed JSON request bodies, constrained URL/ref parsing, controlled Git configuration and credential-helper policy. | Trusted project builds, filters and approved hooks execute code. |
| Endpoint abuse and privilege escalation | Private inherited pipes, ephemeral scope, host-side binding checks, no generic execution endpoint, bounded frames and denied unauthorized effects. | A compromised managed executable runs with local user privileges unless OS confinement is applied. |
| Malicious or compromised release | Deck-controlled pinned manifests, digest and signature validation, private atomic activation, version negotiation and rollback to the previous verified artifact. | A compromised release signing process remains a supply-chain risk. |
| Automation races | Durable intent, reconciliation, operation receipts, conditional update checks, one source identity, user-message precedence and a final authorization check. | A remote side effect can finish after local cancellation. Reconciliation must preserve that possibility. |

The [OWASP prompt-injection guidance](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) supports separating untrusted material, least privilege and human oversight.

**Important Deck integration gate:** project trust alone cannot serve as worktree confinement. The existing `openspec/changes/session-external-path-consent/proposal.md` permits trusted-project operations beyond the project under applicable permissions. Forge’s automated derived sessions need a specific policy covering the worktree, Git metadata, credentials, external writes and dangerous operations. Where the selected Deck runner cannot enforce that policy, automatic admission must stop for user approval.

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
  coordinator.blood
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
