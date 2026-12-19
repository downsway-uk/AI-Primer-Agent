<#
.SYNOPSIS
    Launches the unified Dev & SysAdmin Hub (dev_hub.py) supporting SysAdmin,
    WordPress & Websites, Python, Excel VBA, and C# / VB.NET.
.EXAMPLE
    .\dev_hub.ps1
.EXAMPLE
    .\dev_hub.ps1 -Topic "WordPress & Websites"
.EXAMPLE
    .\dev_hub.ps1 -List
.EXAMPLE
    .\dev_hub.ps1 -DisconnectAll
#>

param(
    [string]$Topic = "",
    [switch]$List,
    [switch]$DisconnectAll
)

$ErrorActionPreference = "Stop"

$root_dir = if ((Split-Path -Leaf $PSScriptRoot) -ieq "Scripts") {
    Split-Path -Parent $PSScriptRoot
} else {
    $PSScriptRoot
}

$hub_py     = Join-Path $root_dir "bin\dev_hub.py"
$run_ps1    = Join-Path $root_dir "SysAdmin\bin\sysadmin-run.ps1"
$backend_py = Join-Path $root_dir "SysAdmin\bin\sysadmin_backend.py"

function Find-PythonExe {
    $candidates = @(
        (Join-Path $root_dir "Software\Thonny\python.exe"),
        (Join-Path $root_dir "Thonny\python.exe"),
        (Get-Command py.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
        (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )

    foreach ($p in $candidates) {

        if ((-not [string]::IsNullOrWhiteSpace($p)) -and (Test-Path -LiteralPath $p)) {
            return $p
        }

    }

    throw "No Python 3 runtime found (expected Thonny\python.exe or python.exe on PATH)."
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

$py_args = @($hub_py)

if (-not [string]::IsNullOrWhiteSpace($Topic)) {
    $py_args += @("--topic", $Topic)
}

& $py_exe @py_args
exit $LASTEXITCODE
