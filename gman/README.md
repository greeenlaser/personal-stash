# GMan

GMan (Git Manager) manages the enclosing Git repository and recursively scans the current directory up to five directory levels deep.

- `gman --help` / `--h`: show help.
- `gman --status` / `--st`: report local and upstream changes.
- `gman --reset` / `--rs`: preview and reset tracking branches, local changes, stashes and non-ignored untracked files after confirmation.
- `gman --clear-cache` / `--cc`: clear all GMan upstream metadata without touching repositories or the regression cache.

Status refreshes upstream refs with a five-minute cache; reset always fetches fresh refs before asking for confirmation. Fetches time out after 60 seconds. Local changes are always checked fresh. Failed fetches block resets; status still reports local changes. Git metadata writes use durable flushes; reset checks approved changes again before applying them. If reset detects recoverable zero-filled Git metadata, it offers to verify and repair a copy first, keeping the original as a backup. SHA-1 and SHA-256 repositories using files or reftable reference storage are supported without migration. Damaged reftable references are not automatically repaired; a recognized index failure can be repaired only if the reference database verifies successfully. Bare repositories are outside the worktree scan. Status never repairs. Use `--v` for verbose output.

Run with `bash gman` on Windows.
