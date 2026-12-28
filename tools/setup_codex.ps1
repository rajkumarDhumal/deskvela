<#
Installs the pinned Codex program, through which the app reaches ChatGPT.
No administrator rights, no PATH change. Files go to %LOCALAPPDATA%\PersonalAI\tools (about 500 MB).
It uses the ChatGPT sign-in that Codex or its VS Code extension already has. If there is none, start
the installed codex.exe with "login" afterwards.
#>
param([string]$Root = (Join-Path $env:LOCALAPPDATA 'PersonalAI'))
$ErrorActionPreference = 'Stop'
$pin = (Get-Content (Join-Path $PSScriptRoot '..\config\runtime.json') -Raw | ConvertFrom-Json).codex
$target = Join-Path $Root "tools\codex-$($pin.version)"
$program = 'node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe'
if (Test-Path (Join-Path $target $program)) { "Already installed: $target"; exit 0 }

# Installed into a staging folder first, so a partial install is never mistaken for a complete one.
$staging = "$target.partial"
if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
New-Item -ItemType Directory -Force $staging | Out-Null
$package = "{`"private`": true, `"dependencies`": {`"@openai/codex`": `"$($pin.version)`"}}"
[IO.File]::WriteAllText((Join-Path $staging 'package.json'), $package)
Push-Location $staging
try {
    & npm.cmd install --ignore-scripts --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "npm failed ($LASTEXITCODE)." }
    $lock = [IO.File]::ReadAllText((Join-Path $staging 'package-lock.json'))
    if (-not $lock.Contains($pin.windows_package_integrity)) { throw 'Checksum mismatch.' }
    & npm.cmd audit signatures
    if ($LASTEXITCODE -ne 0) { throw 'The signature check failed.' }
} finally { Pop-Location }
if (Test-Path $target) { throw "$target exists but is incomplete. Look at it, then remove it." }
Rename-Item $staging $target
"Installed: $target"
