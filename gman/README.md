# GMan

GMan (Git Manager) manages the enclosing Git repository and recursively scans the current directory up to five directory levels deep.

- `gman --help` / `--h`: show help.
- `gman --status` / `--st`: report local and upstream changes.
- `gman --update` / `--up`: fast-forward and create missing tracking branches.
- `gman --reset` / `--rs`: preview and reset tracking branches, local changes, stashes and non-ignored untracked files after confirmation.
- `gman --clear-cache` / `--cc`: clear all GMan upstream metadata without touching repositories or the regression cache.

Repository actions share a 60-second upstream fetch cache and a 120-second fetch timeout. Local changes are always checked fresh. Failed fetches block updates and resets; status still reports local changes. Use `--v` for verbose output.

Run with `bash gman` on Windows.
