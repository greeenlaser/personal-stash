from _common import check, fixture, reject, finish

fixture('old.cpp', b'void f(){\n    auto s=R"tag(\n    exact " quote\n  )tag";\n    auto a=1\'000;\n}\n', b'void f(){\n\tauto s=R"tag(\n    exact " quote\n  )tag";\n\tauto a=1\'000;\n}\n')
fixture('old.rs', b'fn f() {\n    let x = r#"\n    original "\n"#;\n}\n', b'fn f() {\n\tlet x = r#"\n    original "\n"#;\n}\n')
fixture('old.java', b'class X {\n    String s = """\n        original text\n        """;\n}\n', b'class X {\n\tString s = """\n        original text\n        """;\n}\n')
fixture('old.zig', b'const x =\n    \\\\exact " quote\n;\n', b'const x =\n\t\\\\exact " quote\n;\n')
fixture('old.asm', b'section .data\n    db "C:\\"\n    db `first\n    keep`\n    db 0\n', b'section .data\n\tdb "C:\\"\n\tdb `first\n    keep`\n\tdb 0\n')

# All ordinary aliases, including less common header/module extensions.
cpp = b"void f() {\n\tif (1) {\n\t\treturn;\n\t}\n}\n"
for ext in (".c", ".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp",
	".hxx", ".h++", ".inl", ".ipp", ".tpp", ".tcc", ".ixx", ".cppm",
	".ccm", ".cxxm", ".c++m", ".mpp"):
	for width in (2, 3, 4):
		check(cpp.replace(b"\t", b" " * width), ext, cpp)

languages = {
	".rs": b"fn f() {\n\tif true {\n\t\treturn;\n\t}\n}\n",
	".zig": b"fn f() void {\n\tif (true) {\n\t\treturn;\n\t}\n}\n",
	".java": b"class A {\n\tvoid f() {\n\t\treturn;\n\t}\n}\n",
	".asm": b"%macro f 0\n\t%if 1\n\t\tnop\n\t%endif\n%endmacro\n",
	".s": b".text\nfoo:\n\tpush %rbp\n\tret\n",
	".nasm": b"section .text\nfoo:\n\tnop\n\tret\n",
	".masm": b".code\nfoo PROC\n\tnop\n\tret\nfoo ENDP\n",
	".inc": b"%macro f 0\n\tnop\n%endmacro\n",
}
for ext, source in languages.items():
	for width in (2, 3, 4):
		check(source.replace(b"\t", b" " * width), ext, source)

# Unfinished editor buffers: do not validate the whole language, but do
# preserve literal payloads when the closing delimiter is missing.
check(b'void f(){\n    char *s = "open\n    payload\n', ".c",
	b'void f(){\n\tchar *s = "open\n    payload\n')
check(b'void f(){\n    auto s=R"tag(open\n    payload\n', ".cpp",
	b'void f(){\n\tauto s=R"tag(open\n    payload\n')
reject(b'void f(){\n    auto s=R"invalid delimiter(\n    payload\n', ".cpp")
check(b'fn f(){\n    let x = r##"open\n    payload\n', ".rs",
	b'fn f(){\n\tlet x = r##"open\n    payload\n')
check(b'class A {\n    String s = """\n    payload\n', ".java",
	b'class A {\n\tString s = """\n    payload\n')
reject(b'class A {\n    String x = "\\u0022";\n}', ".java")
check(b'fn f(){\n    const s = \\\\data "quotes\n    unfinished\n', ".zig",
	b'fn f(){\n\tconst s = \\\\data "quotes\n\tunfinished\n')
check(b'section .data\n    db `first\n    payload\n', ".asm",
	b'section .data\n\tdb `first\n    payload\n')
check(b'.code\n    COMMENT !\n    payload\n!\n    ret\n', ".masm",
	b'.code\n\tCOMMENT !\n    payload\n!\n\tret\n')
check(b'void f(){\n    // comment \\\n    still comment\n    return;\n}\n', ".cpp",
	b'void f(){\n\t// comment \\\n    still comment\n\treturn;\n}\n')
check(b"void f(){\n    int n = 1'000;\n    return;\n}\n", ".cpp",
	b"void f(){\n\tint n = 1'000;\n\treturn;\n}\n")
check(b'fn f(){\n    /* nested /* " */ comment */\n    let x = 1;\n}\n', ".rs",
	b'fn f(){\n\t/* nested /* " */ comment */\n\tlet x = 1;\n}\n')
# Older C/C++ and assembly syntax, no requirement to modernize it.
check(b'int f(a)\nint a;\n{\n    return a;\n}\n', ".c", b'int f(a)\nint a;\n{\n\treturn a;\n}\n')
check(b'void f() throw() {\n    int n = 0;\n}\n', ".cpp", b'void f() throw() {\n\tint n = 0;\n}\n')
# A few irregular columns must not redefine a four-space source.
check(b"void f(){\n    if (true) {\n        a();\n        b();\n    }\n   c();\n    d();\n}\n", ".cpp",
	b"void f(){\n\tif (true) {\n\t\ta();\n\t\tb();\n\t}\n\tc();\n\td();\n}\n")
finish()
