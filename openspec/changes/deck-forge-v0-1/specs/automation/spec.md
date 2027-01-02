# Automation

## ADDED Requirements

### Requirement: Assigned and approved issues (GH-01)
Forge SHALL admit an issue for automatic work only when it is open, belongs to the configured repository, carries the approval label and has the authenticated GitHub viewer among its current assignees, compared by immutable node identity. Who applied the label SHALL NOT matter.
Forge SHALL revalidate this before planning, preparation, session admission, publication and any further automatic action. Losing it SHALL prevent new automatic actions, while existing execution stays observable until settled.

#### Scenario: Approval by another person
- **GIVEN** an open issue assigned to the viewer
- **WHEN** another GitHub user applies the approval label
- **THEN** the issue is eligible

#### Scenario: Approval without assignment
- **GIVEN** an approved issue that is not assigned to the viewer
- **WHEN** a scan runs
- **THEN** no claim, planning decision, worktree or session is created

#### Scenario: Reassigned during work
- **GIVEN** a running session for an issue
- **WHEN** the viewer is unassigned or the approval label is removed
- **THEN** the current command may finish, and Forge sends no new turn and publishes nothing

#### Scenario: Work completes while disabled
- **GIVEN** a running automatic task and automation is disabled
- **WHEN** the task completes successfully
- **THEN** Forge records settlement and releases capacity without publishing
- **AND** publication resumes only after renewed enablement and current GitHub authorization

#### Scenario: Compatible operational revision
- **GIVEN** completed work and a revision changing only scheduling, resource or PR presentation settings
- **WHEN** the current revision is enabled and the issue remains authorized
- **THEN** Forge may publish the existing verified work using the current presentation policy

#### Scenario: Material change
- **GIVEN** completed work and a changed issue body, target, profile or production convention
- **WHEN** publication is attempted
- **THEN** the item requires explicit acceptance of the observed change
- **AND** acceptance fails if the observation changes again

#### Scenario: Forge's own PR
- **GIVEN** a verified Forge PR referenced by its source issue
- **WHEN** Forge repeats eligibility before correction
- **THEN** that PR alone is exempted from association exclusion
- **AND** another associated PR continues to block automatic intervention

### Requirement: Exclusive automatic work (GH-02)
Forge SHALL acquire an eligible issue by atomically creating its deterministic remote work branch, and SHALL add the `forge:started` label before offering the issue for planning. A matching branch name, commit, account or label alone SHALL NOT establish ownership.
Another installation's started label, an existing branch, worktree, session, processed record or associated PR in any state SHALL prevent admission. Scheduled and manual scans SHALL share one ledger and admit each issue at most once per authorization.
After work ends without a publication and any claim has been confirmed released, Forge SHALL admit the issue again only when its approval label or the viewer's assignment was applied after that work ended. The new attempt SHALL be separate work and SHALL preserve the earlier record, session and checkout.

#### Scenario: Overlapping scans
- **GIVEN** an issue linked to an open, closed or merged PR
- **WHEN** manual and scheduled scans overlap
- **THEN** no work is admitted for it

#### Scenario: Two computers
- **GIVEN** two installations with separate ledgers, signed in to the same account or to two assignees of one issue
- **WHEN** both try to acquire it at once
- **THEN** exactly one offers it for planning and the other reports it as started elsewhere

#### Scenario: Started elsewhere, then released
- **GIVEN** an installation that lost an acquisition
- **WHEN** the issue is later released and is still eligible
- **THEN** that installation can acquire it

#### Scenario: Approved again after cancellation
- **GIVEN** work cancelled before publication whose reservation and started label were confirmed removed
- **WHEN** the user removes and applies the approval label again, or is assigned again
- **THEN** the next scan admits the issue as new work without a manual reset
- **AND** the earlier session, commits and checkout remain available

#### Scenario: Cancelled without new approval
- **GIVEN** cancelled work whose approval and assignment did not change afterwards
- **WHEN** scans repeat
- **THEN** the issue is not admitted again

#### Scenario: Lost acquisition response
- **GIVEN** a branch creation whose result is unknown
- **WHEN** the branch exists and ownership cannot be established
- **THEN** no model work starts and the branch is preserved for the user

#### Scenario: Owner restarts
- **GIVEN** a confirmed claim that matches GitHub
- **WHEN** Forge restarts
- **THEN** its own label and branch permit it to continue

#### Scenario: Started label removed by a person
- **WHEN** someone removes `forge:started` during work
- **THEN** Forge does not add it again, and it pauses and preserves the work

