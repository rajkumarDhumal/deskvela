# Runs the interface in a normal browser with live reload: http://127.0.0.1:5173
# For the desktop window with live reload, use `npm run dev` in the desktop folder instead.
# Press Ctrl+C to stop both processes.
$root = Split-Path $PSScriptRoot
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$token = -join ($bytes | ForEach-Object { $_.ToString('x2') })
$env:PAI_TOKEN = $token
$env:PAI_PORT = '8765'
$env:PAI_DEV = '1'
$backend = Start-Process (Join-Path $root 'backend\.venv\Scripts\python.exe') '-m', 'app' -WorkingDirectory (Join-Path $root 'backend') -NoNewWindow -PassThru
$env:PAI_TOKEN = $null
$env:VITE_BACKEND_URL = 'http://127.0.0.1:8765'
$env:VITE_BACKEND_TOKEN = $token
try {
    Push-Location (Join-Path $root 'frontend')
    npm run dev
}
finally {
    Pop-Location
    # /T also ends the model server the backend may have started.
    if (-not $backend.HasExited) { taskkill /PID $backend.Id /T /F | Out-Null }
}
