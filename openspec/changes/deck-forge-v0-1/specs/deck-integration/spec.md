# Deck integration

## ADDED Requirements

### Requirement: Versioned contract (FC-01)
Deck and Forge SHALL negotiate a protocol version before any other operation and close the channel on incompatible versions, malformed frames or an invalid capability.

#### Scenario: Incompatible version
- **GIVEN** a Deck and a Forge without a common protocol version
- **WHEN** the handshake runs
- **THEN** both report the incompatibility and no operation is executed

### Requirement: Uncertain admission (RC-02)
Forge SHALL recover an uncertain request through its original idempotency key.

#### Scenario: Response lost
- **GIVEN** Deck accepted a turn and the response was lost
- **WHEN** Forge restarts
- **THEN** the original receipt is recovered and no replacement turn is submitted

### Requirement: Session continuity (RC-03)
An interrupted turn SHALL never be resent automatically.

#### Scenario: Interrupted turn with a queued user message
- **GIVEN** an interrupted turn and a queued user message
- **WHEN** the process is proven stopped, with or without a host restart
- **THEN** Deck keeps the context and handles the queued message once, and Forge asks for attention

### Requirement: Scoped authority (SEC-01)
Deck SHALL validate the project, worktree, policy revision and capability of each request before launching a runner, and SHALL NOT share its administrator credential with Forge.

#### Scenario: Replaced worktree
- **GIVEN** a request for a foreign project, a replaced worktree or a stale policy
- **WHEN** a session is requested
- **THEN** Deck refuses before launching a runner

### Requirement: Isolated development (DEV-01)
Development SHALL use an override binary, isolated state and a sandbox repository without changing the production installation.

#### Scenario: Simulated run
- **GIVEN** `DECK_FORGE_BIN` and a separate `--state-dir`
- **WHEN** a full simulated cycle runs
- **THEN** production settings, sessions and real repositories are unchanged

### Requirement: Optional tool (UI-01)
Deck SHALL behave as before when Forge is absent, incompatible, disabled or crashed.

#### Scenario: Forge crashes
- **GIVEN** Forge exits unexpectedly
- **WHEN** the user creates an ordinary session
- **THEN** the session works and the tool shows its own error state
