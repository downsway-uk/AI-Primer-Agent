<#
.SYNOPSIS
    One-command Windows 11 portable installer for AI Primer Agent.
    Run directly via:
      irm https://raw.githubusercontent.com/downsway-uk/AI-Primer-Agent/main/install.ps1 | iex
.PARAMETER InstallDir
    Target writable folder (default: $env:USERPROFILE\AI-Primer-Agent). No Admin rights required.
.PARAMETER NoLaunch
    Download and create shortcuts without immediately launching First-Run Setup.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = "",
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"

$RepoRawBase = "https://raw.githubusercontent.com/downsway-uk/AI-Primer-Agent/main"
$ExeUrl = "$RepoRawBase/AI_Primer_Agent.exe"

if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallDir = Join-Path $env:USERPROFILE "AI-Primer-Agent"
}

Write-Host ""
Write-Host "=== AI Primer Agent Installer (Windows 11) ===" -ForegroundColor Cyan
Write-Host "Repository : https://github.com/downsway-uk/AI-Primer-Agent"
Write-Host "Install Dir: $InstallDir"
Write-Host ""

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
$ExePath = Join-Path $InstallDir "AI_Primer_Agent.exe"
$TmpPath = "$ExePath.download"

Write-Host "[1/3] Downloading portable AI_Primer_Agent.exe..." -ForegroundColor Yellow
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Invoke-WebRequest -Uri $ExeUrl -OutFile $TmpPath -UseBasicParsing
Move-Item -LiteralPath $TmpPath -Destination $ExePath -Force

$SizeMB = [math]::Round((Get-Item -LiteralPath $ExePath).Length / 1MB, 2)
Write-Host "      Downloaded AI_Primer_Agent.exe ($SizeMB MB)." -ForegroundColor Green

Write-Host "[2/3] Creating Start Menu shortcut..." -ForegroundColor Yellow
try {
    $StartDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $ShortcutPath = Join-Path $StartDir "AI Primer Agent.lnk"
    $Wsh = New-Object -ComObject WScript.Shell
    $Sc = $Wsh.CreateShortcut($ShortcutPath)
    $Sc.TargetPath = $ExePath
    $Sc.WorkingDirectory = $InstallDir
    $Sc.Description = "AI Primer Agent - Portable AI Workspace for IT Administration & Small Projects"
    $Sc.Save()
    Write-Host "      Shortcut created: $ShortcutPath" -ForegroundColor Green
} catch {
    Write-Host "      Skipped Start Menu shortcut ($($_.Exception.Message))." -ForegroundColor DarkYellow
}

Write-Host "[3/3] Ready!" -ForegroundColor Green
if (-not $NoLaunch) {
    Write-Host "      Launching AI Primer Agent First-Run Setup..." -ForegroundColor Cyan
    Start-Process -FilePath $ExePath -WorkingDirectory $InstallDir
} else {
    Write-Host "      Run: `"$ExePath`"" -ForegroundColor Cyan
}