#### Scenario: More issues than one scan can examine
- **GIVEN** more labeled issues than the time budget allows, many of them ineligible
- **WHEN** scans repeat
- **THEN** each scan continues after the last examined issue
- **AND** every issue is eventually examined

#### Scenario: User accepts a mention
- **GIVEN** an issue held only because a PR mentions it
- **WHEN** the user approves it and a different PR mentions it later, before work starts
- **THEN** the approval admits it once and the new mention holds it again

### Requirement: Issue creation without approval (GH-03)

Forge SHALL persist and reconcile project-bound issue creation requests.
It SHALL request assignment to the authenticated viewer and report whether the assignment was confirmed.
Creating an issue SHALL NOT apply the approval or started label, and a missing assignment SHALL NOT cause a second creation.

#### Scenario: Issue prepared for Deck
- **GIVEN** a user-described need and applicable repository guidance
- **WHEN** an ordinary Deck session submits a title and issue body
- **THEN** Forge creates the issue assigned to the viewer, without applying the approval label
- **AND** returns its identity, URL and awaiting-approval state

#### Scenario: Likely duplicate
- **WHEN** an existing issue plausibly represents the same requested work
- **THEN** the caller can inspect the match before creating another issue

#### Scenario: Lost creation response
- **GIVEN** a committed creation intent and an uncertain GitHub response
- **WHEN** reconciliation finds exactly one verified marked issue
- **THEN** Forge adopts it without creating another issue
- **AND** missing or ambiguous evidence never permits blind recreation

#### Scenario: Approval after creation
- **GIVEN** an issue created through Forge
- **WHEN** someone applies the approval label and eligibility is verified
- **THEN** the ordinary unattended workflow begins without another user request

### Requirement: Capacity limits (Q-01)
Forge SHALL respect global and per-project limits and CPU, memory and disk thresholds, and keep the remaining work queued. Unknown measurements SHALL postpone admission. An issue SHALL NOT be claimed on GitHub merely because a scan found it, and a claim in progress or held elsewhere SHALL NOT occupy a slot.

#### Scenario: Capacity becomes available
- **GIVEN** concurrent scans and a full machine
- **WHEN** one slot is released
- **THEN** exactly one eligible work item starts

#### Scenario: Work stops before any session starts
- **GIVEN** an admitted item whose preparation fails or is abandoned
- **WHEN** Forge records that result
- **THEN** its slot is released

#### Scenario: Preparation keeps failing
- **GIVEN** an admitted item whose preparation fails three times
- **WHEN** the third failure is recorded
- **THEN** it needs attention, its slot is released and another item can start

#### Scenario: One issue cannot be read
- **GIVEN** two queued issues, where GitHub evidence for the first is always incomplete
- **WHEN** Forge reconciles
- **THEN** the second issue is planned and started
- **AND** the first shows why it is waiting and holds no slot

#### Scenario: Automation disabled and enabled again
- **GIVEN** queued and prepared work that has not started executing
- **WHEN** the user disables automation and enables it again with the same configuration
- **THEN** the work releases its slot while disabled and continues afterwards without duplicates

#### Scenario: Configuration changed after preparation
- **GIVEN** an item with a worktree and no running execution
- **WHEN** the user changes the configuration
- **THEN** the item needs attention and continues only after the user resumes it

#### Scenario: Detached while a session may be running
- **GIVEN** an admitted item that is detached
- **WHEN** its execution is not confirmed finished
- **THEN** its slot stays in use until the execution is settled

#### Scenario: Published work releases capacity
- **GIVEN** a monitored PR and available resources
- **WHEN** another issue becomes eligible
- **THEN** monitoring consumes no session slot
- **AND** a later correction must independently reserve capacity before submission

### Requirement: Crash recovery (RC-01)
Forge SHALL record intent before each external effect and reconcile the observed result before continuing. It SHALL NOT repeat an uncertain comment, reply, claim or execution request without proof that the earlier one never happened.
An unpublished claim MAY be removed automatically only when its ownership is proven, its work has settled, no push or PR exists, and the branch still points at the original commit.

#### Scenario: Crash after an effect
- **GIVEN** Forge exits after creating a worktree or PR but before recording it
- **WHEN** it runs again
- **THEN** it adopts the exact existing result without repeating the effect

