# deck-forge

Manage local Git worktrees without Deck or GitHub. Each task starts on a new
branch at a pinned commit. Forge leaves the main checkout alone and keeps
branches after cleanup. It does not copy ignored files.

## Build and test

Use Blood 0.0.25 (tested with store vintage `e480e909`), Clang 18 and system
Git with `check-attr --source` (tested with 2.43.0 on Linux). The lockfile pins bsqlite 0.1.0 from the
same Blood release. Make Blood and Clang available on PATH, then run

```sh
blood pkg fetch
blood check
blood lint
blood build -o deck-forge
./tests/run
```

The test command builds a development binary, runs Blood tests and uses
Python 3 with SQLite for temporary Git repositories and crash tests.
The crash probe builds a temporary copy whose Git wrapper kills only the
probe after a successful add or remove. macOS remains unverified.

## Commands

```sh
./deck-forge worktree create --project "$PWD" --task "Review parser"
./deck-forge worktree list --project "$PWD"
./deck-forge worktree status WORK_ID
./deck-forge worktree overlaps --project "$PWD"
./deck-forge conventions --project "$PWD"
./deck-forge worktree cleanup WORK_ID --plan
./deck-forge worktree cleanup WORK_ID --confirm PLAN_ID
```

Create also accepts `--branch NAME` and `--target REF`. The target defaults
to the project setting, then main, master or the primary checkout branch.
Use an explicit ref for a detached primary without those branches.
Main, master, the primary and origin default branches, the target, configured
protected branches and existing local branches are reserved.

Use `--json` for compact output and structured errors, `--dry-run` for a
read-only preview, and `--help` or `--version` for program information.
Exit codes are 0 for success, 2 for usage, 3 for refusals including Git
errors, and 4 for filesystem, process or database errors.

Status includes porcelain v2 records with staged and unstaged changes, plus
untracked paths, ahead/behind counts, registration warnings and locks.
Session and PR fields are null in standalone mode. Overlaps include both
ends of renames and compare committed changes since the merge base.
`overlaps` returns an object with two arrays, for example

```json
{"overlaps":[{"path":"a","ids":["x","y"]}],"unavailable":[{"id":"z","state":"missing"}]}
```

A nonempty `unavailable` means the result is partial, even on exit 0.
Each entry identifies a skipped worktree and its state. `unreadable` means
a status or diff operation failed.

Review the plan's `work.changes`, `ignored` paths and `unmerged` commit IDs.
If `discard` is nonempty, also pass `--discard LOSS_ID` with that value.
Forge streams tracked and non-ignored untracked files and the Git index
through a bounded buffer. For ignored regular files it compares type,
mode, inode, size, mtime and ctime in nanoseconds. An edit preserving all
those values can go undetected, for example on a filesystem with coarse
timestamps. Unmerged commits stay on the branch. Plans expire after five
minutes and a new plan replaces the old one. Stop other writers during
cleanup. Git cannot atomically compare and remove a live checkout.
Locked worktrees, submodules, nested repositories, in-progress merges,
hidden index flags, special files or nesting above
128 levels can block cleanup. Move valuable data out before trying again.

## State and conventions

Use `--state-dir /absolute/private/path` or the default
`${XDG_STATE_HOME:-~/.local/state}/deck2/deck-forge`. Use a physical path
outside the repository, owned by you with mode 0700. Forge creates it if
absent. It holds `forge.db` (SQLite schema 1, WAL, FULL), a writer lock and
`worktrees/PROJECT_ID/WORK_ID`. After an interruption, the next normal run
checks the Git registration and recorded identities. A persistent
`creating`, `removing` or `identity-mismatch` state requires inspection with
`git worktree list --porcelain`. Forge never automatically prunes or retries
an uncertain removal. Forge verifies paths, inodes, Git backlinks and the
work ID in the registration name. Device numbers can change on remount.
Pre-release records using device numbers have no migration.

After checking that no Git process is still working, run the usual cleanup
plan and confirmation for an interrupted creation with no directory,
registration or branch. This clears only the intent. For a missing directory
with its exact registration still present, review `warning` and the staged
paths in `work.changes`. The separate discard token authorizes removal of
that registration and its index. A moved checkout keeps its files but loses
its Git link. Recover it before confirming if needed. The branch remains.
Conflicting evidence blocks cleanup.

Run `conventions` and save a JSON object at the reported `settings` path.
All fields are optional. Use exact branch names in `protected`.

```json
{
  "target": "main",
  "protected": ["release"],
  "branch": "deck/task-{id}-{slug}",
  "commit": "feat: {task}",
  "pr_title": "{task}",
  "pr_body": "## Summary\n\n{task}"
}
```

Each template has an independent value and source. Tracked
`.deck-forge.json` template fields and standard PR templates at the target
revision take priority over local settings, then English defaults apply.
Conflicting PR bodies require a repository decision. Only the local file
controls target and protection. Creation substitutes literal `{id}` and
`{slug}` in branch names. Commit and PR formats are reported for later use.
Scoped AGENTS and contribution files are listed as guidance. No prose or
template code runs.

Forge calls `/usr/bin/git` with an isolated environment, no system/global
Git configuration, no hooks, no fsmonitor, no transport and no external
diff helpers. Use trusted local repositories. Configured clean/smudge/process
filters, conditional includes, per-worktree configuration and partial clones
are refused. Git LFS and other checkout filters are unsupported. Creation
checks the pinned revision's attributes, including nested rules and
`info/attributes`, without running drivers. The user's global ignore file
is not applied, so paths ignored only there appear as changes.

Worktree add and remove have a ten-minute deadline. Other Git calls have
30 seconds. Capture is limited to 16 MiB per call. Use UTF-8 paths and
templates up to 64 KiB.
