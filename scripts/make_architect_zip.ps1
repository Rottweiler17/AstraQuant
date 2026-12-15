# Runs the PowerShell block embedded in "for Zip.md" (same as the manual one-liner).
$ErrorActionPreference = "Stop"
Set-Location -Path (Join-Path $PSScriptRoot "..")
$md = Get-Content -Raw -Encoding UTF8 ".\for Zip.md"
if ($md -match '(?s)```powershell\r?\n(.*?)\r?\n```') {
    Invoke-Expression $matches[1]
} else {
    throw "No powershell block found in 'for Zip.md'"
}
