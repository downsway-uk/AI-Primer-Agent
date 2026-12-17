<#
.SYNOPSIS
    Launches the unified SysAdmin Hub GUI (sysadmin_hub.py) supporting up to 3 concurrent
    Windows/Linux/macOS targets and a clean 3-pane Cline Chat tab.
.EXAMPLE
    .\sysadmin_connect.ps1
.EXAMPLE
    .\sysadmin_connect.ps1 -List
.EXAMPLE
    .\sysadmin_connect.ps1 -DisconnectAll
#>

param(
    [switch]$List,
    [switch]$DisconnectAll
)

$ErrorActionPreference = "Stop"

$hub_py     = Join-Path $PSScriptRoot "sysadmin_hub.py"
$run_ps1    = Join-Path $PSScriptRoot "bin\sysadmin-run.ps1"
$backend_py = Join-Path $PSScriptRoot "bin\sysadmin_backend.py"

function Find-PythonExe {
    $candidates = @(
        "C:\Development\AI\AI Agents\AI Primer Agent\Thonny\python.exe",
        (Get-Command py.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
        (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )

    foreach ($p in $candidates) {

        if ((-not [string]::IsNullOrWhiteSpace($p)) -and (Test-Path -LiteralPath $p)) {
            return $p
        }

    }

    throw "No Python 3 runtime found (expected C:\Development\AI\AI Agents\AI Primer Agent\Thonny\python.exe or python.exe on PATH)."
}

if ($List) {
    & $run_ps1 -List
    exit $LASTEXITCODE
}

$py_exe = Find-PythonExe

if ($DisconnectAll) {
    & $py_exe $backend_py --disconnect-all
    exit $LASTEXITCODE
}

if (-not (Test-Path -LiteralPath $hub_py)) {
    throw "Missing SysAdmin Hub UI script: $hub_py"
}

& $py_exe $hub_py
exit $LASTEXITCODE
