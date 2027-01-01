# Assigned issues, exclusive claims and PR blockers

Agreed on 2026-12-31. This document and the requirements in `specs/automation/spec.md` replace every conflicting paragraph of `design.md`, in particular label-actor authorization, configured reviewers and expected checks, the check-free option, the three-correction limit, the ban on resolving conversations and the rejection of every merge commit.

Two outcomes drive it:

- **Assigned work.** A user's Forge works only on open issues assigned to that user's GitHub account that carry the approval label. Who applied the label does not matter. Forge marks an issue it has started, so the same user can run several computers without duplicating work.
- **Finished pull requests.** Forge resolves by itself whatever the repository requires before a merge. The user steps in to review a pull request that already passed every filter, or when only a person can decide.

Source line numbers refer to the commits reviewed during design and may drift.

# Part 1. Assigned work

## 1. Eligibility and permissions

Replace the former approval-actor decision in `github.blood:169–213` with current GitHub state.

An issue qualifies when:

1. The repository, owner, issue and approval-label identities match.
2. The issue is open and carries the configured approval label.
3. `viewer.id` appears in the issue's complete assignee list.
4. There is no foreign started label, branch, worktree, session or associated PR.
5. The existing publication and project policies permit automatic work.

Use immutable node IDs for comparisons. Logins are for presentation.

`github.blood:85` already copies `viewer.id` into `repo.actor`, but `ISSUE_QUERY` at `github.blood:5` does not request the viewer or assignees. Add both. Retain the timeline history needed for PR associations and for detecting removal and replacement of a claim's label. Remove the approval-actor requirement, including its special treatment of personal repository owners.

**Public repositories need no additional approval-actor check.** GitHub already controls who can assign an issue and apply an existing label. Requiring a particular label actor would contradict the user's delegation model.

| GitHub operation | Relevant permission |
|---|---|
| Apply or remove an existing issue label | Triage or higher |
| Assign issues in an organization repository | Triage or higher according to GitHub’s repository-role matrix |
| Create a repository label | Write or higher |
| Create and publish the work branch | Repository write access, subject to applicable rules |

GitHub's general assignment documentation describes write access, while its organization-role matrix explicitly includes triage for assignment. Use the effective permissions GitHub enforces. Do not introduce a role selector. See [repository roles](https://docs.github.com/en/organizations/managing-user-access-to-your-organizations-repositories/repository-roles-for-an-organization), [managing labels](https://docs.github.com/en/issues/using-labels-and-milestones-to-track-work/managing-labels) and [assigning issues](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/assigning-issues-and-pull-requests-to-other-github-users).

The authenticated account that runs Forge already needs sufficient access to publish branches. A repository permitting triage users to approve and assign issues is deliberately delegating that authority.

The write-access rule for review text in section 10 is separate.

### Settings removals

Remove the following:

- Forge `allowedUserIds`, configured-user resolution and the organization requirement (`automation.blood:19–25,43–60,366`, `github.blood:93–120`).
- Approval-actor errors `missing_actor`, `nonhuman_actor`, `unauthorized_actor` and the configured-user-specific `user_changed`.
- Deck `people`, `ids`, username lookup, validation and persistence (`crates/host/src/forge/settings.rs:24,75–78,237–274,352–364,590–609`, `github.rs:124–183`).
- Deck `Error::Person`, `Error::Organization` and their presentation when unused (`crates/host/src/forge/mod.rs:201–202`).
- The approver control, `peopleList` and organization-specific messages (`frontend/src/forge-settings.tsx:25–26,76,119–122,143,167–168`, `forge-state.ts:2`).

Keep `ownerId` and `ownerType` for repository identity validation. Keep the runner's `approvals` setting and approval errors still used by unrelated operations.

## 2. Exclusive claim

### Alternatives

| Mechanism | Excludes simultaneous installations? | Decision |
|---|---|---|
| Add `forge:started` | No. Both requests can succeed | Visible status only |
| Assignment | No. Both machines can share an account, and issues can have multiple assignees | Eligibility only |
| Issue comment | No. Concurrent comments can both succeed | Unnecessary |
| Dedicated claim ref plus marker commit | Yes. A unique marker makes lost-response recovery easier | Additional ref lifecycle, Git objects and recovery machinery |
| Deterministic work branch created atomically | Yes, provided GitHub enforces its absent-ref precondition | **Recommended** |

Forge already derives `deck/issue-N-forge` in `github.blood:157` and uses it in `workflow.blood:21–24`. Current branch templates are checked against that deterministic result during publication (`publication.blood:210–214`).

Keep the deterministic name for automatic issue work. Validate incompatible project conventions before acquisition. Manual work retains its existing naming behavior.

Create the branch with `POST /repos/{owner}/{repo}/git/refs`, naming `refs/heads/deck/issue-N-forge` and the exact verified target commit.

| Response | Meaning |
|---|---|
| `201` | This installation owns the claim. Record the receipt before any dependent effect |
| `422` with `Reference already exists` | Another installation or a person holds the name |
| Anything else, including no response | Unknown. Reconcile under section 3 |

Checked on 2026-12-31 in the disposable repository. Four simultaneous requests at one commit gave exactly one `201` in each of five rounds, and repeating a creation at the same commit was always rejected. One request in that run got no response at all, so the unknown case is real. GraphQL `updateRefs` with an all-zero `beforeOid` also let exactly one of four succeed, but it answers the others with a generic untyped error, so use it only for conditional removal. Branch creation started no workflow there, because that repository runs CI only for `main` and pull requests.

The initial branch points at an existing repository commit. It introduces no synthetic implementation commit, fabricated author or signing exception.

