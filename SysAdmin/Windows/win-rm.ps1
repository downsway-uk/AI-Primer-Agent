<#
.SYNOPSIS
    Executes a PowerShell or Windows CLI (cmd.exe) command on a remote Windows Server
    or workstation over WinRM / PowerShell Remoting (ports 5985 HTTP / 5986 HTTPS).
.DESCRIPTION
    Supports Kerberos SSO (-UseCurrentUser) or a temporary per-user Windows DPAPI
    encrypted session credential created by connect_winrm.ps1 (no cleartext passwords
    on the command line or visible to Cline). Propagates remote stdout, stderr, and
    exact exit codes for both PowerShell and cmd.exe commands.
.EXAMPLE
    .\win-rm.ps1 -ComputerName SRV01.contoso.local -UseCurrentUser -Command 'Get-Service | Select-Object -First 10'
.EXAMPLE
    .\win-rm.ps1 -ComputerName 192.168.1.50 -User 'CONTOSO\admin' -Shell cmd -Command 'sc query w32time && whoami /priv'
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$ComputerName,

    [Parameter(Mandatory = $true)]
    [string]$Command,

    [ValidateSet("powershell", "cmd")]
    [string]$Shell = "powershell",

    [string]$User = "",

    [int]$Port = 0,

    [switch]$UseSSL,

    [switch]$UseCurrentUser,

    [ValidateSet("Default", "Kerberos", "Negotiate", "Basic")]
    [string]$Authentication = "Default",

    [switch]$SkipCertCheck,

    [string]$SessionDir = "",

    [switch]$RawObject
)

$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"

function Get-WinRmSessionFilePath {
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

    return (Join-Path $BaseDir "winrm_session_${hash_hex}.xml")
}

$effective_port = if ($Port -gt 0) { $Port } elseif ($UseSSL) { 5986 } else { 5985 }

if ([string]::IsNullOrWhiteSpace($SessionDir)) {
    $SessionDir = Join-Path $env:LOCALAPPDATA "Temp\SysAdmin_WinRM"
}

$credential = $null

if (-not $UseCurrentUser) {

    if ([string]::IsNullOrWhiteSpace($User)) {
        Write-Error "Provide -User '<username>' (matching your connect_winrm.ps1 session) or pass -UseCurrentUser for Kerberos SSO."
        exit 1
    }

    $session_file = Get-WinRmSessionFilePath -TargetHost $ComputerName -TargetPort $effective_port -TargetUser $User -BaseDir $SessionDir

    if (-not (Test-Path -Path $session_file)) {
        Write-Error "No active WinRM DPAPI session found for $User@$ComputerName (port $effective_port). Run connect_winrm.ps1 first."
        exit 1
    }

    $session_obj = Import-Clixml -Path $session_file

    if ([DateTime]::UtcNow -gt [DateTime]$session_obj.ExpiresUtc) {
        Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
        Write-Error "WinRM session credential for $User@$ComputerName expired. Re-run connect_winrm.ps1."
        exit 1
    }

    $credential = $session_obj.Credential
}

$invoke_params = @{
    ComputerName   = $ComputerName
    Port           = $effective_port
    Authentication = $Authentication
    ErrorAction    = "Stop"
}

if ($UseSSL) {
    $invoke_params["UseSSL"] = $true
}

if ($credential) {
    $invoke_params["Credential"] = $credential
}

if ($SkipCertCheck) {
    $invoke_params["SessionOption"] = New-PSSessionOption -SkipCACheck -SkipCNCheck -SkipRevocationCheck
}

$remote_runner = {
    param(
        [string]$RunShell,
        [string]$RunCommand
    )

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.UseShellExecute        = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError  = $true
    $psi.CreateNoWindow         = $true

    $temp_script = $null

    try {

        if ($RunShell -eq "cmd") {
            $psi.FileName  = "cmd.exe"
            $psi.Arguments = "/d /c " + $RunCommand
        } else {
            $wrapped = "`$ProgressPreference = 'SilentlyContinue'; `$LASTEXITCODE = 0`n$RunCommand`nif (`$LASTEXITCODE -and `$LASTEXITCODE -ne 0) { exit `$LASTEXITCODE }"
            $encoded = [System.Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($wrapped))

            $psi.FileName = "powershell.exe"

            if ($encoded.Length -le 28000) {
                $psi.Arguments = "-NoProfile -NonInteractive -InputFormat None -EncodedCommand $encoded"
            } else {
                $temp_script = Join-Path $env:TEMP ("sysadmin_winrm_" + [Guid]::NewGuid().ToString("N") + ".ps1")
                [System.IO.File]::WriteAllText($temp_script, $wrapped, (New-Object System.Text.UTF8Encoding($false)))
                $psi.Arguments = "-NoProfile -NonInteractive -InputFormat None -ExecutionPolicy Bypass -File `"$temp_script`""
            }

        }

        $proc = New-Object System.Diagnostics.Process
        $proc.StartInfo = $psi

        [void]$proc.Start()

        $stdout_task = $proc.StandardOutput.ReadToEndAsync()
        $stderr_task = $proc.StandardError.ReadToEndAsync()

        $proc.WaitForExit()

        return [PSCustomObject]@{
            ExitCode = [int]$proc.ExitCode
            Stdout   = $stdout_task.GetAwaiter().GetResult()
            Stderr   = $stderr_task.GetAwaiter().GetResult()
        }
    } finally {

        if ($temp_script -and (Test-Path -LiteralPath $temp_script)) {
            Remove-Item -LiteralPath $temp_script -Force -ErrorAction SilentlyContinue
        }

    }
}

try {
    $res = Invoke-Command @invoke_params -ScriptBlock $remote_runner -ArgumentList $Shell, $Command

    if ($RawObject) {
        return $res
    }

    if (-not [string]::IsNullOrEmpty($res.Stdout)) {
        $stdout_trimmed = $res.Stdout.TrimEnd("`r", "`n")

        foreach ($line in ($stdout_trimmed -split "`r?`n")) {
            Write-Output $line
        }

    }

    if (-not [string]::IsNullOrEmpty($res.Stderr)) {
        [Console]::Error.Write($res.Stderr)
    }

    exit [int]$res.ExitCode
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}

