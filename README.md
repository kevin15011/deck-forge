# deck-forge

Manage local Git worktrees without Deck or GitHub. Each task starts on a new
branch at a pinned commit. Forge leaves the main checkout alone and keeps
branches after cleanup. Ignored-file copying is opt-in.
For the private Deck child, launch arguments, operation support and crash
recovery rules, see [protocol v2](protocol-v2.md).

## Manual tasks in Deck

Use `work.create` with `openPr: false` for a local worktree only.

To request a PR, save the project configuration with `manualPublication: true`
after the user approves branch creation, publication and corrections
with the selected profile. This setting defaults to false. Send `work.create`
with `openPr: true`, a title, task, unique key and `dryRun: false`. The receipt
contains the queued work ID. Retry a lost reply with the same key and arguments.

To preview either PR creation or reconciliation, set `dryRun: true` on
both the work channel and the request. For a fresh key, `openPr: true`
checks local consent and configuration and returns `state: preview`.
Reconciliation reports the next step or wait per unfinished item and
`remote_not_refreshed`. Neither preview changes state, contacts a peer,
or grants permission. Manual and scheduled issue scans still read GitHub.

Schedule `run` with trigger `reconcile` even when issue scanning is off. The
task shares the issue queue, execution limits and checks. Its PR carries the
Forge marker without an issue link. To withdraw permission, save the settings
with `manualPublication: false`. Forge keeps observing outstanding operations
and stops starting new effects for these tasks.

## GitHub issue queue

The private RPC child can create, preview and queue issues on GitHub.com. Give the
launcher a trusted PATH containing the user's authenticated `gh` and its
normal home or credential configuration. Manual worktrees need neither. Cleanup of a published worktree rechecks GitHub.

