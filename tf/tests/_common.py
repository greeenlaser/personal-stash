"""Small helpers shared by standalone TF regression programs."""
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TF = ROOT / "tf"
MODULE = runpy.run_path(str(TF))
normalize = MODULE["normalize_source"]
detect = MODULE["source_extension"]
checks = 0


def check(before, extension, expected):
	global checks
	after = normalize(before, extension)
	assert after == expected, (extension, before, after, expected)
	assert normalize(after, extension) == after, (extension, "second pass")
	assert [row.lstrip(b" \t") for row in before.splitlines(keepends=True)] == [
		row.lstrip(b" \t") for row in after.splitlines(keepends=True)], extension
	checks += 1


def fixture(name, before, expected):
	with tempfile.TemporaryDirectory() as temp:
		path = Path(temp) / name
		path.write_bytes(before)
		extension = detect(path)
		assert extension is not None, name
		check(before, extension, expected)


def reject(data, extension):
	global checks
	try:
		normalize(data, extension)
	except (ValueError, SyntaxError, UnicodeError):
		checks += 1
	else:
		raise AssertionError((extension, "expected refusal", data))


def cli(*args):
	return subprocess.run([sys.executable, str(TF), *map(str, args)],
		capture_output=True, text=True, timeout=30)


def finish():
	print(f"{checks} fixtures passed")
