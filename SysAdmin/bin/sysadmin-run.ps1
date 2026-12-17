<#
.SYNOPSIS
    Unified multi-target SysAdmin command dispatcher for Cline (Windows, Linux, macOS).
    Routes commands by short target alias (max 10 alnum) across WinRM and Native SSH DPAPI
    without exposing passwords to Cline or the internet.
.EXAMPLE
    .\sysadmin-run.ps1 -List
.EXAMPLE
    .\sysadmin-run.ps1 -Target srvdc01 -Command 'Get-Service | Select-Object -First 10'
.EXAMPLE
    .\sysadmin-run.ps1 -Target srvdc01 -Shell cmd -Command 'sc query w32time'
.EXAMPLE
    .\sysadmin-run.ps1 -Target deb42 -Command 'df -h'
#>

param(
    [string]$Target = "",
    [string]$Command = "",
    [ValidateSet("default", "powershell", "pwsh", "cmd")]
    [string]$Shell = "default",
    [switch]$List,
    [switch]$AllowSensitive
)

$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"

$sysadmin_root   = Split-Path -Path $PSScriptRoot -Parent
$sessions_file = Join-Path $env:LOCALAPPDATA "Temp\SysAdmin_Sessions\active_targets.json"

function Get-ActiveTargets {

    if (-not (Test-Path -LiteralPath $sessions_file)) {
        return @()
    }

    $raw = Get-Content -LiteralPath $sessions_file -Raw -ErrorAction SilentlyContinue

    if ([string]::IsNullOrWhiteSpace($raw)) {
        return @()
    }

    $parsed = $raw | ConvertFrom-Json

    if ($null -eq $parsed) {
        return @()
    }

    return @($parsed)
}

function Test-IsCloudLlmActive {
    $global_path = Join-Path $env:USERPROFILE ".cline\data\globalState.json"

    if (-not (Test-Path -LiteralPath $global_path)) {
        return $false
    }

    try {
        $gs       = Get-Content -LiteralPath $global_path -Raw | ConvertFrom-Json
        $provider = if ($gs.actModeApiProvider) { $gs.actModeApiProvider } else { $gs.apiProvider }

        if ($provider -in @("openai", "ollama", "lmstudio")) {
            $url = [string]$gs.openAiBaseUrl

            if ($url -match '^https?://(127\.0\.0\.1|localhost|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)') {
                return $false
            }

        }

        return ($provider -ne "ollama")
    } catch {
        return $false
    }
}

function Request-GuiApproval {
    param(
        [object]$Entry,
        [string]$RunShell,
        [string]$RunCmd
    )

    Add-Type -AssemblyName System.Windows.Forms

    $msg = "Target  : $($Entry.alias) ($($Entry.os) via $($Entry.protocol))`r`n" +
           "Host    : $($Entry.user)@$($Entry.host):$($Entry.port)`r`n" +
           "Shell   : $RunShell`r`n`r`n" +
           "Command :`r`n$RunCmd`r`n`r`n" +
           "Approve execution on remote target?"

    $res = [System.Windows.Forms.MessageBox]::Show(
        $msg,
        "SysAdmin Hub - Approve Remote Command",
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Warning,
        [System.Windows.Forms.MessageBoxDefaultButton]::Button2,
        [System.Windows.Forms.MessageBoxOptions]::DefaultDesktopOnly
    )

    return ($res -eq [System.Windows.Forms.DialogResult]::Yes)
}

$targets = @(Get-ActiveTargets)

if ($List) {

    if ($targets.Count -eq 0) {
        Write-Output "No active SysAdmin targets. Launch sysadmin_connect.ps1 to connect."
        exit 0
    }

    foreach ($t in $targets) {
        Write-Output ("ALIAS={0} | OS={1} | PROTO={2} | HOST={3}:{4} | USER={5} | ADMIN={6} | DETECTED={7}" -f $t.alias, $t.os, $t.protocol, $t.host, $t.port, $t.user, $t.admin, $t.detected_os)
    }

    exit 0
}