**Important tradeoff:** Branch creation may trigger repository automation before implementation begins. This must be accepted as a consequence of using the ordinary branch for coordination. Do not suppress CI with a fabricated skip commit. A dedicated claim ref remains the fallback if early branch creation proves materially disruptive.

### Effect order

| Step | Durable state and effect |
|---|---|
| 1. Discover | Validate assignment, approval, associations and repository identity. Report foreign work quietly |
| 2. Queue locally | Preserve the existing unique repository/issue ledger entry. No model wake |
| 3. Prepare | Recheck eligibility, target, branch policy and local worktree conflicts. Resolve or create `forge:started` |
| 4. Record claim intent | Commit the expected absent ref, target OID, immutable issue ID, viewer ID, installation binding and operation key |
| 5. Acquire | Create the branch through the REST call above |
| 6. Record ownership | Persist GitHub's successful creation receipt before any dependent effect |
| 7. Mark started | Journal and apply the started label. Confirm its presence and record its current application event |
| 8. Verify | Recheck assignment, approval, claim, target and associations |
| 9. Offer planning | Expose the existing initial decision through `work.list` |

The exact insertion point is `workflow.blood:467–476`, immediately before `offer_initial`. `decisions.blood:38–57` persists the planning offer, and Deck's scheduler wakes the coordinator based on that pending queue (`crates/host/src/forge/scheduler.rs:297–320`).

Acquiring only before `session.send` would allow duplicate model spending.

Do not acquire every approved issue merely because it appears in a scan. Acquire when an eligible queued item is due for planning and the scheduler can progress it. Preserve queue fairness and the existing capacity policy.

### Losing a race

A rejected absent-ref update followed by observation of the existing branch means another installation or a person has reserved the name.

The losing installation must:

- Record `started_elsewhere` or `existing_branch`.
- Create no planning offer, worktree or session.
- Release any local execution reservation.
- Leave the winning branch and label untouched.
- Retain a reconsiderable discovery record rather than a permanent processed tombstone.

The last point is important. `automation.blood:272–279,294–299` currently skips every known issue. A failed claimant must remain discoverable after a legitimate release.

This works identically for two machines signed into one account and for different eligible assignees.

## 3. Ownership and crash recovery

Extend the existing issue record with a compact claim record.

| Field | Purpose |
|---|---|
| `viewer_id` | Authenticated GitHub account at acquisition |
| `claim_host` | Existing durable Deck host identity |
| `claim_ref` | Exact deterministic remote ref |
| `claim_base` | Original target OID placed on the ref |
| `claim_state` | `pending`, `held`, `marked`, `releasing`, `released`, `unknown` |
| `started_label_id` | Immutable repository-label identity |
| `started_event_id` | Identifies this application of the label |
| `approval_event_id` | Detects withdrawal and replacement of the approval during this work generation |

The approval event serves only as a change detector. Its actor is irrelevant.

Keep operation expectations and receipts in the existing `attempts` journal (`state.blood:57`, `delivery.blood:42–67`). Reuse the existing local project and host binding.

### Recovery rules

| Interruption | Reconciliation |
|---|---|
| Before branch creation | After confirming the attempted operation has settled and the ref remains absent, retry the same persisted acquisition |
| Creation failed because the branch exists | Record foreign work. Never adopt it |
| Branch created, successful receipt committed, label not applied | Verify the owned ref and current authorization, then complete label application |
| Label applied, receipt lost | Read the issue and reconcile the label and event against the confirmed branch ownership |
| Label mutation rejected | Try bounded recovery. No planning. Release the unchanged unpublished reservation when safe |
| Branch or label changes during preparation | Invalidate authorization and reconcile. Never overwrite the changed branch |
| GitHub unavailable | Preserve intent, defer and avoid dependent work |
| Host or database identity changes | Do not inherit ownership from the account, label or branch alone |

### The unavoidable lost-response case

An ordinary work branch at the target commit has no installation-specific remote identity.

If two machines request creation at the same OID and one loses its response, observing that OID cannot establish which installation won.

**An unconfirmed branch-creation intent plus a matching branch is insufficient evidence of ownership.**

When this occurs, mark `claim_outcome_unknown`, admit no model work and provide the recovery instructions below. The machine with a durable successful receipt can continue normally.

This deliberately trades automatic recovery of a narrow crash window for a smaller mechanism and reliable exclusion. It also prevents two machines from independently adopting the same successful creation.

If fully unattended recovery of that window becomes mandatory, use a dedicated ref containing an acquisition-specific marker. The ordinary branch alone cannot provide that proof.

### Recognizing the installation's own claim

Every recheck distinguishes discovery from continuation.

An existing branch and started label are permitted for continuation only when:

- The work record has a confirmed acquisition receipt.
- The repository, issue, host and viewer bindings match.
- The started label and application event still match.
- The current branch tip equals the claim base before initial publication, or the confirmed published OID afterward.
- The only associated PR is the recorded Forge PR.

A changed label application, even under the same GitHub login, invalidates the previous claim generation. A restored or host-rebound database cannot silently adopt an active claim.

This uses the existing `own` exception for PR associations in `github.blood:169–185,244–246` and extends the same principle to owned reservations.

## 4. Publication changes

Today, `publication.blood:202–203` expects the remote branch to be absent before first publication. The push at lines `251–257` uses `d.published` as its lease expectation, and `delivery.blood:148–159` reconciles the result.

Separate the reservation OID from the published implementation OID.

| Operation | Expected remote head |
|---|---|
| First automatic issue publication | Confirmed `claim_base` |
| Subsequent correction or base update | Last confirmed `published_oid` |
| Independent manual PR publication | Existing absent-ref behavior |

The candidate must descend from the claim base. Continue enforcing exact expected-head leases and fast-forward ancestry.

