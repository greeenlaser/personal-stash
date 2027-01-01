"""Strict JSON, JSONC and known IDE/workspace file associations."""
from _common import check, reject, cli, detect, finish, MODULE
from pathlib import Path
from tempfile import TemporaryDirectory

# Preserve strings containing comment markers and trailing-looking commas.
before = b'{\n    // heading\n    "s": "https://x/\\"quote /* a */ ,}",\n    "n": [\n        1, // last\n    ], /* block\n        payload is kept\n    */\n    "last": true,\n}\n'
after = b'{\n\t// heading\n\t"s": "https://x/\\"quote /* a */ ,}",\n\t"n": [\n\t\t1, // last\n\t], /* block\n        payload is kept\n    */\n\t"last": true,\n}\n'
for extension in MODULE["JSONC_EXTENSIONS"]:
	check(before, extension, after)
	check(b'\xef\xbb\xbf{\r\n    // note\r\n    "x": true,\r\n}\r\n', extension,
		b'\xef\xbb\xbf{\r\n\t// note\r\n\t"x": true,\r\n}\r\n')
	check(b'// unicode \xc3\xb6\n{\n    "x": 1, /* before close */\n}\n',extension,
		b'// unicode \xc3\xb6\n{\n\t"x": 1, /* before close */\n}\n')
	for data in (b'{,}', b'[,]', b'[1,,]', b'{"a":,}', b'{"a":1,,}', b'[1, /* comment */ ,]',
		b'{"a":1, /* missing close', b'{"s":"unclosed', b'{"s":"bad\\q"}',
		b'{"s":"raw\nnewline"}', b'{"n":1/* comment */2}', b'{"a":NaN}',
		b'{"a":1} garbage', b'{"a": 1, "b" 2}', b'// only comment', b'/* \xff */ {}'):
		reject(data, extension)

# The ordinary JSON aliases must never silently use JSONC rules.
strict = b'{\n    "value": "literal // /* */",\n    "n": [1,2],\n    "n": -0.0\n}\n'
for extension in MODULE["STRICT_JSON_EXTENSIONS"]:
	check(strict, extension, strict.replace(b"    ", b"\t"))
	for invalid in (before, b'{"n":1,}', b'{"n": /* comment */ 1}', b'{"n":"bad\\q"}', b'{"n": "one\ntwo"}'):
		reject(invalid, extension)
# Tekst creates an intentionally empty run profile, not an invalid JSON file.
check(b"", ".wrun", b"")
reject(b"", ".wspc")
reject(b"", ".json")
reject(b"   ", ".wrun")

with TemporaryDirectory() as temp:
	root = Path(temp)
	aliases = {
		".vscode/settings.json": ".jsonc",
		".vscode/tasks.json": ".jsonc",
		".vscode/launch.json": ".jsonc",
		".vscode/extensions.json": ".jsonc",
		".vscode/mcp.json": ".jsonc",
		"folder/.VSCODE/settings.JSON": ".jsonc",
		"project.code-workspace": ".code-workspace",
		"cpp.code-snippets": ".code-snippets",
		"settings.jsonc": ".jsonc",
		"CppProperties.json": ".jsonc",
		"CMakeSettings.json": ".jsonc",
		"launch.vs.json": ".jsonc",
		".vs/tasks.vs.json": ".jsonc",
		".devcontainer/devcontainer.json": ".jsonc",
		"Properties/launchSettings.json": ".jsonc",
	}
	for name, extension in aliases.items():
		path = root/name
		path.parent.mkdir(exist_ok=True, parents=True)
		path.write_bytes(before)
		assert detect(path) == extension, name
	strict_aliases = {
		"settings.json": ".json", "tasks.json": ".json", "launch.json": ".json",
		".vscode/custom.json": ".json", "CMakePresets.json": ".json",
		"CMakeUserPresets.json": ".json", "package.json": ".json",
		".vsconfig": ".vsconfig", "my.slnf": ".slnf", "user.code-profile": ".code-profile",
		"workspace.wspc": ".wspc", "profile.wrun": ".wrun",
	}
	for name, extension in strict_aliases.items():
		path = root/name
		path.parent.mkdir(exist_ok=True, parents=True)
		path.write_bytes(strict)
		assert detect(path) == extension, name
	# All comment-free aliases support filename ignores; JSONC supports
	# standalone comment markers rather than treating JSON keys as markers.
	ignored = {
		"signed.tfignore.vsconfig": b'{ "components": [] }\n',
		"signed.tfignore.slnf": b'{}\n',
		"signed.tfignore.wspc": b'{}\n',
		"signed.tfignore.wrun": b'{}\n',
		"signed.tfignore.code-profile": b'{}\n',
		"ignored.jsonc": b"//tfignore\n" + before,
		".vscode/keybindings.json": b"/* tfignore */\n" + before,
	}
	for name, data in ignored.items():
		(root/name).write_bytes(data)
	(root/"draft.wrun").write_bytes(b"")
	unsupported = ("game.sln", "game.slnx", "game.vcxproj", "game.csproj", "game.props", "game.targets", "game.suo")
	for name in unsupported:
		(root/name).write_bytes(before)
		assert detect(root/name) is None
	dry = cli("--v", "--dr", root)
	assert dry.returncode == 0, dry.stdout + dry.stderr
	count = len(aliases) + len(strict_aliases)
	assert f"Files would change: {count}" in dry.stdout, dry.stdout
	for name in aliases:
		assert (root/name).read_bytes() == before
	for name in strict_aliases:
		assert (root/name).read_bytes() == strict
	out = cli(root)
	assert out.returncode == 0 and f"Files changed:      {count}" in out.stdout, out.stdout
	for name in aliases:
		assert (root/name).read_bytes() == after
	for name in strict_aliases:
		assert (root/name).read_bytes() == strict.replace(b"    ", b"\t")
	for name, data in ignored.items():
		assert (root/name).read_bytes() == data
	for name in unsupported:
		assert (root/name).read_bytes() == before
	assert (root/"draft.wrun").read_bytes() == b""
	assert "Files would change: 0" in cli("--dr", root).stdout
	bad = root/"settings.json"
	bad.write_bytes(before)
	out = cli("--q", bad)
	assert out.returncode == 1 and "(error:" in out.stdout and bad.read_bytes() == before
	print("IDE aliases, ignored files, Tekst drafts and strict JSON CLI verified")
finish()
