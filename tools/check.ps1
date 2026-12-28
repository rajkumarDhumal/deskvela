# Runs every check. Independent suites run side by side; the exit code is 1 if any of them fails.
$root = Split-Path $PSScriptRoot
$programs = '../tests/backend/test_apps.py ../tests/backend/test_app_safety.py'
$control = '../tests/backend/test_pc.py'
$others = ("$programs $control" -split ' ' | ForEach-Object { "--ignore=$_" }) -join ' '
$checks = [ordered]@{
    'backend lint'  = @('backend', 'uv run ruff check . ../tests/backend && uv run ruff format --check . ../tests/backend')
    'program tests' = @('backend', "uv run pytest -c pyproject.toml $programs")
    'control tests' = @('backend', "uv run pytest -c pyproject.toml $control")
    'backend tests' = @('backend', "uv run pytest $others")
    'ui typecheck'  = @('frontend', 'npm run typecheck')
    'ui lint'       = @('frontend', 'npm run lint')
    'ui tests'      = @('frontend', 'npm test')
    'shell tests'   = @('desktop', 'cargo test --jobs 4')
}
$running = foreach ($name in $checks.Keys) {
    $log = [IO.Path]::GetTempFileName()
    $folder, $command = $checks[$name]
    $process = Start-Process cmd.exe "/c `"$command > `"$log`" 2>&1`"" -WorkingDirectory (Join-Path $root $folder) -WindowStyle Hidden -PassThru
    $null = $process.Handle  # keeps the exit code readable after the process ends
    [pscustomobject]@{ Name = $name; Process = $process; Log = $log }
}
$failed = $false
foreach ($check in $running) {
    $check.Process.WaitForExit()
    if ($check.Process.ExitCode -eq 0) { "PASS  $($check.Name)" }
    else { $failed = $true; "FAIL  $($check.Name)"; Get-Content $check.Log }
    Remove-Item $check.Log
}
exit [int]$failed
