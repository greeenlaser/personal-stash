# tf

tf (tab fix) normalizes source indentation to real tabs with a four-column width. It accepts files and directories, scans recursively, and preserves syntax-sensitive whitespace and literal contents.

## Supported formats

- C, C++, Python 3, Rust, Zig, Java and assembly.
- Shell, Batch, PowerShell and Lua.
- JSON, JSONC and TOML.
- VS Code / Visual Studio JSON-based configurations and Tekst `.wspc` / `.wrun`.
- KalaMake, CMake and Make.

Recognized extensionless scripts with shebangs are supported. Make recipes and other syntax-sensitive whitespace are left untouched. Ambiguous or invalid input is reported and left unchanged.

## Intentionally excluded

- Python 2: legacy scripts are skipped; Python 3 validation is required.
- YAML: tabs are not allowed for indentation.
- Markdown, plain text and XML: indentation may be meaningful content.

## Usage

- `tf <path>...`: apply changes.
- `tf --dr <path>...` / `tf --dry-run <path>...`: preview changes.
- `tf --v` / `tf --verbose`: include every file result.
- `tf --q` / `tf --quiet`: print only errors and the final summary.
- `tf --h` / `tf --help`: show help.

By default, only changes and errors are listed. All modes show errors, summary counts and elapsed time. Add a standalone `tfignore` comment (e.g. `#tfignore` or `//tfignore`) to skip a source file. For comment-free JSON formats, insert `.tfignore` before the extension (e.g. `example.tfignore.json`) to preserve the file and checksum.

Requires Python 3.11+. On Windows, run with `bash tf` (Git Bash/MSYS).
