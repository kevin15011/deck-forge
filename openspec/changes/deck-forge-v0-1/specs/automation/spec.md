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

### Requirement: Capacity limits (Q-01)
Forge SHALL respect global and per-project limits and CPU, memory and disk thresholds, and keep the remaining work queued. Unknown measurements SHALL postpone admission.

#### Scenario: Capacity becomes available
- **GIVEN** concurrent scans and a full machine
- **WHEN** one slot is released
- **THEN** exactly one eligible work item starts

### Requirement: Crash recovery (RC-01)
Forge SHALL record intent before each external effect and reconcile the observed result before continuing.

#### Scenario: Crash after an effect
- **GIVEN** Forge exits after creating a worktree or PR but before recording it
- **WHEN** it runs again
- **THEN** it adopts the exact existing result without repeating the effect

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
