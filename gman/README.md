# GMan

GMan (Git Manager) manages the enclosing Git repository and recursively scans the current directory up to five directory levels deep.

- `gman --help` / `--h`: show help.
- `gman --status` / `--st`: report local and upstream changes.
- `gman --reset` / `--rs`: preview and reset tracking branches, local changes, stashes and non-ignored untracked files after confirmation.
- `gman --clear-cache` / `--cc`: clear all GMan upstream metadata without touching repositories or the regression cache.

Status refreshes upstream refs with a five-minute cache; reset always fetches fresh refs before asking for confirmation. Fetches time out after 60 seconds. Local changes are always checked fresh. Failed fetches block resets; status still reports local changes. Git metadata writes use durable flushes; reset checks approved changes again before applying them. Use `--v` for verbose output.

Run with `bash gman` on Windows.