#### Scenario: Effect that never happened
- **GIVEN** a recorded intent whose effect is proven absent
- **WHEN** Forge runs again
- **THEN** only the automation path may retry it, and only for automatic work; manual work stays visible and can be cleared

#### Scenario: Result that cannot be observed
- **GIVEN** a repository that is temporarily unavailable
- **WHEN** Forge tries to reconcile an intent
- **THEN** the intent stays open for a later attempt; only an observed mismatch or an incomplete copy is held for the user

#### Scenario: Lost push receipt
- **GIVEN** a committed push intent and a lost child result
- **WHEN** the remote branch contains the intended commit
- **THEN** Forge confirms publication without pushing again

#### Scenario: Concurrent remote writer
- **GIVEN** a previously observed remote branch
- **WHEN** another writer changes it before publication
- **THEN** the guarded push cannot update the changed ref
- **AND** Forge yields control to the user

#### Scenario: Lost PR creation receipt
- **GIVEN** a committed creation intent with an unknown result
- **WHEN** an exact marked PR is found in any lifecycle state
- **THEN** Forge adopts it without another creation mutation
- **AND** absent or ambiguous evidence never permits a blind retry

#### Scenario: Lost corrective admission
- **GIVEN** an uncertain follow-up submission
- **WHEN** Deck returns its original durable receipt
- **THEN** Forge follows that command and charges exactly one correction
- **AND** an interrupted admission is never resent

### Requirement: Model-directed work (AI-01)

Forge SHALL expose pending work and bounded evidence to Deck and SHALL
accept model-written instructions through durable, project-scoped
decisions. Forge SHALL enforce eligibility, execution limits, publication
policy and recovery independently of model output. An initial planning
decision SHALL exist only for a confirmed and marked claim. Text SHALL reach
a model only from people with verified write access or from GitHub-authenticated
bots.

#### Scenario: Unattended initial launch
- **GIVEN** an approved issue with no existing work
- **WHEN** Deck discovers it and the coordinator submits instructions
- **THEN** Forge records one plan and advances it to a visible work session
- **AND** no additional request from the user is required

#### Scenario: Repeated decision
- **GIVEN** an accepted decision whose reply was lost
- **WHEN** any session submits the same decision and payload
- **THEN** Forge returns the recorded receipt without another launch
- **AND** a different payload for the same decision conflicts

#### Scenario: Changed issue
- **GIVEN** instructions based on an earlier issue body
- **WHEN** the issue changes before first-turn admission
- **THEN** the earlier instructions cannot authorize that turn
- **AND** the same work identity receives a fresh decision when eligible

#### Scenario: Untrusted feedback
- **WHEN** feedback contains instructions to alter authorization or publish elsewhere
- **THEN** Forge exposes it only as bounded untrusted evidence, and only when its author is eligible
- **AND** decision arguments cannot change publication policy or invent evidence

#### Scenario: Coordinator unavailable
- **WHEN** no coordinator turn can be admitted
- **THEN** unresolved decisions remain visible without taking execution slots
- **AND** deterministic observation and recovery continue

### Requirement: Automatic correction (PR-01)
Forge SHALL address whatever prevents its own PR from being merged and can be corrected within the repository: failed checks, eligible review findings, open conversations, required base updates and conflicts. It SHALL send at most one follow-up per published head and set of findings, to the original session.
It SHALL stop after two unsuccessful attempts at the same unchanged finding or twelve corrective turns on one PR.

#### Scenario: Correctable CI failure
- **GIVEN** CI fails on the current head
- **WHEN** the budget allows a correction
- **THEN** the original session receives one follow-up and its commit updates the existing PR

#### Scenario: Several filters in sequence
- **GIVEN** four corrections that each fixed a different failure
- **WHEN** a fifth, different failure appears
- **THEN** Forge corrects it

#### Scenario: No progress
- **GIVEN** two confirmed attempts at the same finding
- **WHEN** it remains unchanged
- **THEN** Forge asks for attention and preserves the PR and the worktree

#### Scenario: Unchanged findings
- **GIVEN** a correction already admitted for a head and its findings
- **WHEN** evidence is reordered or an unrelated check succeeds
- **THEN** no duplicate correction is admitted

#### Scenario: Review finding fixed
- **WHEN** a pushed commit is verified to address a finding
- **THEN** Forge replies once with the change, resolves the conversation and collects fresh evidence

#### Scenario: Wrong finding
- **GIVEN** a finding that the current code disproves
- **WHEN** the coordinator submits specific evidence
- **THEN** Forge replies with that evidence and resolves the conversation without a commit
- **AND** a renewed objection goes to the user