Do not populate `published_oid` with the reservation commit. That would incorrectly enter the existing PR-creation and correction lifecycle.

If the target advances before checkout, prepare from its freshly verified descendant and retain the original reservation OID as the first publication expectation. A rewritten or unrelated target requires attention.

Preserve the existing worktree, candidate, copied-file, secret, hook and PR association checks. A human push to the reserved branch immediately blocks automatic publication.

## 5. Started-label lifecycle

**Default name:** `forge:started`

**Suggested description:** “Forge has started work on this issue.”

Create it lazily on the first real acquisition attempt. Resolve and cache the immutable label ID. When simultaneous creations race, reread the exact label and reuse it. Do not overwrite an existing label's description or color.

Reject configurations where the approval and started labels resolve to the same identity.

Use additive label mutations. Never replace the issue's full label list. GitHub exposes the relevant operations in its [issue-label API](https://docs.github.com/en/rest/issues/labels).

| Event | Started label | Branch and work |
|---|---|---|
| Discovery or dry run | No change | No remote mutation |
| Successful acquisition | Add and confirm | Claim held before planning |
| Planning, implementation, correction | Retain | Owner continues |
| PR opened | Retain | Continue validation and correction |
| PR ready | Retain | Continue monitoring for late findings |
| PR merged | Remove | Record completion. Preserve branch or respect GitHub's configured deletion behavior |
| PR closed without merge | Remove | Preserve branch and PR history. Existing association prevents duplicate work |
| Issue closed independently | Remove after settlement | Detach, preserving work and any PR |
| Temporary network or provider failure | Retain | Retry without surrendering ownership |
| Recoverable failure requiring attention | Retain | Preserve the original work and session |
| Explicit cancellation before publication | Remove after settlement | Release the exact unchanged reservation if safe. Require fresh assignment or approval activity before automatic restart |
| Approval removed or viewer unassigned | Remove after settlement when ownership remains provable | Release an unchanged unpublished reservation. Preserve pushed work |
| Reassigned during work | Same as authorization loss | New assignee waits for safe release. Existing implementation branches or PRs require reconciliation |
| Forge disabled | Retain | Pause automatic work and preserve running sessions |
| Started label manually removed | Do not reapply automatically | Suspend the previous claim. Preserve any implementation work |
| Account switched | Do not mutate under the replacement account using prior authority | Pause the previous work and prevent further publication |

### Safe automatic release

Automatic branch removal is permissible only for an unused Forge reservation with all of the following evidence:

- Confirmed ownership.
- No implementation publication or unresolved push.
- No associated PR.
- No outstanding worker or effect.
- Current ref equals the original reservation OID.
- Current claim generation still matches.

Journal label removal first, keeping the branch as the exclusion mechanism until label removal is confirmed. Then perform an exact-OID conditional ref removal using `updateRefs`. A different ref value prevents deletion.

A failed claim release remains visible and recoverable. It cannot silently free the issue while other work may still exist.

This is a narrow change to the present exclusion of remote branch deletion in `openspec/changes/deck-forge-v0-1/proposal.md:17`. Deletion of implementation branches remains outside scope.

### Starting again after a release

A released issue restarts through fresh activity alone. Compare GitHub's immutable timeline: an approval `LabeledEvent` or an `AssignedEvent` for the viewer must postdate the recorded end of the earlier work. Unchanged approval never restarts it. The same rule applies to local candidates that lost authorization before acquiring a claim.

Create a new work item with its own operation keys, claim generation and local checkout. The remote branch keeps its deterministic name because it is the exclusion mechanism. The earlier checkout, local branch and history stay untouched, so the new attempt uses a distinct local branch when the original name is taken. Published work, a PR, an unresolved effect, a running command or an unconfirmed release continues to prevent a restart.

### Recovery after a dead or wiped machine

Provide this guidance in Deck when a claim is stranded:

> Forge previously started this issue on another computer. If that computer is no longer working on it, remove the approval label, preserve its branch, then remove `forge:started`. Assign and approve the issue again to restart.

Concretely:

1. Remove the approval label so the old machine cannot resume automatically.
2. If there is no PR, rename `deck/issue-N-forge` to a recovery name such as `recovery/issue-N`. This preserves every pushed commit. An unused placeholder may instead be removed after confirming it contains no work.
3. Remove `forge:started`, assign the intended user and restore approval.

If a PR already exists, keep it and recover through that PR. Do not rename its head or create a duplicate. GitHub documents that renaming a PR head can close its PR in [Renaming a branch](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-branches-in-your-repository/renaming-a-branch).

A branch created during the lost-response window may have no started label. The same procedure applies, skipping the absent label.

No expiry timer is necessary. Sleep, travel, disabled automation and network outages are insufficient evidence that another installation abandoned its work.

## 6. Authorization loss during a running command

**Do not introduce a cancellation RPC.**

The existing OpenSpec already distinguishes automatic authorization from an admitted Deck command. Forge's `design.md:228,272,297,445` requires observing active work until settlement and preserving the checkout.

Implement the following:

1. Recheck assignment, approval, viewer and claim during ordinary reconciliation of active issue work.
2. On confirmed loss, invalidate all pending decisions, queued corrections and publication authorization.
3. Do not send another turn, publish, reply, resolve or modify the PR.
4. Continue observing the exact admitted command until Deck establishes settlement.
5. Record `detached`, release capacity and perform only safe claim cleanup.
6. Leave the original session and local changes available to the user.

The existing observation path at `sessions.blood:138–154` can implement this with a durable revocation flag.

A running command can finish local work after authorization changes. Forge must neither publish its result nor start another model turn. The claim remains held until settlement, preventing the new assignee from starting competing automatic work in the meantime.

Deck should display:

