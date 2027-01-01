"""Optional native token comparison; never execute the sample PowerShell."""
from _common import normalize
import json
import shutil
import subprocess
import sys

exe = shutil.which("pwsh") or shutil.which("powershell")
if not exe:
	print("PowerShell unavailable; native parser comparison not run.")
	sys.exit(77)

source = b'if ($true) {\n    $s = "a $($Deps[\'value\']) $(Get-Date -UFormat %Y)"\n    $s = "$($name.ToUpper())"\n    $other = @"\n      exact\n"@ | Write-Host\n}\n'
after = normalize(source, ".ps1")
assert after != source and normalize(after, ".ps1") == after
command = (
	'$tokens = $null; $errors = $null; '
	'$null = [System.Management.Automation.Language.Parser]::ParseInput([Console]::In.ReadToEnd(), [ref]$tokens, [ref]$errors); '
	'if ($errors.Count -ne 0) { $errors | Out-String | Write-Error; exit 1 }; '
	'@($tokens | ForEach-Object { @{kind = $_.Kind.ToString(); text = $_.Text} }) | ConvertTo-Json -Compress'
)
def parse(data):
	result = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", command],
		input=data, capture_output=True, check=True, timeout=15)
	return json.loads(result.stdout)

assert parse(source) == parse(after)
print("PowerShell native parser tokens identical")
