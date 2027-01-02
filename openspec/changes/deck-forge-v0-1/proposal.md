# Proposal: deck-forge v0.1

Source of scope: [`definicion-producto-multiwork-blood-deck.md`](../../../definicion-producto-multiwork-blood-deck.md).

## Why

Running several Deck tasks at once in one checkout makes them collide. deck-forge gives each task or issue its own linked Git worktree and its own visible Deck session, and carries it to an open PR with CI and automatic reviews resolved, ready for a human to review.

## What changes

- **Mode 1:** a standalone CLI that creates, inspects and safely cleans up worktrees, warns about overlaps and resolves the project's Git conventions.
- **Mode 2:** optional per-project automation that takes approved issues assigned to the signed-in GitHub user through worktree, Deck session and PR, and resolves what the repository requires before a human reviews it.
- **Deck integration:** an optional tool marked `(Experimental)` in `Settings → Agents & tools`, called by Deck over private stdio.

## Out of scope

Auto-merge or approval, cloud services, runners other than Deck, its own API keys, its own GUI, Windows and deletion of remote branches that contain work. Computers coordinate only through the issue's branch and its `forge:started` label.

## Adopted decisions

| Topic | Decision |
|---|---|
| Language | `anomalyco/blood` pinned to 0.0.25. It is pre-alpha, so upgrades are deliberate changes with a full test run. |
| Process model | Deck starts bounded `deck-forge rpc` child processes and owns the timer. No daemon and no listening port. |
| Transport | Versioned newline-delimited JSON over inherited stdin/stdout. This avoids Blood's `http` package, which needs network, process and TLS grants. |
| GitHub and TLS | The user's `git` and `gh`. Blood's unaudited TLS is not used. |
| Storage | One Forge-owned SQLite file, `synchronous=FULL`. It starts in slice 1 with only the tables Mode 1 needs, so no later migration from another format is required. |
| SQLite package | `bsqlite` with caps `Clock, Fs, Stdio` is the version exercised on this machine. Another adapter needs the same durability evidence first. |
| Opening PRs | Every task or issue delivered through Deck ends with an open PR, as the definition requires. The standalone CLI only manages worktrees. |
| Copying `.env` and other ignored files | Off until the project lists the files. Unattended work needs a separate project-level consent, because agents and builds can read what is copied. |
| PR requirements | Read from the repository's GitHub rules, checks, reviews and conversations. There is no list of reviewers or checks to configure. Missing evidence keeps the PR pending. |
| Who works an issue | The signed-in GitHub user's Forge, when the issue is assigned to that user and has the approval label. |
| Development override | `DECK_FORGE_BIN`, replacing the example name `DECK_MULTIWORK_BIN` in the definition. |
| Platform names | Release assets use Deck's keys `linux-x64` and `darwin-arm64`. Blood's own target name is `macos-arm64`. |

## Known limits

- macOS binaries could not be linked from Linux. GitHub macOS runners proved unreliable, so CI covers only Linux and macOS is tested and packed on a local Apple silicon Mac.
- Prompt injection and disclosure of copied secrets can be reduced but not eliminated.
- Deck changes wait until the version containing PR #48 is released.
