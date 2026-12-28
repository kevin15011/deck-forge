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
