# Tasks: deck-forge v0.1

Requirement IDs refer to `specs/`. A slice is done when its acceptance passes on Linux; macOS stays pending until a macOS CI runner exists.

## 0. Foundation

- [x] 0.1 Prove Blood 0.0.25 on Linux: processes, SQLite, JSON, signals, locks, test effects
- [x] 0.2 Bootstrap the pinned package with `--version` and `--help`

## deck-forge repository

- [x] 1. Mode 1 CLI: create, list, status, overlaps, conventions, cleanup plan and confirmed cleanup, minimal state (WT-01, WT-02, WT-04, WT-05, CV-01)
- [x] 2. Safe copying of approved ignored files (WT-03). Depends on 1
- [x] 3. Durable ledger: migrations, intents, crash recovery, queue, resource gates (Q-01, RC-01). Depends on 1
- [x] 4. Protocol v1 schemas, transcripts and stateful fake Deck (FC-01, RC-02, RC-03 simulated)
- [x] 5. GitHub eligibility and duplicate prevention (GH-01, GH-02). Depends on 3, 4
- [ ] 6. Visible-session workflow against the fake (AI-01). Depends on 2, 3, 4, 5
  - Limit repeated failed preparations, so one item cannot hold its slot forever
  - Settle automatic work and release its slot when its worktree is cleaned
  - Let the user admit an issue held only because a PR mentions it
- [ ] 7. PR publication, CI and reviewer follow-up (PR-01, PR-02, PR-03). Depends on 6
- [ ] 8. Two-platform release candidate and dry-run (DEV-01). Depends on 7 and a macOS runner

## Deck repository (blocked until the version containing PR #48 is released)

Use a new worktree from updated `main`, and revalidate the cited Deck source first.

- [ ] 9. Host-side profiles and private bridge. Depends on 4
- [ ] 10. Derived worktree sessions with restricted policy (SEC-01, RC-02, RC-03)
- [ ] 11. Tool-free coordinator model access (AI-01)
- [ ] 12. Experimental settings entry and scheduling (UI-01)
- [ ] 13. End-to-end acceptance in a sandbox repository
