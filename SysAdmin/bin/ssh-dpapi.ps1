<#
.SYNOPSIS
    Executes a non-interactive command on a remote macOS or Linux target using built-in
    Windows OpenSSH (ssh.exe) + SSH_ASKPASS + a temporary per-user Windows DPAPI
    encrypted credential (zero PuTTY, zero SSH keys stored on target, zero cleartext
    passwords in CLI/Cline).
.EXAMPLE
    .\ssh-dpapi.ps1 -HostAddress 192.168.1.130 -User frances -Command 'sw_vers; pwd'
.EXAMPLE
    .\ssh-dpapi.ps1 -HostAddress 192.168.1.50 -User admin -Port 22 -Command 'uname -a'
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$HostAddress,

    [Parameter(Mandatory = $true)]
    [string]$User,

    [Parameter(Mandatory = $true)]
    [string]$Command,

    [int]$Port = 22,

    [string]$SessionDir = "",

    [string]$SshExe = "",

    [int]$ConnectTimeoutSeconds = 10,

    [switch]$RawObject
)

$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"

function Get-SshSessionFilePath {
    param(
        [string]$TargetHost,
        [int]$TargetPort,
        [string]$TargetUser,
        [string]$BaseDir
    )

    $key_text = ($TargetHost.Trim().ToLowerInvariant() + "|" + $TargetPort + "|" + $TargetUser.Trim().ToLowerInvariant())
    $sha      = [System.Security.Cryptography.SHA256]::Create()

    try {
        $hash_bytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($key_text))
        $hash_hex   = ([System.BitConverter]::ToString($hash_bytes) -replace '-', '').Substring(0, 16).ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }

    return (Join-Path $BaseDir "ssh_session_${hash_hex}.xml")
}

function Format-Win32Arg {
    param(
        [string]$Value
    )

    if ($null -eq $Value) {
        return '""'
    }

    if (($Value.Length -gt 0) -and ($Value -notmatch '[\s"]')) {
        return $Value
    }

    $escaped = [System.Text.RegularExpressions.Regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [System.Text.RegularExpressions.Regex]::Replace($escaped, '(\\+)$', '$1$1')

    return '"' + $escaped + '"'
}

if ([string]::IsNullOrWhiteSpace($SshExe)) {
    $win_ssh = Join-Path $env:WINDIR "System32\OpenSSH\ssh.exe"

    if (Test-Path -LiteralPath $win_ssh) {
        $SshExe = $win_ssh
    } else {
        $cmd_ssh = Get-Command ssh.exe -ErrorAction SilentlyContinue

        if ($cmd_ssh) {
            $SshExe = $cmd_ssh.Source
        }

    }

}

if ([string]::IsNullOrWhiteSpace($SshExe) -or (-not (Test-Path -LiteralPath $SshExe))) {
    Write-Error "Built-in Windows OpenSSH client (ssh.exe) was not found."
    exit 1
}

$askpass_cmd = Join-Path $PSScriptRoot "ssh-askpass.cmd"

if (-not (Test-Path -LiteralPath $askpass_cmd)) {
    Write-Error "Missing ssh-askpass.cmd helper alongside ssh-dpapi.ps1 ('$askpass_cmd')."
    exit 1
}

if ([string]::IsNullOrWhiteSpace($SessionDir)) {
    $SessionDir = Join-Path $env:LOCALAPPDATA "Temp\SysAdmin_SSH"
}

$session_file = Get-SshSessionFilePath -TargetHost $HostAddress -TargetPort $Port -TargetUser $User -BaseDir $SessionDir

if (-not (Test-Path -LiteralPath $session_file)) {
    Write-Error "No active DPAPI SSH session found for $User@$HostAddress (port $Port). Run connect_macos_ssh.ps1 or connect_linux_ssh.ps1 first."
    exit 1
}

$session_obj = Import-Clixml -Path $session_file

if ([DateTime]::UtcNow -gt [DateTime]$session_obj.ExpiresUtc) {
    Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
    Write-Error "DPAPI SSH session for $User@$HostAddress expired. Re-run the connect script."
    exit 1
}

$known_hosts = Join-Path $SessionDir "known_hosts"

$ssh_arg_list = @(
    "-F", "NUL",
    "-T",
    "-o", "BatchMode=no",
    "-o", "PubkeyAuthentication=no",
    "-o", "PreferredAuthentications=keyboard-interactive,password",
    "-o", "NumberOfPasswordPrompts=1",
    "-o", "ConnectTimeout=$ConnectTimeoutSeconds",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "UserKnownHostsFile=$known_hosts",
    "-o", "LogLevel=ERROR",
    "-p", "$Port",
    "$User@$HostAddress",
    $Command
)

$formatted_args = ($ssh_arg_list | ForEach-Object { Format-Win32Arg -Value $_ }) -join " "

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName               = $SshExe
$psi.Arguments              = $formatted_args
$psi.UseShellExecute        = $false
$psi.RedirectStandardInput  = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError  = $true
$psi.CreateNoWindow         = $true

$psi.EnvironmentVariables["SSH_ASKPASS"]             = $askpass_cmd
$psi.EnvironmentVariables["SSH_ASKPASS_REQUIRE"]     = "force"
$psi.EnvironmentVariables["DISPLAY"]                 = "none"
$psi.EnvironmentVariables["SYSADMIN_SSH_SESSION_FILE"] = $session_file

$proc = New-Object System.Diagnostics.Process
$proc.StartInfo = $psi

[void]$proc.Start()
$proc.StandardInput.Close()

$stdout_task = $proc.StandardOutput.ReadToEndAsync()
$stderr_task = $proc.StandardError.ReadToEndAsync()

$proc.WaitForExit()

$result = [PSCustomObject]@{
    ExitCode = [int]$proc.ExitCode
    Stdout   = $stdout_task.GetAwaiter().GetResult()
    Stderr   = $stderr_task.GetAwaiter().GetResult()
}

if ($RawObject) {
    return $result
}

if (-not [string]::IsNullOrEmpty($result.Stdout)) {
    $stdout_trimmed = $result.Stdout.TrimEnd("`r", "`n")

    foreach ($line in ($stdout_trimmed -split "`r?`n")) {
        Write-Output $line
    }

}

if (-not [string]::IsNullOrEmpty($result.Stderr)) {
    [Console]::Error.Write($result.Stderr)
}

exit $result.ExitCode
