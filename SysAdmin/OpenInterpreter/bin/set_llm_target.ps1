<#
.SYNOPSIS
    Change the LLM Server/Model used by a local Open Interpreter instance.

.DESCRIPTION
    Rewrites the model_provider / model / base_url keys in ~/.openinterpreter/config.toml.
    Supports --list to show current settings and --rollback to restore the previous
    config (saved as config.toml.bak before each change). Never stores API keys.

.PARAMETER Model
    New model id (e.g. qwen3:32b-q4_K_M).

.PARAMETER BaseUrl
    New base URL (e.g. http://192.168.0.16:11434/v1).

.PARAMETER Provider
    model_provider key name (default: network_ollama).

.PARAMETER List
    Show the current model/provider/base_url and exit.

.PARAMETER Rollback
    Restore config.toml from config.toml.bak and exit.

.EXAMPLE
    .\set_llm_target.ps1 -Model llama3.1:8b -BaseUrl http://192.168.0.20:11434/v1
#>
[CmdletBinding()]
param(
    [string]$Model,
    [string]$BaseUrl,
    [string]$Provider = "network_ollama",
    [switch]$List,
    [switch]$Rollback
)

$ErrorActionPreference = "Stop"

$config_path = Join-Path $env:USERPROFILE ".openinterpreter\config.toml"
$backup_path = "${config_path}.bak"

function Write-Utf8NoBom {
    param([string]$Path, [string]$Content)

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content, $utf8)
}

if (-not (Test-Path -LiteralPath $config_path)) {
    Write-Host "ERROR: config.toml not found at $config_path. Deploy first." -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------
if ($Rollback) {
    if (Test-Path -LiteralPath $backup_path) {
        Copy-Item -LiteralPath $backup_path -Destination $config_path -Force
        Write-Host "Rolled back config.toml from backup." -ForegroundColor Green
    }
    else {
        Write-Host "No backup found at $backup_path." -ForegroundColor Yellow
    }

    return
}

# ---------------------------------------------------------------------------
# List current settings
# ---------------------------------------------------------------------------
$current = Get-Content -LiteralPath $config_path -Raw

if ($List -and -not $Model -and -not $BaseUrl) {
    Write-Host "Current Open Interpreter LLM settings:" -ForegroundColor Cyan
    if ($current -match '(?m)^model_provider\s*=\s*"([^"]+)"') { Write-Host "  provider : $($Matches[1])" }
    if ($current -match '(?m)^model\s*=\s*"([^"]+)"') { Write-Host "  model    : $($Matches[1])" }
    if ($current -match '(?m)^base_url\s*=\s*"([^"]+)"') { Write-Host "  base_url : $($Matches[1])" }

    return
}

if (-not $Model -or -not $BaseUrl) {
    Write-Host "ERROR: -Model and -BaseUrl are required (or use -List / -Rollback)." -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------------------
# Apply change (backup first)
# ---------------------------------------------------------------------------
Copy-Item -LiteralPath $config_path -Destination $backup_path -Force

$new = $current
if ($new -match '(?m)^model_provider\s*=\s*"[^"]+"') {
    $new = $new -replace '(?m)^model_provider\s*=\s*"[^"]+"', "model_provider = `"$Provider`""
}

if ($new -match '(?m)^model\s*=\s*"[^"]+"') {
    $new = $new -replace '(?m)^model\s*=\s*"[^"]+"', "model = `"$Model`""
}

if ($new -match '(?m)^base_url\s*=\s*"[^"]+"') {
    $new = $new -replace '(?m)^base_url\s*=\s*"[^"]+"', "base_url = `"$BaseUrl`""
}

Write-Utf8NoBom -Path $config_path -Content $new
Write-Host "Updated LLM -> model=$Model provider=$Provider base_url=$BaseUrl" -ForegroundColor Green
Write-Host "Previous config saved to $backup_path (use -Rollback to restore)." -ForegroundColor Yellow