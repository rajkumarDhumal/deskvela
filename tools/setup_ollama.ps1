<#
Installs the pinned standalone Ollama build for Personal AI.
No administrator rights, no login item, no PATH change.
Files go to %LOCALAPPDATA%\PersonalAI\runtime. Model downloads happen separately.
#>
param([string]$Root = (Join-Path $env:LOCALAPPDATA 'PersonalAI'))
$ErrorActionPreference = 'Stop'
$pin = (Get-Content (Join-Path $PSScriptRoot '..\config\runtime.json') -Raw | ConvertFrom-Json).ollama
$target = Join-Path $Root "runtime\ollama-$($pin.version)"
if (Test-Path (Join-Path $target 'ollama.exe')) { "Already installed: $target"; exit 0 }
$freeGb = (Get-PSDrive $env:SystemDrive[0]).Free / 1GB
if ($freeGb -lt 12) { throw "Only $([math]::Round($freeGb,1)) GB free; at least 12 GB is needed." }

$downloads = Join-Path $Root 'downloads'
New-Item -ItemType Directory -Force $downloads | Out-Null
$zip = Join-Path $downloads "ollama-$($pin.version).zip"
& curl.exe -L --fail --silent --show-error --retry 5 -C - -o $zip $pin.url
if ($LASTEXITCODE -ne 0) { throw "Download failed (curl exit $LASTEXITCODE). Run again to resume." }
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($hash -ne $pin.sha256) { Remove-Item $zip; throw "Checksum mismatch: got $hash" }
"Checksum verified."

# Extract to a staging folder first so a partial extract is never mistaken for an install.
$staging = "$target.partial"
if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
New-Item -ItemType Directory -Force $staging | Out-Null
& "$env:SystemRoot\System32\tar.exe" -xf $zip -C $staging
if ($LASTEXITCODE -ne 0) { throw "Extract failed (tar exit $LASTEXITCODE)." }
Rename-Item $staging $target
Remove-Item $zip
"Installed: $target"
