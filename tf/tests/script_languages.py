from _common import check, fixture, reject, finish

fixture('shell.sh', b'#!/bin/sh\nif true; then\n    cat <<\'EOF\'\n    literal  data\n\tEOF not delimiter\nEOF\n    printf "%s\\n" "line\n    literal string"\n    :\nfi\n', b'#!/bin/sh\nif true; then\n\tcat <<\'EOF\'\n    literal  data\n\tEOF not delimiter\nEOF\n\tprintf "%s\\n" "line\n    literal string"\n\t:\nfi\n')
fixture('tabs-heredoc.sh', b'if true; then\n    cat <<-EOF\n\t    literal spaces\n\tEOF\n    :\nfi\n', b'if true; then\n\tcat <<-EOF\n\t    literal spaces\n\tEOF\n\t:\nfi\n')
fixture('shell-cont.sh', b'if true; then\n    printf "%s\\n" one \\\n    two\n    :\nfi\n', b'if true; then\n\tprintf "%s\\n" one \\\n    two\n\t:\nfi\n')
fixture('script.fish', b'if true\n    echo "line\n    exact"\n    echo (pwd)\nend\n', b'if true\n\techo "line\n    exact"\n\techo (pwd)\nend\n')
fixture('script.ps1', b'if ($true) {\n    $text = @"\n        keep this\n"@\n    Write-Output $text\n    $literal = @\'\n    literal\n\'@\n    Write-Output $literal\n}\n', b'if ($true) {\n\t$text = @"\n        keep this\n"@\n\tWrite-Output $text\n\t$literal = @\'\n    literal\n\'@\n\tWrite-Output $literal\n}\n')
fixture('script.bat', b'@echo off\r\nif exist foo (\r\n    echo x^\r\n    y\r\n    echo done\r\n)\r\n:label\r\n', b'@echo off\r\nif exist foo (\r\n\techo x^\r\n    y\r\n\techo done\r\n)\r\n:label\r\n')
fixture('project.lua', b'function f()\n    local s = [==[hello\n    literal "quote" --\n  ]==]\n    --[=[comment\n    literal comment\n]=]\n    return s\nend\n', b'function f()\n\tlocal s = [==[hello\n    literal "quote" --\n  ]==]\n\t--[=[comment\n    literal comment\n]=]\n\treturn s\nend\n')
fixture('exec-script', b'#!/usr/bin/env bash\nif true; then\n    echo test\nfi\n', b'#!/usr/bin/env bash\nif true; then\n\techo test\nfi\n')

for extension in (".sh", ".bash", ".zsh", ".ksh", ".command"):
	source = b"if true; then\n\tif true; then\n\t\techo ok\n\tfi\nfi\n"
	for width in (2, 3, 4):
		check(source.replace(b"\t", b" " * width), extension, source)
for extension in (".ps1", ".psm1", ".psd1"):
	source = b"@{\n\tfoo = @{\n\t\tbar = 'hi'\n\t}\n}\n"
	for width in (2, 3, 4):
		check(source.replace(b"\t", b" " * width), extension, source)
for extension in (".bat", ".cmd"):
	source = b"@echo off\r\nif exist foo (\r\n\tif exist bar (\r\n\t\techo ok\r\n\t)\r\n)\r\n"
	for width in (2, 3, 4):
		check(source.replace(b"\t", b" " * width), extension, source)
source = b"function f\n\tif true\n\t\techo ok\n\tend\nend\n"
for width in (2, 3, 4):
	check(source.replace(b"\t", b" " * width), ".fish", source)

# Real-world patterns uncovered by the AWS-LC scan (minimal local samples).
check(b'#!/bin/bash\nif true; then\n    echo "${v#$prefix}" "${x:-${v}}" "${x:-"value"}" "${a[$i]}"\n    x="${a[@]+"${a[@]}"}"\nfi\n', ".sh",
	b'#!/bin/bash\nif true; then\n\techo "${v#$prefix}" "${x:-${v}}" "${x:-"value"}" "${a[$i]}"\n\tx="${a[@]+"${a[@]}"}"\nfi\n')
check(b'#!/bin/sh\nif true; then\n    x=`printf "%s" "first\n    second"`\n    echo "$x"\nfi\n', ".sh",
	b'#!/bin/sh\nif true; then\n\tx=`printf "%s" "first\n    second"`\n\techo "$x"\nfi\n')
check(b'#!/bin/bash\nif [[ (( "$(printf x)" == x )) ]]; then\n    echo $\'first\\tline\n    preserved\'\n    echo [[\nfi\n', ".sh",
	b'#!/bin/bash\nif [[ (( "$(printf x)" == x )) ]]; then\n\techo $\'first\\tline\n    preserved\'\n\techo [[\nfi\n')
