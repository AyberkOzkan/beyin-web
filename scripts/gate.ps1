# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
# ASCII wrapper preserving the gate output and exit-code contract.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [ValidateSet('all', 'node', 'python')][string]$Only = 'all'
)
$ErrorActionPreference = 'Continue'
# A shell started before Python was installed still carries the old PATH.
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Set-Location $Root
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    'python  unavailable: the py launcher is not on PATH'
    'gate: UNAVAILABLE'
    exit 3
}
$arguments = @('-3', 'scripts/check.py', 'full')
if ($Only -eq 'node') { $arguments += @('--only', 'node') }
if ($Only -eq 'python') { $arguments = @('-3', 'scripts/check.py', 'quick', '--no-node') }
py @arguments 2>&1 | ForEach-Object {
    $line = "$_"
    if ($line -match '^check: (passed|FAILED|UNAVAILABLE)$') {
        $line -replace '^check:', 'gate:'
    } else {
        $line
    }
}
$code = $LASTEXITCODE
exit $code
