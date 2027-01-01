from _common import check, fixture, reject, finish

fixture('styles.json', b'{\n    "a": {\n        "array": [1, 2.5, "  text"]\n    },\n    "a": 2\n}\n', b'{\n\t"a": {\n\t\t"array": [1, 2.5, "  text"]\n\t},\n\t"a": 2\n}\n')
fixture('settings.toml', b'[x]\n    key = """hello\n    kept \\"quote\\"\n  """\n    raw = \'\'\'one\n    kept # " quotes \'\'\n  \'\'\'\n    value = nan\n', b'[x]\n\tkey = """hello\n    kept \\"quote\\"\n  """\n\traw = \'\'\'one\n    kept # " quotes \'\'\n  \'\'\'\n\tvalue = nan\n')
fixture('CMakeLists.txt', b'function(example)\n    set(TEXT [=[line\n    contents\n  ]=])\n    set(Q "line\n    exact")\n    #[[comment\n  comment\n]]\n    message(STATUS "ok")\nendfunction()\n', b'function(example)\n\tset(TEXT [=[line\n    contents\n  ]=])\n\tset(Q "line\n    exact")\n\t#[[comment\n  comment\n]]\n\tmessage(STATUS "ok")\nendfunction()\n')
fixture('project.kmake', b'#version 2.0\n#global\n    compiler: "clang++" // comment "\n    sources: "src"\n', b'#version 2.0\n#global\n\tcompiler: "clang++" // comment "\n\tsources: "src"\n')
fixture('Makefile', b'    # comment\n    NAME = value\n    # another\nall:\n\t@printf "%s\\n" "$(NAME)"\n    # after rule stays as is\n', b'\t# comment\n    NAME = value\n\t# another\nall:\n\t@printf "%s\\n" "$(NAME)"\n    # after rule stays as is\n')
fixture('custom.mk', b'    # comment\n.RECIPEPREFIX := >\nall:\n>echo hi\n', b'    # comment\n.RECIPEPREFIX := >\nall:\n>echo hi\n')

for width in (2, 3, 4):
	for extension, source in (
		(".json", b'{\n\t"a": {\n\t\t"x": 1\n\t}\n}\n'),
		(".toml", b'a = [\n\t[\n\t\t1,\n\t],\n]\n'),
		(".cmake", b'function(f)\n\tif(TRUE)\n\t\tmessage(STATUS "ok")\n\tendif()\nendfunction()\n'),
		(".kmake", b'#global\n\tcompiler: "clang++"\n\t\tsources: "src"\n'),
	):
		check(source.replace(b"\t", b" " * width), extension, source)

# Preserve numeric spellings, duplicate JSON keys and literal indentation.
check(b'{\r\n    "s": "    value",\r\n    "a": -0.0,\r\n    "a": 1e4\r\n}\r\n', ".json",
	b'{\r\n\t"s": "    value",\r\n\t"a": -0.0,\r\n\t"a": 1e4\r\n}\r\n')
check(b'[x]\n    key = """line\n  exact\n"""\n    n = nan\n', ".toml",
	b'[x]\n\tkey = """line\n  exact\n"""\n\tn = nan\n')
# Make context must never be guessed; even malformed/obsolete recipes stay
# byte identical after an unknown rule, directive or custom recipe prefix.
for extension in (".mk", ".mak", ".make", ".makefile"):
	for directive in (b'include $(FILE)', b'$(eval $(macro))', b'ifeq ($(X),1)', b'target: CFLAGS=x',
		b'VALUE := $(shell cmd)', b'define script', b'MAKEFLAGS = --eval=x', b'all:', b'VAR = one \\'):
		before = b"    # title\n" + directive + b"\n    # after\n    echo payload\n"
		check(before, extension, b"\t# title\n" + directive + b"\n    # after\n    echo payload\n")
	check(b"    # title\n.RECIPEPREFIX := >\nall:\n> echo hi\n", extension,
		b"    # title\n.RECIPEPREFIX := >\nall:\n> echo hi\n")

for extension, data in (
	(".json", b'{\n    "a":,\n}'),
	(".json", b'{\n    "a": NaN\n}'),
	(".json", b''),
	(".json", b'{\n    "a": 1,\n}'),
	(".json", b'{\n    "a": "bad\\q"\n}'),
	(".json", b'{\n    "a": "raw\nnewline"\n}'),
	(".json", b'{\n    "a": "raw\x04control"\n}'),
	(".json", b'{\n    "a": "unclosed\n}'),
	(".toml", b'[x]\n    key = "unclosed'),
	(".toml", b'[x]\n    value = 1\n    value = 2\n'),
	(".toml", b'[x]\n    key = """unclosed\n'),
	(".cmake", b'    set(X [=[unclosed\n'),
	(".cmake", b'    set(X "unclosed\n'),
	(".kmake", b'#global\n    compiler: "unclosed\n'),
	(".kmake", b'#global\n    compiler: "bad\\\ncontinued"\n'),
):
	reject(data, extension)
finish()