if ([string]::IsNullOrWhiteSpace($Target) -or [string]::IsNullOrWhiteSpace($Command)) {
    [Console]::Error.WriteLine("Usage: sysadmin-run.ps1 -Target <alias> [-Shell powershell|pwsh|cmd] -Command '<cmd>' (or -List)")
    exit 1
}

$entry = $targets | Where-Object { $_.alias -ieq $Target.Trim() } | Select-Object -First 1

if (-not $entry) {
    $avail = ($targets | ForEach-Object { $_.alias }) -join ", "
    [Console]::Error.WriteLine("Unknown target alias '$Target'. Active targets: $(if ($avail) { $avail } else { 'none' }).")
    exit 1
}

if ((-not $AllowSensitive) -and (Test-IsCloudLlmActive)) {
    $secret_rx = '(/etc/shadow|id_rsa|id_ed25519|secrets\.json|ntds\.dit|reg\s+save\s+.*\\sam|vaultcmd|find-generic-password|wp-config\.php)'

    if ($Command -match $secret_rx) {
        [Console]::Error.WriteLine("BLOCKED: Cloud LLM is active and command targets sensitive credential material. Switch to a local LLM (Jan/Ollama) or run manually.")
        exit 2
    }

}

$eff_shell = if ($Shell -eq "default") { if ($entry.os -eq "Windows") { "powershell" } else { "posix" } } else { $Shell }

if ($env:SYSADMIN_GUI_APPROVAL -eq "1") {

    if (-not (Request-GuiApproval -Entry $entry -RunShell $eff_shell -RunCmd $Command)) {
        [Console]::Error.WriteLine("DENIED by user in SysAdmin Hub approval dialog.")
        exit 126
    }

}

switch ($entry.protocol) {

    "winrm" {
        $win_rm       = Join-Path $sysadmin_root "Windows\win-rm.ps1"
        $rm_cmd_shell = if ($eff_shell -eq "cmd") { "cmd" } else { "powershell" }

        $rm_args = @{
            ComputerName = $entry.host
            Port         = [int]$entry.port
            Shell        = $rm_cmd_shell
            Command      = $Command
        }

        if ($entry.use_ssl)          { $rm_args["UseSSL"]         = $true }
        if ($entry.skip_cert_check)  { $rm_args["SkipCertCheck"]  = $true }
        if ($entry.use_current_user) { $rm_args["UseCurrentUser"] = $true } else { $rm_args["User"] = $entry.user }

        & $win_rm @rm_args
        exit $LASTEXITCODE
    }

    "ssh-dpapi" {
        $ssh_dpapi = Join-Path $PSScriptRoot "ssh-dpapi.ps1"
        $run_cmd   = $Command

        if ($entry.os -eq "Windows") {

            if ($eff_shell -eq "cmd") {
                $cb64 = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
                $wps  = "`$ProgressPreference='SilentlyContinue'; `$c=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('$cb64')); & cmd.exe /d /c `$c; exit `$LASTEXITCODE"
                $exe  = "powershell"
            } else {
                $wps  = "`$ProgressPreference='SilentlyContinue'; `$LASTEXITCODE=0`n$Command`nif (`$LASTEXITCODE -and `$LASTEXITCODE -ne 0) { exit `$LASTEXITCODE }"
                $exe  = if ($eff_shell -eq "pwsh") { "pwsh" } else { "powershell" }
            }

            $eb64    = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($wps))
            $run_cmd = "$exe -NoProfile -NonInteractive -InputFormat None -EncodedCommand $eb64"
        }

        & $ssh_dpapi -HostAddress $entry.host -User $entry.user -Port ([int]$entry.port) -Command $run_cmd
        exit $LASTEXITCODE
    }

    default {
        [Console]::Error.WriteLine("Unsupported protocol '$($entry.protocol)' for target '$($entry.alias)'.")
        exit 1
    }
}

