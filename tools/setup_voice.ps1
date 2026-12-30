<#
Downloads the pinned speech models: recognising speech, recognising the speaker, and speaking.
They run on this laptop only. No administrator rights. Files go to %LOCALAPPDATA%\PersonalAI\voice
(about 2.5 GB).
#>
param([string]$Root = (Join-Path $env:LOCALAPPDATA 'PersonalAI'))
$ErrorActionPreference = 'Stop'
$pins = (Get-Content (Join-Path $PSScriptRoot '..\config\runtime.json') -Raw | ConvertFrom-Json).voice
$folder = Join-Path $Root 'voice'
$freeGb = (Get-PSDrive $env:SystemDrive[0]).Free / 1GB
if ($freeGb -lt 7) { throw "Only $([math]::Round($freeGb,1)) GB free; at least 7 GB is needed." }
New-Item -ItemType Directory -Force $folder | Out-Null

foreach ($part in $pins.PSObject.Properties) {
    $pin = $part.Value
    $target = Join-Path $folder $pin.name
    # Still used where it is and its successor is not, but nobody has to download it any more.
    if ($pin.replaced_by) { continue }
    if (Test-Path $target) { "Already installed: $($pin.name)"; continue }
    $download = Join-Path $folder "$([IO.Path]::GetFileName($pin.url)).download"
    & curl.exe -L --fail --silent --show-error --retry 5 -C - -o $download $pin.url
    if ($LASTEXITCODE -ne 0) { throw "Download failed (curl exit $LASTEXITCODE). Run again to resume." }
    $hash = (Get-FileHash $download -Algorithm SHA256).Hash.ToLower()
    if ($hash -ne $pin.sha256) { Remove-Item $download; throw "Checksum mismatch: got $hash" }
    if ($pin.url -like '*.tar.bz2') {
        # Extracted into a staging folder first, so a partial extract is never taken for an install.
        $staging = "$target.partial"
        if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
        New-Item -ItemType Directory -Force $staging | Out-Null
        & "$env:SystemRoot\System32\tar.exe" -xf $download -C $staging --strip-components 1
        if ($LASTEXITCODE -ne 0) { throw "Extract failed (tar exit $LASTEXITCODE)." }
        Rename-Item $staging $target
        Remove-Item $download
    } else { Rename-Item $download $target }
    "Installed: $($pin.name)"
}
