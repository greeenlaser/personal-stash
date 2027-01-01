from _common import check, fixture, reject, finish

fixture('old.py', b'def f():\n if True:\n  return """str\n      exact\n"""\n', b'def f():\n\tif True:\n\t\treturn """str\n      exact\n"""\n')

import ast
from _common import cli, TF
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

source = b'def f():\n\tif True:\n\t\treturn "ok"\n\treturn "no"\n'
for extension in (".py", ".pyi", ".pyw"):
	for width in (1, 2, 3, 4, 8):
		check(source.replace(b"\t", b" " * width), extension, source)

check(b'def f():\n    s = """start\n      exact\n"""\n    return s\n', ".py",
	b'def f():\n\ts = """start\n      exact\n"""\n\treturn s\n')
check(b'if True:\r\n    print("ok")\r\n', ".py", b'if True:\r\n\tprint("ok")\r\n')
check(b'\xef\xbb\xbfif True:\n    print("ok")\n', ".py", b'\xef\xbb\xbfif True:\n\tprint("ok")\n')
check(b'def f():\n    # type: () -> str\n    return "a"\n', ".py",
	b'def f():\n\t# type: () -> str\n\treturn "a"\n')

for data in (b'if True:\nprint(1)\n', b'def f(:\n    pass\n',
	b'def f():\n    x = """unterminated\n', b'#!/usr/bin/env python3\n    print "old"\n',
	b'if True:\n    print "bad"\n'):
	reject(data, ".py")

# No shebang alone does not turn a single typo into a legacy script;
# strings/comments are not evidence of old print statements.
reject(b'if True:\n    print "typo"\n    # print "example"\n    x = """text\nprint "example"\n"""\n', ".py")
reject(b'#!/usr/bin/env python3\nprint "typo"\nprint "again"\n', ".py")

# Explicit Python 2 and clear legacy syntax are skipped, not errors.
with TemporaryDirectory() as temp:
	path = Path(temp)
	legacy = {
		"old.py": b'#!/usr/bin/env python2\n    print "legacy"\n',
		"old-executable": b'#!/usr/bin/env python2.7\nprint "legacy"\n',
		"old-unversioned.py": b'#!/usr/bin/python\nif True:\n    print "legacy"\n',
		"old-octal.py": b'#!/usr/bin/env python\ntry:\n    x = 0755\nexcept IOError, e:\n    print e\n',
		"old-without-shebang.py": b'def old():\n    print "legacy"\n    print "again"\n',
		"old-archived.py": b'"""Archived utility."""\n#!/usr/bin/python\nprint "legacy"\n',
	}
	for name, data in legacy.items():
		(path/name).write_bytes(data)
	valid = path/"valid.py"
	valid.write_bytes(b'#!/usr/bin/env python\nif True:\n    print("modern")\n')
	bad = path/"invalid.py"
	bad.write_bytes(b'#!/usr/bin/env python3\nif True:\n    print "invalid"\n')
	for flags in (["--dr"], []):
		result = cli("--v", *flags, path)
		assert result.returncode == 1, result.stdout
		assert "Files skipped:      6" in result.stdout and "Errors:             1" in result.stdout, result.stdout
		for name, data in legacy.items():
			assert (path/name).read_bytes() == data
			assert "[SKIPPED]" in result.stdout and name in result.stdout
	assert b"\tprint" in valid.read_bytes()
	print("Legacy Python 2 CLI/invalid Python 3 checks passed")
# Warnings about the original developer's escape strings are not TF
# errors. Explicit warning filters must not leak across parallel files or
# suppress unrelated TF diagnostics; syntax errors still fail normally.
with TemporaryDirectory() as temp:
	path = Path(temp)
	source = b"if True:\n    pattern = " + br'"\s\(\)\."' + b"\n"
	expected = source.replace(b"    pattern", b"\tpattern")
	files = [path/f"warning_{i}.py" for i in range(12)]
	for file in files:
		file.write_bytes(source)
	for warning_mode in ("always", "error"):
		result = subprocess.run([sys.executable, "-W", warning_mode, str(TF), "--dr", "--v", str(path)],
			capture_output=True, text=True, timeout=30)
		assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
		assert "Files would change: 12" in result.stdout, result.stdout
		assert all(file.read_bytes() == source for file in files)
	result = subprocess.run([sys.executable, "-W", "error", str(TF), "--q", str(path)],
		capture_output=True, text=True, timeout=30)
	assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
	assert all(file.read_bytes() == expected for file in files)
	bad = path/"invalid.py"
	bad.write_bytes(b"def f(:\n    pass\n")
	result = subprocess.run([sys.executable, "-W", "always", str(TF), "--q", str(path)],
		capture_output=True, text=True, timeout=30)
	assert result.returncode == 1 and "(error:" in result.stdout and "invalid.py" in result.stdout, result.stdout
	assert not result.stderr
probe = subprocess.run([sys.executable, "-W", "always", "-c",
	"import runpy, warnings, sys; runpy.run_path(sys.argv[1]); warnings.warn_explicit('TF diagnostic control', SyntaxWarning, 'tf', 1)", str(TF)],
	capture_output=True, text=True, timeout=30)
assert probe.returncode == 0 and "TF diagnostic control" in probe.stderr, probe.stderr
finish()