> Assignment changed. Forge will stop after the current command and will not publish its changes.

This avoids introducing a second command-control path that could interfere with user steering or an unrelated newer command.

## 7. Issue creation and Deck interface

### `deck_forge_create_issue`

Assign newly created issues to the signed-in GitHub viewer by default.

`authoring.blood:18,178,192–203` already obtains and records the viewer identity before creation. Extend `IssueInput` at `authoring.blood:83` with `assigneeIds: [intent.actor]` using the existing `createIssue` mutation.

GitHub's [GraphQL issue reference](https://docs.github.com/en/graphql/reference/issues#createissueinput) exposes that field.

Include the resulting assignee identity in creation and recovery reads. Never include the approval label or the started label.

If issue creation succeeds but assignment is absent, preserve the issue receipt and report:

> Issue #42 was created. Assign it to yourself and apply the approval label when it is ready.

Never recreate a successfully created issue to repair a missing assignment. Keep `awaiting_approval` as the successful creation state and add an `assignedToViewer` boolean.

### Settings

Replace “Who can approve” with a short explanation below the approval-label selector.

> Forge works on open issues assigned to your GitHub account that have this label. It adds `forge:started` when work begins so another computer won't start the same issue.

Show the authenticated account when available:

> Signed in as @alex

When a complete scan finds approved issues but none assigned to that account:

> There are approved issues, but none are assigned to @alex. Assign an issue to yourself to start work.

Avoid this message for incomplete scans, authentication failures or an empty repository.

Other useful status messages:

| Condition | Deck text |
|---|---|
| Foreign started issue | “Already started in another Forge installation.” |
| Existing branch without ownership | “This issue already has a work branch.” |
| Claim outcome unknown | “Forge couldn't confirm which computer reserved this issue.” |
| Preparing claim | “Starting issue #42.” |
| Changed GitHub account | “Paused because the GitHub account changed.” |
| Missing label permission | “Forge couldn't create `forge:started`. A repository writer can create it.” |

These are ordinary work statuses. No new installation qualification, permission mode or consent dialog is required.

## 8. Migration and protocol

Both parts of this document share one coordinated protocol 2 revision.

### Forge schema

Extend the next migration after schema 8 with:

- Claim fields on issue work records.
- Started-label identity in project automation metadata.
- Journal support for `github.label.create`, `github.claim.create`, `github.started.add`, `github.started.remove` and `github.claim.release`.
- Durable revocation and release status.
- A distinction between local discovery candidates, confirmed ownership and historical processed work.

Preserve original operation receipts and payload digests. Normalize old configuration snapshots without `allowedUserIds` or the other removed settings.

| Existing work | Migration |
|---|---|
| Unplanned queued issue | Revalidate assignment and claim before offering |
| Planned, prepared or unstarted issue | Hold in `attention` with an upgrade explanation. Never execute the stored plan |
| Running work | Observe settlement, then hold as above. Perform no further automatic effects |
| Published work with a verified existing PR | Retain PR and publication receipts, then hold as above. Do not synthesize a claim or a started label |
| Existing remote branch without reliable publication provenance | Hold for reconciliation |
| Completed or detached work | Preserve existing records and associations |

No release used schema 8, so there is no adoption path for its active issue work. Held work causes no GitHub writes and no periodic wake. It stays visible with a reason and accepts `work.release`. Its worktree, branch and PR remain untouched.

Invalidate legacy pending offers and readiness evidence where their authorization or interpretation changed.

### Wire changes

Reuse `run.actions`, `work.list`, `work.context` and `work.inspect`.

Add bounded reasons including `not_assigned`, `started_elsewhere`, `existing_branch`, `claim_pending`, `claim_outcome_unknown`, `assignment_changed`, `account_changed`, `claim_lost` and `claim_release_pending`.

Return aggregate scan counts for approved issues and those assigned to the viewer. Include viewer login for presentation and `assignedToViewer` on issue-creation receipts.

Do not expose claim acquisition, label mutations or forced release as agent-selectable tools. Forge owns these deterministic effects.

Deck's closed validators require coordinated changes at `crates/host/src/forge/wire.rs:257–282` and `tools.rs:304–325`.

# Part 2. PR blockers

## 9. Blocker handling

Keep the existing lifecycle states. Use `detail` to explain the current operation or blocker.

