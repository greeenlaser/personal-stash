# GMan

GMan (Git Manager) manages the enclosing Git repository and recursively scans the current directory up to five directory levels deep.

- `gman --status`: report local and upstream changes.
- `gman --update`: fast-forward and create missing tracking branches.
- `gman --reset`: preview and reset tracking branches, local changes, stashes and non-ignored untracked files after confirmation.

All actions share a 15-second upstream fetch cache. Local changes are always checked fresh. Failed fetches block updates and resets; status still reports local changes. Use `--v` for verbose output.

Run with `bash gman` on Windows.
