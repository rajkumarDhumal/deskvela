<#
Downloads models from the official Ollama library into %LOCALAPPDATA%\PersonalAI\models.
Interrupted downloads resume when the script runs again.
#>
param(
    [string[]]$Models = @('qwen3.5:4b-q4_K_M', 'qwen3.5:9b-q4_K_M'),
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'PersonalAI')
)
$ErrorActionPreference = 'Stop'
$version = (Get-Content (Join-Path $PSScriptRoot '..\config\runtime.json') -Raw | ConvertFrom-Json).ollama.version
$exe = Join-Path $Root "runtime\ollama-$version\ollama.exe"
if (-not (Test-Path $exe)) { throw 'Ollama is missing. Run tools\setup_ollama.ps1 first.' }

$env:OLLAMA_HOST = '127.0.0.1:11439'   # private port, so it never meets the app's own server
$env:OLLAMA_MODELS = Join-Path $Root 'models'
$env:OLLAMA_NO_CLOUD = '1'
$log = Join-Path $env:TEMP 'personal-ai-pull.log'
$server = Start-Process $exe 'serve' -PassThru -WindowStyle Hidden -RedirectStandardError $log
try {
    $ready = $false
    foreach ($i in 1..60) {
        try { Invoke-RestMethod "http://$env:OLLAMA_HOST/api/version" -TimeoutSec 2 | Out-Null; $ready = $true; break }
        catch { Start-Sleep -Milliseconds 500 }
    }
    if (-not $ready) { throw "Ollama did not start. See $log" }
    foreach ($model in $Models) {
        $freeGb = (Get-PSDrive $env:SystemDrive[0]).Free / 1GB
        if ($freeGb -lt 15) { throw "Only $([math]::Round($freeGb,1)) GB free. Stopped before downloading $model." }
        $body = @{ model = $model; stream = $false } | ConvertTo-Json
        $result = Invoke-RestMethod "http://$env:OLLAMA_HOST/api/pull" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 7200
        "$model : $($result.status)"
        # Same weights without the vision part: more of the model fits on a 4 GB GPU.
        & uv run --project (Join-Path $PSScriptRoot '..\backend') python (Join-Path $PSScriptRoot 'make_text_variant.py') $model
    }
    (Invoke-RestMethod "http://$env:OLLAMA_HOST/api/tags").models | ForEach-Object { '{0}  {1:N1} GB' -f $_.name, ($_.size / 1e9) }
}
finally { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
