# Tasks: deck-forge v0.1

Requirement IDs refer to `specs/`. A slice is done when its acceptance passes on Linux; macOS is checked from an Apple silicon Mac when one is available and never blocks a slice.

## 0. Foundation

- [x] 0.1 Prove Blood 0.0.25 on Linux: processes, SQLite, JSON, signals, locks, test effects
- [x] 0.2 Bootstrap the pinned package with `--version` and `--help`

## deck-forge repository

- [x] 1. Mode 1 CLI: create, list, status, overlaps, conventions, cleanup plan and confirmed cleanup, minimal state (WT-01, WT-02, WT-04, WT-05, CV-01)
- [x] 2. Safe copying of approved ignored files (WT-03). Depends on 1
- [x] 3. Durable ledger: migrations, intents, crash recovery, queue, resource gates (Q-01, RC-01). Depends on 1
- [x] 4. Protocol v1 schemas, transcripts and stateful fake Deck (FC-01, RC-02, RC-03 simulated)
- [x] 5. GitHub eligibility and duplicate prevention (GH-01, GH-02). Depends on 3, 4
- [x] 6. Visible-session workflow against the fake (AI-01). Depends on 2, 3, 4, 5
- [x] 7a. Publication up to an observable PR: fresh base, commit ownership, pre-push verification, push, PR creation, lifecycle and cleanup (PR-03, RC-01). Depends on 6
- [x] 7b. Evidence, correction and readiness (PR-01, PR-02). Depends on 7a
- [x] 7c. Contract corrections required by Deck: `design.md` section 14. Depends on 7b
- [x] 7d. Tasks entered by hand in Deck follow the same path to an open PR. Depends on 7c
- [x] 7e. Explicit release of work held by an unconfirmed session request: `design.md` section 14. Depends on 7c
- [x] 8. Two-platform release candidate and offline previews (DEV-01): `design.md` section 15. Depends on 7c. The draft-release job runs only on a version tag and has not run yet
- [x] 8A. Replace model.analyze with durable planning and feedback decisions, queue projections and bounded context. Update the protocol, fixtures, recovery and workflow tests (AI-01, PR-01, FC-01). Depends on 8
- [x] 8B. Create well-formed GitHub issues without approval, detect likely duplicates and reconcile uncertain creation. Refresh release candidates (GH-03, RC-01). Depends on 8A
- [x] 8C. Let Deck explicitly rebind saved project settings after its host identity changes, leaving automation off and earlier sessions held (RC-01, FC-01). Depends on 8B

### Protocol 2: assigned issues and PR blockers

See `assigned-issues-and-blockers.md`, section 16, for files, tests and order.

- [x] 9F.1. Protocol 2 and the migration after schema 8, in both repositories
- [x] 9F.2. Eligibility by assignment and approval label (GH-01)
- [x] 9F.3. Exclusive claim and `forge:started` (GH-02, RC-01)
- [x] 9F.4. Issues created with the viewer assigned (GH-03)
- [x] 9F.5. Complete validation evidence from GitHub (PR-02)
- [x] 9F.6. Publication over the claim, and claim release (PR-03, RC-01)
- [x] 9F.6b. Restart a released issue after fresh approval or assignment (GH-02)
- [x] 9F.7. Findings from eligible authors with one disposition each (AI-01, PR-01)
- [x] 9F.8. Readiness without reviewer or check lists (PR-02)
- [x] 9F.9. Replies and resolved conversations (PR-01)
- [ ] 9F.10. Correction budget based on progress (PR-01)
- [ ] 9F.11. Base integration and conflicts (PR-01)
- [ ] 9F.12. Status and messages in Deck
- [ ] 9F.13. Full verification, including the disposable repository

## Deck repository

Deck v2.6.0 contains PR #48 and was revalidated at `e4fb93b2`. The detailed plan is `openspec/changes/deck-forge-integration/` on Deck's `feat/forge-integration` branch, which splits these items into separate PRs.

- [ ] 9. Host profiles and authenticated private bridge
- [ ] 10. Visible ordinary worktree sessions, recoverable admission and user precedence
- [ ] 11. Ordinary coordinator session and project-scoped Forge tools, including issue creation
- [ ] 12. Experimental settings, installation, project instructions, autonomous scheduling and visible status
- [ ] 13. End-to-end unattended issue-to-PR acceptance in separate development state
