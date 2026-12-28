# Automation

## ADDED Requirements

### Requirement: Authorized issues only (GH-01)
Forge SHALL admit an open issue only when the current management label was last applied by the repository owner or an allowed user, verified from complete event history.

#### Scenario: Label reapplied by another user
- **GIVEN** a label first applied by an allowed user, removed, then applied by an unauthorized user
- **WHEN** a scan runs
- **THEN** no worktree or session is created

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

### Requirement: Bounded model authority (AI-01)
Model output SHALL be validated against a strict schema and SHALL NOT supply commands, authorization or policy.

#### Scenario: Invalid analysis
- **GIVEN** a model returns invalid JSON, invented evidence IDs or a policy change
- **WHEN** the analysis is received
- **THEN** it is rejected before any external effect

#### Scenario: Model unavailable
- **GIVEN** the coordinator model cannot be reached
- **WHEN** Forge tries to plan a queued issue
- **THEN** the issue stays queued without taking a slot, and needs attention after three failures

#### Scenario: Issue edited after planning
- **GIVEN** a planned issue whose text changes before its first turn
- **WHEN** Forge is about to submit the turn
- **THEN** the old plan is not used

### Requirement: Automatic correction (PR-01)
Forge SHALL send at most one follow-up per distinct head and evidence, within the correction budget, to the original session.

#### Scenario: Correctable CI failure
- **GIVEN** CI fails on the current head and the correction needs no user decision
- **WHEN** the budget allows it
- **THEN** the original session receives one follow-up and tracking restarts on the new head

### Requirement: Honest readiness (PR-02)
Missing, pending, cancelled, stale or timed-out evidence SHALL NOT make a PR ready.

#### Scenario: Reviewer has not finished
- **GIVEN** an expected external reviewer has not finished
- **WHEN** monitoring times out
- **THEN** the PR stays pending and the user is notified

### Requirement: Human merge (PR-03)
Forge SHALL never approve or merge a PR.

#### Scenario: Everything passed
- **GIVEN** all required checks and reviews succeeded on the current head
- **WHEN** monitoring runs
- **THEN** the PR is reported ready and is not approved or merged