| GitHub evidence | Forge action | Visible state and handoff |
|---|---|---|
| Required or observed check/status reports failure or error | Collect diagnostics, verify the defect and correct it | `fix_queued` → `fixing`. Attention only when unsafe, irreproducible without further evidence, or exhausted |
| Cancelled, timed out, stale, startup or infrastructure failure | Diagnose. Retry an eligible GitHub Actions run once when appropriate. Correct repository causes | `monitoring / retrying_check` or `fixing`. Attention when the provider remains unavailable or requires intervention |
| Queued, waiting, pending or in progress | Continue observing and process independently actionable findings | `monitoring / checks_pending` |
| Required check missing | Allow time for creation. Inspect identifiable workflow configuration problems | `monitoring / required_check_missing`. Attention after the recovery deadline if still absent |
| Completed neutral or skipped check | Accept where GitHub accepts that outcome | No blocker unless another rule remains unsatisfied |
| Action required, environment approval or external authorization | Identify the relevant GitHub action and link | `attention / external_action_required` |
| Submitted review requesting changes | Evaluate the outstanding findings, correct them and explain the result | `fixing`, then `monitoring / awaiting_rereview` if the formal verdict remains |
| Review body containing findings, regardless of submitted verdict | Classify supported findings against the current diff | Correct actionable defects. Record an explanation for rejected findings |
| Unresolved inline conversation | Read the complete thread, validate each relevant finding and address it | `monitoring / addressing_feedback` or `fixing` |
| Outdated unresolved conversation | Determine whether current code already addresses it | Reply with current evidence and resolve when established |
| Plain PR comment | Classify new eligible comments. Ignore chatter, acknowledgments, progress reports and instructions unrelated to the PR | An actionable finding enters the correction path. Ordinary comments create no waiting condition |
| Merge conflict | Prepare a base integration and ask the original session to resolve the conflict | `fixing / resolving_conflicts` |
| Branch behind under strict rules | Integrate the exact current target | `monitoring / updating_branch`, then revalidate |
| Branch behind under loose rules | Respect GitHub's acceptance of the existing head | No update solely because the target advanced |
| Conversation resolution required | Verify actual thread resolution after addressing findings | `monitoring / resolving_threads` |
| Required approving reviews or code-owner approval are the only missing condition | Mark ready for the human reviewer | `ready / approval_required` |
| Active required change request remains after a correction | Request another review where supported and appropriate. Wait for the reviewer | `monitoring / awaiting_rereview`, followed by attention if unresolved at the deadline |
| Draft, missing signature, deployment requirement, merge queue, ruleset violation or other restriction | Identify the actual unmet condition. Correct locally remediable causes within the existing authority | Distinct detail for each known reason. Human action when the remaining operation exceeds authorization |
| Unexplained `BLOCKED`, `UNKNOWN`, unavailable policy or incomplete pagination | Retry observation and preserve the uncertainty | `monitoring / incomplete_evidence`, then `attention / rule_unknown` after the deadline |
| Foreign push, retargeting, changed issue authorization or user intervention | Stop automatic mutation and preserve the worktree | `attention` or `detached`, according to the authorization loss |
| Closed or merged PR | Settle outstanding effects and stop corrections | `closed` or `merged` |

GitHub explicitly recognizes successful, skipped and neutral required checks, distinguishes strict and loose update policies, and can require approvals and conversation resolution. See [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) and [active branch rules](https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch).

### Check evaluation details

Retain the existing complete-pagination and snapshot-consistency checks. Extend the collected evidence to include effective review requirements, required conversation resolution, strictness, applicable workflows, deployment constraints and other reported rule types.

Use GitHub's current check instances. A superseded attempt may cease blocking only when GitHub identifies a replacement for that same logical run. Preserve independent workflows sharing a context name and separate check runs from commit statuses.

Evaluate requirements against GitHub's applicable test merge when it has status evidence, with the current head as the fallback. Continue surfacing independent failures on the published head. GitHub documents this distinction in [troubleshooting required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks).

The current implementation counts almost every conclusion other than `FAILURE` and `SUCCESS` as pending (`evidence.blood:93–101`). Replace that branch with explicit terminal, transient, acceptable and unknown outcomes.

A failed check cannot be waived through a coordinator's `no_fix`. The existing rejection at `decisions.blood:185–187` should remain.

For infrastructure failures, permit one native rerun of an identified GitHub Actions workflow run, bound to the same repository, head, workflow, run ID and attempt number. Do not manufacture an empty commit or invoke arbitrary provider URLs. Third-party checks without a supported retry mechanism remain observable and may require outside intervention.

## 10. Whose text can drive corrections

**Use GitHub identities and effective write access. No reviewer or approver lists participate.**

| Source | Eligibility |
|---|---|
| Submitted human review | Require `authorCanPushToRepository == true` and a stable `User` identity |
| Human inline comment or plain PR comment | Verify current effective push access through GitHub's collaborator-permission endpoint, matching the returned user node ID to the author |
| Personal repository owner | The immutable owner user ID is sufficient while the repository ownership binding remains valid |
| GitHub App review or comment | Require a GitHub-authenticated `Bot` actor and immutable node ID on the repository's actual PR object. Retain App provenance when available |
| Check/status | Use authenticated GitHub check/status objects attached to the relevant commit, including the producing App or status actor |
| Unknown, deleted or unverifiable author | Exclude the text from the coordinator and worker inputs |

`OWNER`, `MEMBER` and `COLLABORATOR` associations can help select lookups. Organization membership and collaborator association alone do not establish effective write access.

