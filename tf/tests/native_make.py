"""Optional native dry-run equivalence for a harmless Makefile fixture."""
from _common import normalize
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess
import sys

make = shutil.which("make") or shutil.which("mingw32-make")
if not make:
	print("Make unavailable; native dry-run equivalence not run.")
	sys.exit(77)
before = b"    # title\nVALUE = original\n    # note\nall:\n\t@echo $(VALUE)\n    # recipe context\n"
after = normalize(before, ".mk")
assert after != before
with TemporaryDirectory() as temp:
	path = Path(temp)/"Makefile"
	def dry(data):
		path.write_bytes(data)
		return subprocess.run([make, "-s", "-n", "-rR", "-f", str(path)], cwd=temp,
			capture_output=True, check=True, timeout=10).stdout
	assert dry(before) == dry(after)
print("Native Make dry-run output identical")