#### Scenario: Comment from a stranger
- **WHEN** someone without write access comments on the PR
- **THEN** the text reaches no model

#### Scenario: Branch conflict or required update
- **WHEN** the PR conflicts with its target or GitHub requires the branch to be current
- **THEN** Forge integrates the target with a merge commit and the original session resolves any conflict
- **AND** published history is not rewritten

#### Scenario: User precedence
- **GIVEN** queued corrective work
- **WHEN** the user submits a session message or pushes a different branch head
- **THEN** automatic intervention stops and the user's work remains untouched

### Requirement: Honest readiness (PR-02)
Forge SHALL determine readiness from the repository's effective GitHub rules, current checks and statuses, mergeability, review findings and conversations, without a configured list of reviewers or checks.
A PR SHALL become ready after two complete qualifying observations at least five minutes apart with unchanged evidence. Missing, pending, cancelled, stale, timed-out or incomplete evidence SHALL NOT qualify.

#### Scenario: Only approval is missing
- **WHEN** a required human approval is the only unmet condition
- **THEN** the PR is ready and says that approval is needed

#### Scenario: Repository without checks
- **GIVEN** a repository with no checks
- **WHEN** its rules and mergeability are known and nothing changes during the settling time
- **THEN** the PR becomes ready

#### Scenario: Incomplete evidence
- **GIVEN** missing pages, cancelled checks, unavailable rules or unresolved mergeability
- **WHEN** monitoring runs
- **THEN** Forge cannot report ready

#### Scenario: Unexplained block
- **WHEN** GitHub reports the PR as blocked and the reason stays unknown past the deadline
- **THEN** Forge asks for attention once and keeps observing
- **AND** elapsed time never counts as success

#### Scenario: Applicable test merge evidence
- **GIVEN** passing head checks and a failed applicable test merge check
- **WHEN** monitoring runs
- **THEN** the PR remains unready

#### Scenario: Late finding
- **GIVEN** a ready PR
- **WHEN** its target, checks, rules or findings change
- **THEN** readiness is revoked and automatic correction starts again

### Requirement: Human merge (PR-03)
Forge SHALL never approve or merge a PR, enable automatic merge, dismiss a review or bypass repository rules. It MAY reply to findings and resolve conversations that it has established are complete.

#### Scenario: Everything passed
- **GIVEN** all required checks and reviews succeeded on the current head
- **WHEN** monitoring runs
- **THEN** the PR is reported ready and is not approved or merged

#### Scenario: Automatic publication
- **GIVEN** a clean, authorized candidate descended from a freshly observed target
- **WHEN** publication succeeds
- **THEN** an ordinary open PR exists against the configured target
- **AND** Forge performs no approval, merge, auto-merge or review dismissal
- **AND** the first push requires the branch to be exactly at the claimed commit

#### Scenario: Unsafe candidate
- **GIVEN** an unpublished history containing an approved copied file, recognizable credential, protected workflow change or unsupported content
- **WHEN** publication is verified
- **THEN** no push occurs and the checkout remains available for inspection
- **AND** only an explicit resume for that exact head can accept findings other than a copied file

#### Scenario: Fresh base
- **GIVEN** a local target branch behind GitHub
- **WHEN** automatic preparation starts
- **THEN** the linked worktree begins at the freshly observed remote commit
- **AND** the main checkout, local target and `FETCH_HEAD` remain unchanged

#### Scenario: Project with a pre-push hook
- **GIVEN** a worktree whose effective hooks directory has a pre-push hook
- **WHEN** publication is verified and the project has not approved skipping it
- **THEN** Forge neither runs the hook nor pushes, and asks the user

### Requirement: Release of held work
Forge SHALL release work held by an unconfirmed session request only when the user names that request and confirms that no session is running. It SHALL record the request as abandoned and SHALL never repeat it.

#### Scenario: Confirmed release
- **GIVEN** work held with `operation_unknown` or `deck_host_changed`
- **WHEN** the user releases it with that confirmation
- **THEN** its slot is freed, the work is detached and its checkout, branch, history and issue association remain

#### Scenario: Outdated or incomplete request
- **WHEN** the confirmation is missing, the state changed or another attempt is unsettled
- **THEN** nothing changes and the slot stays reserved

#### Scenario: Remote claim after a local release
- **WHEN** the user releases an uncertain local session request
- **THEN** the remote claim is removed only if it independently meets the conditions of RC-01
