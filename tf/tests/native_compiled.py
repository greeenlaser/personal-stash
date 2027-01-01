"""Optional native syntax and preprocessor regression for C and C++."""
from _common import normalize
import shutil
import subprocess
import sys

c = shutil.which("clang") or shutil.which("gcc")
cpp = shutil.which("clang++") or shutil.which("g++")
if not c or not cpp:
	print("C/C++ compiler pair unavailable; native compiled comparison not run.")
	sys.exit(77)

samples = (
	(c, "c", "c99", b'#define TEXT "text"\nint f(int x){\n    if (x){\n        return 1;\n    }\n    return 0;\n}\n'),
	(cpp, "c++", "c++20", b'constexpr char text[] = R"tag(first\n    payload\n)tag";\nint f(){\n    auto n = 1\'000;\n    return n;\n}\n'),
)
for compiler, language, standard, source in samples:
	after = normalize(source, ".c" if language == "c" else ".cpp")
	assert after != source
	base = [compiler, "-x", language, "-std="+standard]
	def preprocess(data):
		subprocess.run([*base, "-fsyntax-only", "-"], input=data,
			capture_output=True, check=True, timeout=15)
		result = subprocess.run([*base, "-E", "-P", "-"], input=data,
			capture_output=True, check=True, timeout=15)
		return [row.lstrip(b" \t") for row in result.stdout.splitlines()]
	assert preprocess(source) == preprocess(after), language
	print(f"{language}: native syntax and preprocessed code identical")