An ordinary Deck session can [create an issue](protocol-v2.md#creating-an-issue)
with `issue.create` once the project's GitHub settings are saved, even with
automation off. Inspect possible duplicates first. If the reply is lost,
retry with the same request ID, title and body. Forge adds a hidden recovery
marker and requests assignment to the signed-in GitHub account. If
`assignedToViewer` is false, check the existing issue and assign it to yourself.
Apply the approval label when the issue is ready.

Start with `config.get`, save the approved repository, label and
project settings with `config.set`, then preview `run` on a dry-run channel.
Automation starts disabled. Enabling with `enabled.set` verifies the IDs.
Every configuration replacement turns automation off again.

Manual and scheduled runs report a decision per issue and share one durable
queue. Deck schedules separate `reconcile` runs with fresh keys. Each call
observes existing sessions, advances reserved work, selects planned work and
offers a decision for an eligible queued item. Forge never calls a model.
Deck checks `work.list` for a changed pending fingerprint. A visible Deck
session reads `work.context` and submits `work.decide`. A single `start`
stores instructions and acceptance criteria for an issue or manual PR task.
Reconciliation creates the worktree and session, sends the first turn and
publishes verified changes without asking the user to confirm each step.
Pending decisions consume no execution slots. After a lost reply, retry the
same decision ID and arguments to recover the receipt.
Follow `nextWakeAt` until work settles. Only automation `copyPaths` authorizes
unattended copying.

After a Deck store replacement, `config.get` can report `UNAUTHORIZED` with
message `deck_host_changed`. Use [`host.rebind`](protocol-v2.md#rebinding-a-changed-host)
to recover the saved settings. Scans and manual publication stay off until
settings are saved or scanning is enabled again. Existing sessions remain
on the old host.

If Deck changes operation stores or cannot establish what happened to a
session request, Forge holds the work in attention with `deck_host_changed`
or `operation_unknown`. Inspect the session in Deck before intervening.
Forge keeps the slot reserved and does not repeat the request.

Only after you verify that no session is still running, use protocol v2
`work.inspect` to read `heldRequest`. Send [`work.release`](protocol-v2.md#releasing-held-work)
with its operation key and revision, the project and work IDs, a fresh key,
`expectedState: "attention"` and `noSessionRunning: true`. This works even
with scanning disabled. Forge abandons the request locally and frees the
slot. It cannot stop a session for you. The detached work keeps its branch,
checkout, history and issue association. Use ordinary cleanup separately.

**Enabling automation authorizes Forge to create and update its own GitHub
branches, open pull requests and request corrections with the selected
profile.** Schema 9 preserves settings and existing work while retiring
approver, reviewer and check lists. Protocol 2 requires both peers to update.

Discovery queues local candidates. Before planning, Forge reserves
`deck/issue-N-forge` at the target commit and confirms `forge:started`.
Publication requires that exact reservation. A human push blocks publication.
If authorization changes, Forge observes any admitted command until it stops,
preserves local work and releases only a verified unused reservation.
`claim_release_pending` means cleanup still needs confirmation.

To restart unpublished work after a confirmed release, reapply the approval
label or assign the issue to yourself again. The next scan creates a separate
work item. Forge keeps the earlier session, local branch and checkout.
Unchanged approval and assignment leave the issue stopped.

If the original computer is no longer working on the issue, remove approval
first. Keep an existing PR and its branch. Without a PR, rename the branch
to a recovery name to preserve any commits. Remove `forge:started` if present,
then assign and approve again.

`validation_pending` holds PR readiness and feedback until validation
and author permissions can be verified.

Deck can request a `fix`, `wait` for changed findings or `ask_user` for
attention. Forge screens feedback before shortening long excerpts.
A `no_fix` decision cannot clear failed checks, incomplete evidence or
human objections. A branch behind its target stays pending.

Corrections use the original session and update the existing PR. Forge posts
evidence-backed explanations publicly, verifies replies before resolving
conversations and requests another review when appropriate. It can retry
failed jobs once for an identified infrastructure failure. A renewed objection,
user intervention or an uncertain reply needs human attention. See
[public feedback and recovery](protocol-v2.md#public-feedback-and-recovery). A ready PR still needs human review and merging. Forge keeps
polling and revokes readiness when evidence stops satisfying policy.

For automatic work, use a complete clone with one matching origin. Forge
compares GitHub and Git observations, fetches the remote target without
updating local branches, tracking refs or FETCH_HEAD, and pins the checkout
and visible Deck session to that commit. Network Git uses GitHub.com HTTPS
and a fixed gh credential helper from /usr/bin, /opt/homebrew/bin or
/usr/local/bin. The repository URL never supplies a command or destination. Attention with
`unsafe_transport` means the clone is shallow or its local Git configuration
redirects or filters content, for example through `url.*`, `http.*`,
`credential.*`, `filter.*`, `include.*`, `extensions.*` or a second origin.
Move those settings out of the repository and resume.

The agent implements, validates and commits explicit task paths. Forge checks
the full unpublished history, including intermediate files and commit
messages. Its local credential patterns catch some accidental disclosures.
They cannot detect arbitrary secrets. Review findings in `work.inspect`.
Forge never runs project hooks. A local, global or system pre-push hook
blocks automatic publication unless the project explicitly approves
`skipPushHooks` and relies on CI. For manual work, you can also push
the exact inspected commit yourself.

Use `issue.approve` to review incidental mentions. For `work.resume`, use
the current configuration revision and the inspected observation digest
for changed work. An interrupted turn requires a new message in Deck.
Disabling pauses new effects while outstanding attempts and sessions settle.
Open PRs consume no execution slots. Edits to an associated PR and changes
to its branch stay visible without authorizing further pushes. Cleanup reads
the PR when planning and again before removal, including for detached work.
Only a closed or merged PR permits removal. Forge retains the local branch
and issue association.

## Build and test

Use Blood 0.0.25 (tested with store vintage `e480e909`), Clang 18 on Linux or Xcode Clang on macOS, and system
Git with `check-attr --source` (tested with 2.43.0 on Linux). The lockfile pins bsqlite 0.1.0 from the
same Blood release. Make Blood and Clang available on PATH, then run

```sh
blood pkg fetch
blood check
blood lint
./tests/run
```

The test command builds a release binary, runs Blood tests and uses
Python 3 with SQLite for temporary Git repositories and crash tests.
The crash probe builds a temporary copy whose Git wrapper kills only the
probe at selected recovery boundaries. The instrumented build routes network Git to a temporary bare repository and uses fake GitHub and Deck peers.

### Apple silicon Mac

Install Xcode Command Line Tools with `xcode-select --install` if needed.
Use Python 3 with SQLite and a system Git supporting `check-attr --source`.
From the checkout, install the pinned Blood toolchain for this shell.
Keep the extracted notices alongside the compiler.

```sh
xcrun --find clang
python3 -c 'import sqlite3'
/usr/bin/git check-attr --source=HEAD -a -- README.md
tools=$(mktemp -d)
archive=blood-0.0.25-macos-arm64.tar.gz
(
  set -e
  cd "$tools"
  curl -fsSLO "https://github.com/anomalyco/blood/releases/download/v0.0.25/$archive"
  echo "d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566  $archive" | shasum -a 256 -c -
  tar -xzf "$archive"
) && export PATH="$tools:$PATH"
```

To run only the suite without accessing a release, run

```sh
blood pkg fetch
./tests/run
```

## Release candidates

GitHub Actions runs on Ubuntu 24.04 for PRs, main and version tags.
A matching `v<version>` tag prepares a draft with the tested Linux archive,
`manifest.json` and `SHA256SUMS`. A person publishes it. macOS is optional.

On an Apple silicon Mac with the tools above, install GitHub CLI (`gh`),
authenticate with release write access, and use a clean checkout of the
existing tag. For example, for v0.1.0 run

```sh
gh auth status
git fetch origin tag v0.1.0
git switch --detach v0.1.0
python3 scripts/release_macos.py v0.1.0 --dry-run
python3 scripts/release_macos.py v0.1.0
```

Both commands fetch dependencies, check, lint, run the suite and verify
the candidate against the draft or published release. Only the second
uploads. Run one publisher at a time. After interruption rerun the same
command. Leave any temporary `forge-linux-manifest.json` in place for
recovery. Different existing Mac bytes stop publication. The command
leaves Linux, tags, publication state and latest selection unchanged.

To assemble locally after `./tests/run`, run
`python3 scripts/candidate.py pack ./deck-forge linux-x64 parts` on Linux.
Optionally add the pair packed with `darwin-arm64` on the Mac at the same
commit, then run `python3 scripts/candidate.py combine parts`. The manifest records sizes,
digests, Linux library and symbol requirements and the macOS deployment
target from the binaries. These are observations, not compatibility tests.
The Linux build made on Ubuntu 24.04 needs glibc 2.38 or newer, so it does not
start on Ubuntu 22.04 or Debian 12.

From the candidate directory, run `shasum -a 256 -c SHA256SUMS`. This detects
damage. Anyone replacing the archive could also replace its checksum.
Deck must pin each approved size and digest independently in its signed
release.

deck-forge is under the [MIT license](LICENSE), which the archive includes. It
also carries Blood 0.0.25's MIT license, third-party notices and Unicode
license under `notices/blood/`. These apply to upstream code.
`package.lock` pins [bsqlite](https://github.com/anomalyco/blood/tree/427981f4d5a53da52eaa1f70b75170bd23c2de46/pkg/bsqlite),
a pure Blood implementation of the SQLite format. On Linux, `nm` on a
`--release --symbols` build shows Blood runtime, bsqlite and
`std.text.push_f64` (see Żmij and Dragonbox in Blood's notices).
`readelf -d` shows libc and libm with no libsqlite3 dependency.
The full upstream notice bundle also covers unused toolchain components.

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
absent. It holds `forge.db` (SQLite schema 8, WAL, FULL), a writer lock and
`worktrees/PROJECT_ID/WORK_ID`. After an interruption, the next normal run
checks the Git registration and recorded identities. The first create, cleanup or
automation write upgrades schemas 1 through 7 in transactional steps. Read commands and dry
runs leave the schema unchanged. Worktree commands never retry a previous
creation. A temporary Git or filesystem error leaves the intent open for
another observation. An interrupted copy requires inspection. A persistent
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
Conflicting PR bodies require a repository decision. Only the local file controls target,
protection and copy approvals. Creation substitutes literal `{id}` and
`{slug}` in branch names. Commit and PR formats are reported for later use.
Scoped AGENTS and contribution files are listed as guidance. No prose or
template code runs.

## Copying ignored files

Agents, builds and commands in the new checkout can read every copied file.
To opt in, edit the local JSON file named by `conventions` in the private
state directory. Keep it separate from repository files and hard links.

```json
{
  "copy_ignored": [".env", "config/local.env"],
  "allow_unattended_copy": false
}
```

Both settings appear in `conventions`. The list defaults to empty. The
separate consent defaults to false and is reserved for future unattended
work. It cannot enable copying by itself. Manual creates use the list.
Repository templates cannot grant either permission.

Use up to 32 exact project-relative paths, each at most 64 components deep.
Use printable ASCII with exact case, no globs, braces, backslashes, colons,
trailing spaces or trailing dots. Git metadata and control files
(`.git`, `.gitignore`, `.gitattributes`, `.gitmodules`) are reserved at any
depth. Case variants and duplicate approvals are refused. Each source must
be a regular, single-link file of at most 1 MiB in the primary checkout.
Missing files fail the whole request so a typo cannot silently leave a
checkout without required configuration. A create with `--dry-run` shows
`copy_ignored` and checks metadata without reading approved contents.

Both checkouts must ignore each file and neither may track it. Forge
checks the pinned tree for conflicts before creation. To predict Git's
ignore decision, it requires matching UTF-8 `.gitignore` files along the
path (up to 64 KiB each) and refuses a configured `core.excludesFile`.
Shared `.git/info/exclude` rules work. Forge verifies the actual checkout
again before copying. It opens each path component relative to a directory
descriptor without following links, creates missing parents with mode 0700
and creates each file exclusively with mode 0600. It records approved paths
and completion in SQLite, without file contents or content digests.

Stop other writers during creation. Git checks and filesystem operations
are separate. Concurrent renames, changes to ignore rules or index updates
can invalidate the checks, even with open descriptors. Later changes to
ignore rules or forced staging can expose copied files. macOS filesystem
case folding and descriptor behavior remain unverified.

If preparation stops, use `worktree list` and inspect any `incomplete`
checkout for partial files. Forge never resumes copying. Use the usual
cleanup plan and confirmation, including the discard token for ignored
files, then create a fresh worktree with a new branch.

## Git environment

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
