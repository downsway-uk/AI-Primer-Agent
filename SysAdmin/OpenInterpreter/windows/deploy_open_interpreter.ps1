<#
.SYNOPSIS
    Deploy / repair / remove Open Interpreter on a Windows 11 target.

.DESCRIPTION
    Idempotent installer for the Open Interpreter console app. Verifies the
    installation, writes ~/.openinterpreter/config.toml from parameters, and
    injects the 'ai' wrapper function into the PowerShell profile with the
    Ollama VRAM-flush (keep_alive=0) behaviour. Never stores API keys.

.PARAMETER Model
    Default LLM model id (e.g. qwen3:32b-q4_K_M).

.PARAMETER BaseUrl
    Ollama / OpenAI-compatible base URL (default: Dell-XEON Network Ollama).

.PARAMETER Provider
    model_provider key name written to config.toml.

.PARAMETER Repair
    Re-write config.toml and wrapper without reinstalling.

.PARAMETER Uninstall
    Remove the 'ai' wrapper from the profile and optionally the config.

.EXAMPLE
    .\deploy_open_interpreter.ps1 -Model qwen3:32b-q4_K_M

.NOTES
    PowerShell 5.1 compatible, ASCII-safe. Run from the console over WinRM or
    locally on the target.
#>
[CmdletBinding()]
param(
    [string]$Model = "qwen3:32b-q4_K_M",
    [string]$BaseUrl = "http://192.168.0.16:11434/v1",
    [string]$Provider = "network_ollama",
    [string]$ProviderName = "Network Ollama",
    [switch]$Repair,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
function Write-Utf8NoBom {
    param([string]$Path, [string]$Content)

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content, $utf8)
}

$oi_dir = Join-Path $env:LOCALAPPDATA "Programs\Open Interpreter"
$oi_exe = Join-Path $oi_dir "bin\interpreter.exe"
$oi_home = Join-Path $env:USERPROFILE ".openinterpreter"
$config_path = Join-Path $oi_home "config.toml"
$profile_path = $PROFILE

Write-Host "=== Open Interpreter Windows Deploy ===" -ForegroundColor Cyan

# ---------------------------------------------------------------------------
# Uninstall path
# ---------------------------------------------------------------------------
if ($Uninstall) {
    if (Test-Path -LiteralPath $profile_path) {
        $content = Get-Content -LiteralPath $profile_path -Raw
        $pattern = "(?s)\r?\nfunction ai \{.*?\r?\n\}\r?\n"
        $new = $content -replace $pattern, ""
        if ($new -ne $content) {
            Write-Utf8NoBom -Path $profile_path -Content $new
            Write-Host "Removed 'ai' wrapper from profile." -ForegroundColor Green
        }
    }

    Write-Host "Uninstall complete (binary left in place; remove manually if desired)." -ForegroundColor Yellow
    return
}

# ---------------------------------------------------------------------------
# Install / verify
# ---------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $oi_exe)) {
    if ($Repair) {
        Write-Host "ERROR: interpreter.exe not found; cannot repair. Reinstall first." -ForegroundColor Red
        exit 1
    }

    Write-Host "Open Interpreter not found at $oi_dir." -ForegroundColor Yellow
    Write-Host "Install it first (e.g. via the official installer) or place the portable binary, then re-run with -Repair." -ForegroundColor Yellow
    exit 1
}

$version = & $oi_exe --version 2>$null
Write-Host "Found interpreter: $version" -ForegroundColor Green

# ---------------------------------------------------------------------------
# config.toml
# ---------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $oi_home)) {
    New-Item -ItemType Directory -Force -Path $oi_home | Out-Null
}

$config = @"
model_provider = "$Provider"
model = "$Model"
instructions = "Communicate strictly in plain text. When asked for current information, write and execute a script to query the configured web search endpoint."
suppress_unstable_features_warning = true

[model_providers.$Provider]
name = "$ProviderName"
base_url = "$BaseUrl"
wire_api = "chat"

[windows]
sandbox = "elevated"
"@

Write-Utf8NoBom -Path $config_path -Content $config
Write-Host "Wrote config.toml -> $config_path" -ForegroundColor Green

# ---------------------------------------------------------------------------
# PowerShell profile wrapper (ai function + VRAM flush)
# ---------------------------------------------------------------------------
$wrapper = @"

function ai {
    & "$oi_exe"
    Write-Host "`nUnloading Qwen from VRAM..." -ForegroundColor Cyan
    `$null = Invoke-RestMethod -Uri "$($BaseUrl -replace '/v1$', '')/api/generate" -Method Post -ContentType 'application/json' -Body '{"model": "$Model", "keep_alive": 0}' -ErrorAction SilentlyContinue
    Write-Host "VRAM unloaded." -ForegroundColor Green
}
"@

$existing = ""
if (Test-Path -LiteralPath $profile_path) {
    $existing = Get-Content -LiteralPath $profile_path -Raw
}

if ($existing -match "function ai \{") {
    if ($Repair) {
        $existing = $existing -replace "(?s)function ai \{.*?\r?\n\}", $wrapper.TrimStart()
        Write-Utf8NoBom -Path $profile_path -Content $existing
        Write-Host "Updated 'ai' wrapper in profile." -ForegroundColor Green
    }
    else {
        Write-Host "'ai' wrapper already present in profile; leaving as-is (use -Repair to overwrite)." -ForegroundColor Yellow
    }
}
else {
    Write-Utf8NoBom -Path $profile_path -Content ($existing + $wrapper)
    Write-Host "Injected 'ai' wrapper into profile." -ForegroundColor Green
}

Write-Host "=== Deploy complete ===" -ForegroundColor Cyan