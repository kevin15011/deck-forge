# Worktrees

## ADDED Requirements

### Requirement: Isolated creation (WT-01)
Forge SHALL create each task in a new standard linked worktree on a new, unique, nonprotected branch from the configured target commit, without changing the main checkout.

#### Scenario: Task created
- **GIVEN** a repository with uncommitted changes in its main checkout
- **WHEN** a task is created
- **THEN** a linked worktree exists outside the main checkout, on a new branch at the target commit
- **AND** the main checkout's branch, index and files are unchanged

#### Scenario: Protected or existing branch requested
- **GIVEN** a branch name equal to the target, the default branch, another protected branch or any existing branch
- **WHEN** a task is created with it
- **THEN** Forge refuses and leaves no worktree or branch behind

#### Scenario: Checkout filters at the target
- **GIVEN** a target revision where any file uses a Git filter such as LFS
- **WHEN** a task is created
- **THEN** Forge refuses before changing anything, because it does not run filters

### Requirement: Overlap detection (WT-02)
Forge SHALL report paths changed by more than one active worktree, covering committed, staged, unstaged, untracked and renamed files.

#### Scenario: Two worktrees touch one path
- **GIVEN** two active worktrees that change the same path, one of them through a rename
- **WHEN** overlaps are requested
- **THEN** both work items and the shared path are reported

#### Scenario: Unreadable worktree
- **GIVEN** a managed worktree that is missing or cannot be read
- **WHEN** overlaps are requested
- **THEN** overlaps among the others are reported and the unreadable one is listed with its state

### Requirement: Approved ignored files (WT-03)
Forge SHALL copy only ordinary Git-ignored files that the user explicitly approved in the local project settings, and SHALL NOT follow links, overwrite files or print their contents. Repository files SHALL NOT be able to grant approval. Unattended work SHALL need a separate consent.

#### Scenario: Approved file
- **GIVEN** an approved file that both checkouts ignore
- **WHEN** a task is created
- **THEN** the file is copied with mode 0600 and Git does not list it as untracked

#### Scenario: One invalid approval
- **GIVEN** a list where any path is missing, a link, tracked, outside the project or not verifiably ignored in both checkouts
- **WHEN** a task is created
- **THEN** the whole request is refused before any branch or worktree is created

#### Scenario: Interrupted copy
- **GIVEN** a worktree whose copying did not finish
- **WHEN** Forge runs again
- **THEN** it reports the worktree as incomplete, does not resume copying and lets the user clear it through cleanup

### Requirement: Safe cleanup (WT-04)
Forge SHALL remove a worktree only from an unexpired plan whose observed state still matches. Losing uncommitted, untracked or unmerged work SHALL require a separate explicit confirmation that names what will be lost. Forge SHALL keep the branch after cleanup.

Git cannot compare and remove a worktree atomically, so other writers must be stopped during cleanup.

#### Scenario: Dirty worktree
- **GIVEN** a worktree with uncommitted or untracked files, or a branch with unmerged commits
- **WHEN** cleanup runs without that confirmation
- **THEN** it is refused and all work remains

#### Scenario: State changed after planning
- **GIVEN** a cleanup plan
- **WHEN** the worktree changes before the plan is confirmed
- **THEN** the plan is rejected and nothing is removed

#### Scenario: Directory already gone
- **GIVEN** a missing worktree whose exact Git registration remains
- **WHEN** cleanup is planned and confirmed with its discard token
- **THEN** only that registration is removed, and the branch and any moved files remain

#### Scenario: Creation never happened
- **GIVEN** a creation intent with no directory, registration or branch
- **WHEN** cleanup is planned and confirmed
- **THEN** only the intent is cleared, and never automatically

### Requirement: Visible status (WT-05)
Forge SHALL list managed worktrees with branch, clean or changed state, commits ahead and behind the target, and the Deck session and PR when they exist.

#### Scenario: Worktree removed outside Forge
- **GIVEN** a managed worktree deleted by hand
- **WHEN** status is requested
- **THEN** it is reported as missing and unrelated Git worktrees are not modified

### Requirement: Convention priority (CV-01)
Forge SHALL resolve each convention field independently: repository rules first, then project settings, then English Conventional Commits and default templates, and SHALL report the source of each value.

#### Scenario: Sources disagree
- **GIVEN** a repository PR template and a different project template
- **WHEN** conventions are resolved
- **THEN** the repository template wins for that field and the project settings still apply to fields the repository does not define