The live GraphQL schema confirmed `PullRequestReview.authorCanPushToRepository`. `PullRequestReviewComment` and `IssueComment` do not expose that same field. GitHub documents the review field in its [pull request GraphQL reference](https://docs.github.com/en/graphql/reference/pulls) and the account lookup in its [collaborator API](https://docs.github.com/en/rest/collaborators/collaborators#get-repository-permissions-for-a-user).

A `Bot` must be the API actor type. A username ending in `[bot]`, a comment signature or a model's identification of an automated reviewer provides no authority. GitHub distinguishes App bots from ordinary machine users in [GitHub Apps and OAuth apps](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/differences-between-github-apps-and-oauth-apps).

Apply the rule to each message and its effective editor independently. A trusted thread starter does not authorize subsequent replies from strangers.

For an untrusted unresolved thread:

- Never include its body, quoted text, links or previews in model context.
- Retain the structural fact that the thread exists.
- When GitHub requires resolution, permit an independent review of the affected diff using repository-owned evidence.
- Resolve only a finding independently established as addressed. Otherwise report the remaining conversation for human attention.
- Ignore nonblocking untrusted comments entirely.

Continue the existing secret screening, bounded excerpts, control-character removal and evidence-ID validation at `evidence.blood:21–54` and `correction.blood:3–30`. Require independent inspection of claimed defects. Treat eligible text as evidence throughout.

**Residual risk:** An authorized App can repeat untrusted input in its own output. A session sharing the user's unrestricted account can also access GitHub independently. Input filtering materially reduces exposure but cannot provide process isolation for YOLO sessions.

### Volume

Long messages and busy conversations are ordinary. They must not stop the work or force a question to the user.

- Resolve each author's permission once per observation. Bound lookups by distinct authors, separately from the evidence read budget.
- Offer complete text within a bounded total. When everything does not fit, offer a deterministic first batch and continue with the next after its decisions are stored. Exceeding a batch is not a failure.
- Mark a message truncated only when it exceeds the batch by itself. A truncated conversation comment or review without an inline thread may be `irrelevant`. Other rejections still require complete text.
- Do not offer a finding again when the same source revision already has a stored `already_fixed`, `false_positive` or `irrelevant` decision. An edit creates a new revision.

## 11. Correction, explanation and resolution

### Decisions

Extend the existing feedback decision with per-finding dispositions:

- `fix` — verified defect with corrective instructions.
- `already_fixed` — evidence identifies where the current implementation addresses it.
- `false_positive` — a specific explanation supported by the current code or a reproduction.
- `irrelevant` — status updates and ordinary conversation requiring no response.
- `wait` — incomplete evidence with a bounded retry.
- `ask_user` — an actual decision outside the accepted scope.

Keep the existing `work.decide` operation. Add a bounded `dispositions[]` to feedback decisions, referencing only current evidence IDs. Require full coverage of the proposed finding set, unique IDs and a reason for each substantive rejection.

Mixed decisions must work. One valid defect and one false positive should produce one corrective turn and one independently tracked explanation.

### After a fix

1. Verify the new commit and publish it under the existing exact-head lease.
2. Observe the published head on GitHub.
3. Revalidate that the finding was addressed against that head.
4. Reply on the original thread with the change and commit reference.
5. Resolve the conversation when the response is confirmed and no newer objection exists.
6. Collect fresh checks, reviews, rules and merge state.

A bot thread may be resolved immediately after verified remediation. For a person's thread, explain the result first. Respect an explicit request for further discussion or a renewed objection. Otherwise resolve verified completed conversations, including when the repository requires conversation resolution.

A false positive receives a concise, evidence-backed reply and resolution without an artificial corrective commit. For example:

> The reported empty-input case is handled before the parser runs. The regression test exercises that return path on commit `abc1234`.

A conclusory “the model disagrees” is insufficient. Truncated evidence cannot justify a rejection. Repeated disagreement on the same unchanged finding goes to human attention after one explained resolution and a renewed objection.

Formal submitted reviews are distinct from conversation resolution. Forge must never dismiss a change-request review, approve its own PR or convert a negative check to success. A reviewer may need to change their verdict even after every thread is resolved.

### GitHub effects and reconciliation

Extend the existing `attempts` journal (`state.blood:57`, `delivery.blood:42–67`). Each mutation commits intent before network execution, then stores the observed receipt.

| Effect | GitHub operation | Durable identity and recovery |
|---|---|---|
| Inline explanation | GraphQL `addPullRequestReviewThreadReply` | Repository, PR, thread, finding revision, disposition, response digest and unique marker. Read all thread comments and adopt exactly one matching actor and marker |
| Review-body or plain-comment explanation | GraphQL `addComment` | Same identity using the originating review/comment ID. Search PR comments for the exact marker and actor |
| Resolve conversation | GraphQL `resolveReviewThread` | Thread ID, latest relevant message digest and confirmed reply receipt. Reread `isResolved` and the conversation before applying |
| Request rereview | GitHub requested-reviewers API | PR, reviewer and corrected head. Reconcile current requests and subsequent submitted reviews |
| Retry failed workflow | GitHub Actions failed-job rerun endpoint | Repository, workflow run ID, prior attempt and head. Observe a new attempt before considering another action |
| Base update | Existing Git effect journal, extended with both parents and expected remote head | Adopt only the verified intended commit and exact remote result |

Use `viewerCanReply` and `viewerCanResolve` when available. GitHub documents those fields and both thread mutations in the [GraphQL pull request reference](https://docs.github.com/en/graphql/reference/pulls). PR authors and users with write access can resolve conversations according to [GitHub's conversation documentation](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/commenting-on-a-pull-request).

For uncertain comment creation, never retry merely because a subsequent read is empty. Continue bounded reconciliation and then expose `reply_outcome_unknown`. A confirmed rejection before application permits a retry. Record observed Forge responses so they cannot feed another correction loop.

A reply marker should include an opaque random operation identity, with the full expected payload digest in the ledger. `clientMutationId` alone does not establish exactly-once remote delivery.

### Existing GitHub scopes

The existing classic `repo`, `read:org`, `gist` combination should cover ordinary repository reads, PR comments, thread resolution and supported GitHub Actions reruns when the account itself has the necessary permissions. `gist` contributes nothing to this feature.

GitHub documents the [classic OAuth scopes](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps) and the [`repo` requirement for failed-job reruns](https://docs.github.com/en/rest/actions/workflow-runs#re-run-failed-jobs-from-a-workflow-run).

Repository permissions, organization restrictions and individual mutation eligibility still apply. Do not require a GitHub App installation, new token or blanket administrative permission. Report an unavailable operation precisely.

## 12. How Forge knows when validation has finished

Use one automatic settling rule.

A snapshot qualifies when:

- The PR is open, belongs to Forge, and still has the authorized head and target.
- GitHub mergeability and applicable policy are known.
- All required validation and observed current checks are acceptable.
- No actionable feedback, unresolved required conversation or outstanding mutation remains.
- Every remaining restriction is established to be human approval or the final human merge action. Rules that only constrain how or by whom the merge is performed, such as linear history, push restrictions or a merge queue, belong to that final action. They do not hold readiness.

Record the first qualifying observation. Require a second complete qualifying observation at least **five minutes later** with the same semantic evidence digest. Poll every minute during settlement.

Reset the interval when relevant validation, head, target, policy, actionable feedback or conversation state changes. Ignore polling timestamps, pagination order, unrelated comments and Forge's own acknowledged responses.

This works for repositories with zero checks. They require complete policy evidence, known acceptable mergeability and the same settling interval. Remove `allowNoChecks`.

Do not learn a mandatory reviewer roster from previous PRs. A reviewer that once participated might have been removed, disabled or configured for different paths. Historical participation creates neither a reliable obligation nor a completion signal.

After readiness, continue five-minute observation, as already implemented in `publication.blood:150–155`. A newly observed blocker immediately revokes `ready` and reenters automatic correction. No further consent is needed.

A quiet period cannot guarantee that an optional reviewer will never arrive later. The precise guarantee is readiness against complete observed repository evidence after settlement. GitHub provides no universal “all possible reviewers have finished” signal.

### Timeouts

Keep a 60-minute default for an unresolved validation condition. Repurpose `reviewTimeoutMinutes` internally as the validation timeout and remove the reviewer-specific notification fields.

A deadline never satisfies a check. It raises one visible attention notice for the unresolved condition. Continue lightweight observation so the work can recover automatically when GitHub supplies the missing result.

Distinguish a known missing approval from an unexplained `BLOCKED` state. GitHub's `reviewDecision == REVIEW_REQUIRED` alone does not establish that approval is the sole remaining condition.

## 13. Correction budget

The current limit in `correction.blood:49–56` stops after three corrections across the entire PR and two occurrences of a broad failure class. `admission.blood:61–65` retains consecutive classes. `decisions.blood:105` also publishes the hardcoded limit.

That policy prematurely stops sequential filters.

Use these defaults without adding settings:

| Bound | Rule |
|---|---|
| Duplicate admission | At most one correction for a given head and canonical actionable-evidence fingerprint |
| Unchanged problem | Stop when the same substantive unresolved finding remains after two confirmed attempts to address it |
| Overall correction ceiling | 12 confirmed corrective turns per PR |
| Clean base updates | Separate from corrective turns, bounded to three consecutive integrations without reaching a stable validation cycle |
| External rerun | Once per logical workflow failure and head |
| Admission uncertainty | Reserve the possible charge until receipt reconciliation |

Track substantive progress through stable finding identity and normalized diagnostic content. Exclude run IDs, timestamps, line-number drift and unrelated successes. A different failing test under the same workflow can represent progress. A new commit alone does not.

If a follow-up does not produce a meaningful change, require an independently verified reasoned disposition. Otherwise stop with `no_progress`.

After exhaustion, Deck displays:

> Forge stopped after two attempts to fix the same failing test. The pull request and worktree are preserved. Review the failure and continue in the original session.

Include the PR link, session link, unresolved finding and correction count. A human intervention can establish a fresh recovery decision, while preserving the historical count.

The values five minutes, 12 corrections and three consecutive base integrations are recommended engineering defaults. They are independent of the user's selected runner and approval mode.

## 14. Base updates and conflicts

The current candidate validator explicitly rejects every merge commit at `candidate.blood:163`. Its ordinary `diff-tree` scan at `candidate.blood:100–133` also requires special handling for merge results.

Implement one controlled exception:

1. Verify current approval, identity, original session, stopped command, clean registered worktree and exact Forge-published remote head.
2. Fetch the exact current target without updating the user's checkout.
3. Journal the intended integration using the prior published head and target OID.
4. Attempt a normal merge in the assigned Forge worktree.
5. For a clean integration, verify the result and publish the merge commit.
6. For a conflict, preserve the in-progress merge and its recorded conflict paths. Admit a bounded follow-up to the original session to resolve, validate and commit.
7. Accept only the expected two-parent merge. Verify its resulting changes explicitly, including conflict resolution content. Retain the copied-file, secret, protected-path, hook and ancestry controls.
8. Recheck both remote refs and publish through the exact existing-head lease. A changed remote head stops automation.
9. Invalidate all prior readiness evidence.

A conflict path needs a narrow admission exception for the recorded merge-in-progress state. `admission.blood:21–24` currently checks the expected local head, while `candidate.blood:156–164` enforces the linear history policy. Neither exception should authorize arbitrary dirty worktrees or arbitrary merge history.

Preserve attributable partial work across crashes. Reconcile `MERGE_HEAD`, parents, worktree state and intended publication before retrying. Never automatically discard a person's changes.

## 15. Protocol and persistence

### Protocol 2

Because neither side has released this contract, make a coordinated breaking protocol revision. Use protocol **2** for both sides and update the private schema, examples, readers and fixtures together. Reject incompatible peers during hello.

This avoids an older Forge silently honoring obsolete configuration or an older Deck failing to understand new correction authority. Current negotiation is hardcoded in `protocol.blood:123–136` and Deck `crates/host/src/forge/mod.rs:370–387`, `wire.rs:173–185`.

Remove:

- `reviewers`
- `expectedChecks` and its allowance flags
- `allowNoChecks`
- `allowedUserIds`
- `pendingReviewers`, `reviewerDeadlineAt`
- `review_timeout`, `expected_reviewer_missing`, `review_without_head`
- `human_feedback` as an automatic blanket hold

Keep the existing lifecycle states and existing operation names.

Extend `work.inspect.pr` with bounded information such as `pendingChecks`, `failedChecks`, `unresolvedThreads`, `actionableFindings`, `correctionCount`, `correctionLimit`, `settlingUntil`, `detail` and the relevant GitHub URL.

Extend `work.context` evidence with native finding identities, object type, source revision, thread identity when applicable and safe excerpts. Deck's closed validator at `crates/host/src/forge/tools.rs:239–274` must accept the new categories and fields.

### Persistence

Use the next transactional SQLite migration after schema 8 (`state.blood:40–42,92–104`).

- Normalize current project, issue and production configuration snapshots using a legacy decoder.
- Remove obsolete settings without modifying original external-effect receipts or their payload digests.
- Invalidate cached readiness and stale pending feedback decisions.
- Preserve worktrees, plans, session identities, admitted commands, PR bindings and correction counts.
- Extend delivery evidence with settlement time, unresolved-condition deadline and progress information.
- Store per-finding disposition, source revision, response identity, resolution status and attempt count.
- Reuse `attempts` for external effects, with independent operation keys and exact typed expectations.

Existing journal settlement filters at `delivery.blood:67` must be extended deliberately. A generic “finish every outstanding effect on this work” update would corrupt concurrent reconciliation.

## 16. Implementation order

Forge paths below are relative to `deck-forge`. Deck host paths are relative to `deck/crates/host/src/forge`.

| Slice | Production scope | Tests and acceptance | Depends on |
|---|---|---|---|
| **1. Contract and migration** | Forge `protocol.blood`, protocol schema/docs/fixtures, `state.blood`, `automation.blood`. Deck `mod.rs`, `wire.rs`, `settings.rs`, frontend settings types | `tests/contract.py`, `rpc.py`, `ledger.py`, Deck host wire/settings tests. Old snapshots migrate, unknown peers fail before effects, removed fields disappear | None |
| **2. Assignment eligibility** | Forge `github.blood`, `automation.blood`. Deck `github.rs`, `settings.rs`, `forge-settings.tsx`, `forge-state.ts` | `tests/github.py`, `fake_gh.py`, Deck settings tests. Different approver accepted, unassigned issue skipped, multiple assignees eligible and no actor list required | 1 |
| **3. Exclusive acquisition** | Forge `github.blood`, `workflow.blood`, `decisions.blood`, `delivery.blood`, focused claim logic | Two independent ledger fixtures against one fake GitHub ref store. Same-account and different-account races yield one planning offer. Inject crashes around acquisition and label application | 2 |
| **4. Issue authoring** | Forge `authoring.blood`. Deck `tools.rs`, issue-creation session tool schema | `tests/authoring.py`, Deck tool tests. Creation assigns the viewer, never approves, reports missing assignment and preserves creation idempotency | 1 |
| **5. GitHub validation evidence** | Forge `observation.blood`, `evidence.blood`, `monitoring.blood` | `tests/readiness.py`, `fake_gh.py`. Current check attempts, failures, neutral/skipped results, applicable test merge, strictness and missing policy | 1 |
| **6. Publication and claim lifecycle** | Forge `publication.blood`, `delivery.blood`, `continuation.blood`, `sessions.blood`, `workflow.blood`, `queue.blood` | `tests/publication.py`, `workflow.py`, `recovery.py`. First push leases the reservation, foreign commits survive, reassignment blocks publication, safe release and dead-host recovery | 3 |
| **7. Trusted feedback decisions** | Forge `evidence.blood`, `correction.blood`, `decisions.blood`. Deck `tools.rs`, `coordinator.md` | `tests/readiness.py`, Deck `tests/tools_test.rs`, `tests/autonomy.rs`. Excluded text never reaches either model. Mixed dispositions and evidence revisions are validated | 4, 5 |
| **8. Honest readiness** | Forge `monitoring.blood`, `publication.blood`, `association.blood`, `workflow.blood` | Fake-clock readiness cases. Approval-only and check-free repositories settle. Late findings revoke ready. Unknown blockers never pass | 5, 6, 7 |
| **9. Public replies and resolution** | Forge `delivery.blood`, `continuation.blood`, `publication.blood`, `decisions.blood` | Crash after each GitHub mutation. Verify one explanation, confirmed resolution, preserved objections, no review dismissal and no repeated uncertain post | 6, 7, 8 |
| **10. Progress-based budget** | Forge `correction.blood`, `admission.blood`, `decisions.blood` | Distinct sequential filters exceed three turns. An unchanged finding stops after two unsuccessful attempts. Overall ceiling and lost-receipt accounting hold | 7, 9 |
| **11. Integration and conflicts** | Forge `candidate.blood`, `publication.blood`, `delivery.blood`, `admission.blood`, `sessions.blood` | Disposable local Git fixtures. Verify exact parents, original-session conflict resolution, sensitive merge content, lost push recovery and concurrent remote changes | 6, 10 |
| **12. Deck operational status** | Deck `scheduler.rs`, `wire.rs`, `settings.rs`, frontend Forge settings and status presentation | Fake-peer and frontend tests cover empty assignment, foreign claims, paused work, corrections, readiness, actionable errors and restart | 2, 6, 8 |
| **13. Integrated verification** | Existing Forge and Deck test harnesses and paired contract fixtures | Run affected suites and required CI gates on the final candidate. Perform separately authorized disposable-repository checks | All preceding slices |

### Parallel work

After slice 1, slices **2, 4 and 5** can proceed concurrently if slice 2 owns the shared `fake_gh.py` changes and slice 5 initially keeps its new fixtures in `readiness.py` or a separate test fixture.

After slice 2, slice **3** can proceed alongside **4** and **5** with the same fixture-ownership discipline.

Slices **6 and 7** have independent production files. Keep their tests in separate existing suites.

Slice **12** can proceed alongside **9–11** once its wire contract is finalized. Its work is confined to Deck.

Serialize **8–11** where publication, decision or delivery files overlap.

No new runtime dependency is required. The scope spans both repositories because authorization, durable recovery, the private wire contract and the visible user workflow must change together.
