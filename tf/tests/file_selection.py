from _common import MODULE, cli, detect
from pathlib import Path
from tempfile import TemporaryDirectory
import os

with TemporaryDirectory() as temp:
	root = Path(temp)
	unsupported = (
		"config.yaml", "config.yml", "config.YAML", "notes.md", "notes.markdown", "plain.txt",
		"style.css", "page.html", "page.htm", "view.vue", "view.svelte", "program.js", "program.mjs",
		"program.cjs", "program.ts", "program.tsx", "program.jsx", "file.go", "source.cs",
		"source.swift", "source.kt", "source.kts", "program.rb", "program.pl", "program.php",
		"program.sql", "file.xml", "build.gradle", "build.gradle.kts", "Dockerfile", "Containerfile",
		"config.ini", "service.conf", "app.properties", "file.csv", "file.tsv", "README", "LICENSE",
		"README.rst", "source.f90", "source.f", "source.m", "source.mm", "source.v", "source.vhd",
		"shader.glsl", "shader.vert", "shader.frag", "script.tcl", "script.r", "config.nix",
		"config.env", "foo.jl", "unknown.custom", "file.pyc", "blob.bin", "program.exe",
	)
	data = b"    unchanged\n        payload\n"
	for name in unsupported:
		p = root/name
		p.write_bytes(data)
		assert detect(p) is None, name
	# Extensionless scripts need a known interpreter; the suffix wins over
	# the shebang for unrelated file types.
	for name, shebang in (
		("unknown-script", b"#!/usr/bin/env ruby\n"),
		("env-var-script", b"#!/usr/bin/env UNKNOWN=1 bash\n"),
		("script.md", b"#!/usr/bin/env bash\n"),
		("script.txt", b"#!/usr/bin/python3\n"),
	):
		p = root/name
		p.write_bytes(shebang+data)
		assert detect(p) is None, name
		unsupported += (name,)

	for name, ext in MODULE["SPECIAL_NAMES"].items():
		p = root/name
		p.write_bytes(data)
		assert detect(p) == ext, name
		p.unlink()
	for ext in MODULE["EXTENSIONS"]:
		p = root/("source"+ext.upper())
		p.write_bytes(data)
		# Uppercase special-name collisions resolve to the same extension.
		assert detect(p) == ext, p.name
		p.unlink()

	supported = {
		"shell with spaces": (b"#!/usr/bin/env -S bash -e\nif true; then\n    echo ok\nfi\n", ".bash"),
		"python-exec": (b"#!/usr/bin/env python3.14\nif True:\n    print('ok')\n", ".py"),
		"test.fish": (b"if true\n    echo hello\nend\n", ".fish"),
		"nested/path.CPP": (b"void f(){\n    return;\n}\n", ".cpp"),
	}
	for name, (payload, ext) in supported.items():
		p = root/name
		p.parent.mkdir(exist_ok=True, parents=True)
		p.write_bytes(payload)
		assert detect(p) == ext, name

	ignored = {
		"ignore.c": b"//tfignore\n    void f(){ }\n",
		"ignore.cpp": b"/* tfignore */\n    void f(){ }\n",
		"ignore.py": b"#tfignore\n    intentionally invalid\n",
		"ignore.rs": b"// tfignore\n    fn main(){}\n",
		"ignore.zig": b"//tfignore\n    const x=1;\n",
		"ignore.java": b"//tfignore\n    class A {}\n",
		"ignore.asm": b";tfignore\n    nop\n",
		"ignore.sh": b"#tfignore\n    echo hi\n",
		"ignore.fish": b"#tfignore\n    echo hi\n",
		"ignore.ps1": b"<# tfignore #>\n    echo hi\n",
		"ignore.bat": b"@REM tfignore\n    echo hi\n",
		"ignore.lua": b"--[[tfignore]]\n    return 0\n",
		"ignore.toml": b"#tfignore\n    a = 1\n",
		"ignore.kmake": b"//tfignore\n    bad syntax\n",
		"ignore.cmake": b"#tfignore\n    message(STATUS ok)\n",
		"ignore.mk": b"#tfignore\n    # title\n",
		"checksum.TFIGNORE.JSON": b'{"a":1, "b":[2,3]}\n',
	}
	for name, payload in ignored.items():
		(root/name).write_bytes(payload)
	# JSON keys/strings are not opt-out directives.
	json_key = root/"ordinary.json"
	json_key.write_bytes(b'{\n    "tfignore": null,\n    "s": "tfignore"\n}\n')
	(root/".git").mkdir()
	(root/".git"/"secret.py").write_bytes(b"    invalid\n")
	binary = root/"binary.c"
	binary.write_bytes(b"\x00    bytes\n")
	orig = {str(p.relative_to(root)):p.read_bytes() for p in root.rglob("*") if p.is_file()}
	dry = cli("--dr", root)
	assert dry.returncode == 0, dry.stdout + dry.stderr
	assert "Files would change: 5" in dry.stdout, dry.stdout
	for name,payload in orig.items():
		assert (root/name).read_bytes() == payload
	out = cli(root, root/"shell with spaces")
	assert out.returncode == 0 and "Files changed:      5" in out.stdout, out.stdout
	assert "Files skipped:      "+str(len(unsupported)+len(ignored)) in out.stdout, out.stdout
	for name in (*unsupported, *ignored, ".git/secret.py", "binary.c"):
		assert (root/name).read_bytes() == orig[name], name
	for name in (*supported, "ordinary.json"):
		assert (root/name).read_bytes() != orig[name], name
	assert "Files would change: 0" in cli("--dry-run", root).stdout
	bad = root/"invalid.json"
	bad.write_bytes(b'{\n    "oops":,\n}')
	result = cli("--verbose", bad)
	assert result.returncode == 1 and "[UNCHANGED]" in result.stdout and "(error:" in result.stdout
	assert bad.read_bytes() == b'{\n    "oops":,\n}'
	assert cli("--h").returncode == 0 and cli("--help").returncode == 0
	assert cli("-h").returncode != 0
	print(f"{len(unsupported)} unsupported filenames and {len(ignored)} ignores verified; recursive CLI and errors passed")
