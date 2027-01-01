"""Output modes must not affect normalization or scan accounting."""
from _common import cli
from pathlib import Path
from tempfile import TemporaryDirectory
import re


def summary(output):
	return tuple(row for row in output.splitlines() if row.startswith((
		"Files changed:", "Files would change:", "Lines changed:",
		"Lines would change:", "Files unchanged:", "Files skipped:", "Errors:")))


def entries(output):
	return sorted(row.strip() for row in output.splitlines() if row.startswith((
		"    [CHANGED]", "    [WOULD CHANGE]", "    [UNCHANGED]", "    [SKIPPED]", "    [ERROR]")))


def timing(output):
	assert re.fullmatch(r"Total time: [0-9]+\.[0-9]{2}s\.", output.splitlines()[-1]), output


with TemporaryDirectory() as temp:
	root = Path(temp)
	data = {
		"changed.cpp": b"void f(){\n    return;\n}\n",
		"unchanged.cpp": b"void f(){\n\treturn;\n}\n",
		"unsupported.txt": b"    text\n",
		"ignored.py": b"#tfignore\n    text\n",
		"signed.tfignore.json": b'{ "a": 1 }\n',
		"legacy.py": b'#!/usr/bin/env python2\nprint "old"\n',
		"binary.c": b"\0    text\n",
		"bad.json": b'{\n    "bad":,\n}',
	}
	for name, payload in data.items():
		(root/name).write_bytes(payload)
	missing = root/"missing"
	default = cli("--dr", root, missing)
	verbose = cli("--dr", "--verbose", root, missing)
	alias = cli("--v", "--dr", root, missing)
	quiet = cli("--q", "--dr", root, missing)
	quiet_alias = cli("--quiet", "--dr", root, missing)
	for result in (default, verbose, alias, quiet, quiet_alias):
		assert result.returncode == 1, result.stdout
		timing(result.stdout)
		assert summary(result.stdout) == summary(default.stdout)
		for name, payload in data.items():
			assert (root/name).read_bytes() == payload
	assert len(entries(default.stdout)) == 3 and any("[WOULD CHANGE]" in row for row in entries(default.stdout))
	for result in (quiet, quiet_alias):
		assert len(entries(result.stdout)) == 2 and len(result.stdout.splitlines()) == 9, result.stdout
		assert all("(error:" in row or "[ERROR]" in row for row in entries(result.stdout))
		assert "[INFO]" not in result.stdout and "=== " + str(root) not in result.stdout
	full = entries(verbose.stdout)
	assert full == entries(alias.stdout) and len(full) == 9, full
	for name, label, reason in (
		("changed.cpp", "[WOULD CHANGE]", "1 line"),
		("unchanged.cpp", "[UNCHANGED]", ""),
		("unsupported.txt", "[SKIPPED]", "unsupported format"),
		("ignored.py", "[SKIPPED]", "tfignore"),
		("signed.tfignore.json", "[SKIPPED]", "tfignore filename"),
		("legacy.py", "[SKIPPED]", "Python 2"),
		("binary.c", "[UNCHANGED]", "not plain text"),
		("bad.json", "[UNCHANGED]", "error:"),
		("missing", "[ERROR]", "Path not found"),
	):
		assert any(name in row and label in row and reason in row for row in full), (name, full)
	for flags in ([], ["--v"], ["--q"], ["--quiet"]):
		p = root/"changed.cpp"
		p.write_bytes(data["changed.cpp"])
		result = cli(*flags, root)
		timing(result.stdout)
		assert ("[CHANGED]" in result.stdout) == (flags not in (["--q"], ["--quiet"]))
		assert "[WOULD CHANGE]" not in result.stdout
		assert result.returncode == 1
		assert len(entries(result.stdout)) == (8 if flags == ["--v"] else 1 if flags else 2)
		assert p.read_bytes() == data["unchanged.cpp"]
		for name, payload in data.items():
			if name != "changed.cpp":
				assert (root/name).read_bytes() == payload
	assert cli("--v", "--q", root).returncode == 2
	assert cli("--verbose", "--quiet", root).returncode == 2
	clean = cli(root/"unchanged.cpp")
	assert clean.returncode == 0 and not entries(clean.stdout)
	timing(clean.stdout)
	clean_quiet = cli("--q", root/"unchanged.cpp")
	assert clean_quiet.returncode == 0 and clean_quiet.stdout.startswith("=== Summary ===\n")
	assert len(clean_quiet.stdout.splitlines()) == 7 and not entries(clean_quiet.stdout)
	timing(clean_quiet.stdout)
	print("Default, verbose and quiet dry-run/apply logs, aliases, timing, errors and unchanged bytes passed")
