# Regression tests

From the TF project root:

```sh
python3 tests/run.py
```

The standalone programs cover supported source/configuration types, malformed and legacy input, literal contents, unsupported filenames, ignores, CLI behavior and repeat-run stability. Native Bash, PowerShell, C/C++ and Make comparisons run only when the corresponding tools are available; unavailable native checks are reported separately.

Tests operate on temporary fixtures and never run third-party scripts or modify the source tree.
