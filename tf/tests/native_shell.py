"""Optional native execution of harmless, self-contained shell fixtures."""
from _common import normalize
import os
import shutil
import subprocess
import sys

bash = shutil.which("bash")
if not bash:
	print("Bash unavailable; native shell equivalence not run.")
	sys.exit(77)

source = br'''#!/bin/bash
if true; then
    prefix=prefix
    val=prefixhello
    printf '%s\n' "${val#$prefix}" "${notset:-${val}}" "${notset:-"a b"}" "${notset:-$val}"
    array=("one" "two")
    i=1
    printf '%s\n' "${array[$i]}" ${array[@]+"${array[@]}"}
    printf '%s\n' "`printf '%s' 'literal text'`"
    printf '%s\n' "`printf '%s' 'first
    exact second'`"
    printf '%s\n' $'first\tline
    keep spaces'
    if [[ (true == true) && (("$(printf '%s' x)" == 'x')) ]]; then
        printf '%s\n' true
    fi
    printf '%s\n' "$((2 << 3))"
    echo [[
    value=`cat <<< "here-string"`
    printf '%s\n' "$value"
    value="$(cat <<-INNER
	    nested payload
INNER
)"
    printf '%s\n' "$value"
    cat <<'END'
    exact heredoc
END
fi
'''
after = normalize(source, ".bash")
assert after != source and normalize(after, ".bash") == after
assert b"\n    exact second'" in after and b"\n    keep spaces'" in after and b"\n    exact heredoc\n" in after
env = os.environ.copy()
for key in ("BASH_ENV", "ENV", "SHELLOPTS", "BASHOPTS"):
	env.pop(key, None)

def run(data):
	return subprocess.run([bash, "--noprofile", "--norc", "-s"], input=data,
		capture_output=True, check=True, env=env, timeout=10)

before = run(source)
updated = run(after)
assert before.stdout == updated.stdout and before.stderr == updated.stderr
print("Native Bash output and literal contents identical")

source = b"#!/bin/sh\nif true; then\n    value=$'\\xc4\\x95'\n    printf '%s\\n' \"$value\"\nfi\n"
after = normalize(source, ".sh")
assert after != source and normalize(after, ".sh") == after
for shell in filter(None, (bash, shutil.which("dash"))):
	def output(data):
		return subprocess.run([shell, "-s"], input=data, capture_output=True,
			check=True, env=env, timeout=10).stdout
	assert output(source) == output(after), shell