check(b'#!/bin/bash\nif true; then\n    x=$((2 << 3))\n    ((x += 2))\nfi\n', ".sh",
	b'#!/bin/bash\nif true; then\n\tx=$((2 << 3))\n\t((x += 2))\nfi\n')
check(b'if ($true) {\n    $s = "a $($Deps[\'value\']) $(Get-Date -UFormat %Y)"\n}\n', ".ps1",
	b'if ($true) {\n\t$s = "a $($Deps[\'value\']) $(Get-Date -UFormat %Y)"\n}\n')
check(b'function f()\n    local s = "hello\\z\n       world"\n    return s\nend\n', ".lua",
	b'function f()\n\tlocal s = "hello\\z\n       world"\n\treturn s\nend\n')
check(b'@echo off\n    REM preserve indentation\n    :label\n    echo ok\n', ".cmd",
	b'@echo off\n    REM preserve indentation\n    :label\n\techo ok\n')

for extension, data in (
	(".sh", b'    echo "\n    literal\n'),
	(".sh", b'    cat <<EOF\n    data\n'),
	(".sh", b'#!/bin/bash\n    echo "${x:-$(echo hi)}"\n'),
	(".sh", b'#!/bin/bash\n    echo "${x:-\n    literal}"\n'),
	(".sh", b'#!/bin/bash\n    echo `cat <<EOF\n    literal\nEOF\n`\n'),
	(".sh", b'    echo `unterminated\n'),
	(".sh", b"#!/bin/bash\n    echo $'unterminated\n"),
	(".sh", b'#!/bin/sh\n    ((x+=2))\n'),
	(".fish", b'    echo (unterminated\n'),
	(".ps1", b'    $text = "$(foo { bar })"\n'),
	(".ps1", b'    $text = @"\n    literal\n'),
	(".ps1", "    Write-Output “smart quote”\n".encode()),
	(".bat", b'@echo off\n    echo test^'),
	(".lua", b'    local x = [==[unclosed\n'),
	(".lua", b'    local x = "unterminated\n'),
):
	reject(data, extension)
# Explicit modeline width and mixed tabs remain stable.
check(b"#!/bin/bash\nif true; then\n        if true; then\n\t        :\n        fi\nfi\n# vim:set sw=8:\n", ".bash",
	b"#!/bin/bash\nif true; then\n\tif true; then\n\t\t:\n\tfi\nfi\n# vim:set sw=8:\n")

# Qt stress-test regressions: inline method calls and here-string pipeline,
# a portable inline quote boundary, here-string within a backtick command,
# and a single heredoc inside a directly nested command substitution.
check(b'if ($true) {\n    $s = "path $([Environment]::GetEnvironmentVariable(\'PATH\', \'Machine\'))"\n    $s = "$($name.ToUpper())"\n}\n', ".ps1",
	b'if ($true) {\n\t$s = "path $([Environment]::GetEnvironmentVariable(\'PATH\', \'Machine\'))"\n\t$s = "$($name.ToUpper())"\n}\n')
check(b'function f {\n    @"\n      exact\n"@ | Write-Host\n    Write-Output "ok"\n}\n', ".ps1",
	b'function f {\n\t@"\n      exact\n"@ | Write-Host\n\tWrite-Output "ok"\n}\n')
check(b"#!/bin/sh\nif true; then\n    x=$'\\xc4\\x95'\n    echo \"$x\"\nfi\n", ".sh",
	b"#!/bin/sh\nif true; then\n\tx=$'\\xc4\\x95'\n\techo \"$x\"\nfi\n")
check(b'#!/bin/sh\nif true; then\n    x=`tr -cd 0-9 <<< "$name"`\n    echo "$x"\nfi\n', ".sh",
	b'#!/bin/sh\nif true; then\n\tx=`tr -cd 0-9 <<< "$name"`\n\techo "$x"\nfi\n')
check(b'#!/bin/bash\nif true; then\n    x="$(cat <<-END\n\t    literal\nEND\n)"\n    echo "$x"\nfi\n', ".sh",
	b'#!/bin/bash\nif true; then\n\tx="$(cat <<-END\n\t    literal\nEND\n)"\n\techo "$x"\nfi\n')
# Do not guess more complex/malformed boundaries.
reject(b'#!/bin/bash\n    x="$(cat <<EOF; other\n    literal\nEOF\n)"\n', ".sh")
reject(b"#!/bin/sh\n    x=$'escaped\\'quote'\n", ".sh")
reject(b'    . "$PSScriptRoot\\helpers.ps1\n', ".ps1")
reject(b'    @"\n    payload\n"@text\n', ".ps1")
finish()
