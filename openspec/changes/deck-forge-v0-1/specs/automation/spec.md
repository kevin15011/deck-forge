# Automation

## ADDED Requirements

### Requirement: Authorized issues only (GH-01)
Forge SHALL admit an open issue only when the current management label was last applied by the repository owner or an allowed user, verified from complete event history.

#### Scenario: Label reapplied by another user
- **GIVEN** a label first applied by an allowed user, removed, then applied by an unauthorized user
- **WHEN** a scan runs
- **THEN** no worktree or session is created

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

### Requirement: No duplicate work (GH-02)
Scheduled and manual scans SHALL share one ledger and admit each issue at most once. An existing worktree, session, processed record or associated PR in any state SHALL prevent admission.

#### Scenario: Overlapping scans
- **GIVEN** an issue linked to an open, closed or merged PR
- **WHEN** manual and scheduled scans overlap
- **THEN** no work is admitted for it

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
Creating an issue SHALL NOT approve it for automated work.

#### Scenario: Issue prepared for Deck
- **GIVEN** a user-described need and applicable repository guidance
- **WHEN** an ordinary Deck session submits a title and issue body
- **THEN** Forge creates the issue without applying the management label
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
- **WHEN** the user applies the configured label and eligibility is verified
- **THEN** the ordinary unattended workflow begins without another user request

### Requirement: Capacity limits (Q-01)
Forge SHALL respect global and per-project limits and CPU, memory and disk thresholds, and keep the remaining work queued. Unknown measurements SHALL postpone admission.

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
Forge SHALL record intent before each external effect and reconcile the observed result before continuing.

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
policy and recovery independently of model output.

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
- **THEN** Forge exposes it only as bounded untrusted evidence
- **AND** decision arguments cannot change publication policy or invent evidence

#### Scenario: Coordinator unavailable
- **WHEN** no coordinator turn can be admitted
- **THEN** unresolved decisions remain visible without taking execution slots
- **AND** deterministic observation and recovery continue

### Requirement: Automatic correction (PR-01)
Forge SHALL send at most one follow-up per distinct head and evidence, within the correction budget, to the original session.

#### Scenario: Correctable CI failure
- **GIVEN** CI fails on the current head and the correction needs no user decision
- **WHEN** the budget allows it
- **THEN** the original session receives one follow-up and tracking restarts on the new head

#### Scenario: Current actionable finding
- **GIVEN** complete current-head CI or configured bot evidence and a validated corrective decision
- **WHEN** authorization, session precedence, resources and budgets permit
- **THEN** exactly one follow-up is admitted in the original session
- **AND** its new commit updates the existing PR

#### Scenario: Unchanged findings
- **GIVEN** a correction already admitted for a head and actionable-evidence fingerprint
- **WHEN** evidence is reordered or an unrelated successful check finishes
- **THEN** no duplicate correction is admitted

#### Scenario: Repeated failure class
- **GIVEN** two consecutive corrections for the same normalized failure class
- **WHEN** that failure recurs
- **THEN** Forge requests attention without admitting a third correction for that class

#### Scenario: User precedence
- **GIVEN** queued corrective work
- **WHEN** the user submits a session message or pushes a different branch head
- **THEN** automatic intervention stops and the user's work remains untouched

### Requirement: Honest readiness (PR-02)
Missing, pending, cancelled, stale or timed-out evidence SHALL NOT make a PR ready.

#### Scenario: Reviewer has not finished
- **GIVEN** an expected external reviewer has not finished
- **WHEN** monitoring times out
- **THEN** the PR stays pending and the user is notified

#### Scenario: Check-free project
- **GIVEN** a project with no discovered checks or configured reviewers
- **WHEN** the explicit check-free policy is absent
- **THEN** the PR remains pending
- **AND** an explicitly permitted check-free project requires two consistent observations before readiness

#### Scenario: Incomplete evidence
- **GIVEN** missing pages, cancelled checks, an unavailable required-check policy or an unresolved mergeability result
- **WHEN** monitoring runs
- **THEN** Forge cannot report ready

#### Scenario: Applicable test merge evidence
- **GIVEN** passing head checks and a failed applicable test merge check
- **WHEN** monitoring runs
- **THEN** the PR remains unready

#### Scenario: Reviewer timeout
- **GIVEN** an expected bot has not completed on the current head
- **WHEN** its configured deadline passes
- **THEN** Forge notifies once for that head and continues monitoring
- **AND** elapsed time never establishes completion

#### Scenario: Readiness revoked
- **GIVEN** a previously ready PR
- **WHEN** its target, validation evidence or actionable feedback changes
- **THEN** readiness is revoked until fresh evidence satisfies every condition

### Requirement: Human merge (PR-03)
Forge SHALL never approve or merge a PR.

#### Scenario: Everything passed
- **GIVEN** all required checks and reviews succeeded on the current head
- **WHEN** monitoring runs
- **THEN** the PR is reported ready and is not approved or merged

#### Scenario: Automatic publication
- **GIVEN** a clean, authorized candidate descended from a freshly observed target
- **WHEN** publication succeeds
- **THEN** an ordinary open PR exists against the configured target
- **AND** Forge performs no approval, merge, auto-merge, review dismissal or thread-resolution operation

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
