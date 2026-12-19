<#
.SYNOPSIS
    Syncs clean, secret-free AI Primer Agent source, skills, templates, scripts, and docs
    into the local GitHub Desktop repository folder (default: C:\Development\GitHub\AI-Primer-Agent)
    and runs an automated pre-push secret and large-file audit.
#>
param(
    [string]$SourceDir = "",
    [string]$GitHubDir = "C:\Development\GitHub\AI-Primer-Agent",
    [string]$RemoteUrl = "https://github.com/downsway-uk/AI-Primer-Agent.git",
    [switch]$OpenDesktop
)

$ErrorActionPreference = "Stop"

$script_dir = Split-Path -Parent $MyInvocation.MyCommand.Path

$src_root = if ([string]::IsNullOrWhiteSpace($SourceDir)) {
    if ((Split-Path -Leaf $script_dir) -ieq "Scripts") {
        Split-Path -Parent $script_dir
    } else {
        $script_dir
    }
} else {
    $SourceDir
}

$py_exe = Join-Path $src_root "Software\Thonny\python.exe"

if (-not (Test-Path -LiteralPath $py_exe)) {
    $py_cmd = Get-Command "python.exe" -ErrorAction SilentlyContinue

    if (-not $py_cmd) {
        throw "Python runtime not found."
    }

    $py_exe = $py_cmd.Source
}

$tmp_py = Join-Path $env:TEMP ("sync_gh_" + [guid]::NewGuid().ToString("N").Substring(0, 8) + ".py")
$py_code = @"
import json, sys
from pathlib import Path
sys.path.insert(0, r'$src_root\bin')
import hub_github as gh

res = gh.sync_workspace_to_github_folder(
    r'$src_root',
    r'$GitHubDir',
    remote_url=r'$RemoteUrl',
    app_root=Path(r'$src_root'),
)
print(res.get('summary', ''))
if not res.get('ok'):
    print(json.dumps(res.get('audit', {}), indent=2), file=sys.stderr)
    sys.exit(2)
"@

$utf8_nobom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($tmp_py, $py_code, $utf8_nobom)

try {
    & $py_exe $tmp_py

    if ($LASTEXITCODE -ne 0) {
        throw "GitHub sync or pre-push audit failed (exit $LASTEXITCODE)."
    }
} finally {
    Remove-Item -LiteralPath $tmp_py -Force -ErrorAction SilentlyContinue
}

if ($OpenDesktop) {
    $ghd = Get-ChildItem "$env:LOCALAPPDATA\GitHubDesktop" -Filter "GitHubDesktop.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName

    if ($ghd) {
        Start-Process -FilePath $ghd -ArgumentList "`"$GitHubDir`""
    }
}
