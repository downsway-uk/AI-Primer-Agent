<#
.SYNOPSIS
    Establishes and verifies a WinRM / PowerShell Remoting connection to a remote
    Windows Server (2012 R2 - 2025) or Windows 10/11 workstation before starting Cline.
.DESCRIPTION
    WinRM remote pre-flight script:
      [1/5] Local WinRM client check, win-rm.ps1 presence, & TrustedHosts check
      [2/5] Network TCP port 5985/5986 reachability & WSMan endpoint probe
      [3/5] Credential setup: Kerberos SSO (-UseCurrentUser) or temporary per-user
            Windows DPAPI encrypted session file (no cleartext passwords in CLI/Cline)
      [4/5] Remote PowerShell, Administrator privilege enforcement, Windows CLI (cmd.exe),
            and exit-code/stderr verification via win-rm.ps1
      [5/5] Git Bash (VSCodium default terminal) win-rm.ps1 probe & Cline handoff prompt
    Pass -Disconnect to purge the temporary DPAPI session credential file when finished.
#>

param(
    [string]$ComputerName = "",
    [string]$User = "",
    [int]$Port = 0,
    [switch]$UseSSL,
    [switch]$UseCurrentUser,
    [ValidateSet("Default", "Kerberos", "Negotiate", "Basic")]
    [string]$Authentication = "Default",
    [switch]$SkipCertCheck,
    [bool]$RequireAdmin = $true,
    [int]$SessionTTLMinutes = 240,
    [string]$SessionDir = "",
    [switch]$Disconnect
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

function Invoke-NativeClean {
    param(
        [string]$FilePath,
        [string[]]$Arguments
    )

    $prev_pref = $ErrorActionPreference

    $ErrorActionPreference = "Continue"

    try {
        $output = & $FilePath @Arguments 2>&1

        $exit_code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev_pref
    }

    return [PSCustomObject]@{
        ExitCode = $exit_code
        Output   = ($output | Out-String).Trim()
    }
}

function Find-GitBashExecutable {
    $candidate_paths = @(
        "C:\Program Files\Git\bin\bash.exe",
        "C:\Program Files (x86)\Git\bin\bash.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Git\bin\bash.exe")
    )

    foreach ($path in $candidate_paths) {

        if (Test-Path -Path $path) {
            return $path
        }

    }

    return $null
}

function Test-TcpPortOpen {
    param(
        [string]$TargetHost,
        [int]$TargetPort,
        [int]$TimeoutMs = 5000
    )

    $tcp_client = New-Object System.Net.Sockets.TcpClient

    try {
        $async_result = $tcp_client.BeginConnect($TargetHost, $TargetPort, $null, $null)
        $connected    = $async_result.AsyncWaitHandle.WaitOne($TimeoutMs, $false)

        if (-not $connected) {
            return $false
        }

        $tcp_client.EndConnect($async_result)

        return $true
    } catch {
        return $false
    } finally {
        $tcp_client.Close()
    }
}

function Parse-KeyValueLines {
    param(
        [string]$Text
    )

    $map = @{}

    foreach ($raw_line in ($Text -split "`r?`n")) {
        $line = $raw_line.Trim()

        if ($line -match '^([A-Za-z0-9_]+)=(.*)$') {
            $map[$Matches[1]] = $Matches[2]
        }

    }

    return $map
}

try {
    $effective_port = if ($Port -gt 0) { $Port } elseif ($UseSSL) { 5986 } else { 5985 }

    if ([string]::IsNullOrWhiteSpace($SessionDir)) {
        $SessionDir = Join-Path $env:LOCALAPPDATA "Temp\SysAdmin_WinRM"
    }

    if ($Disconnect) {
        Write-Host "`n=== WinRM Session Disconnect / Credential Cleanup ===" -ForegroundColor Cyan

        if ((-not [string]::IsNullOrWhiteSpace($ComputerName)) -and (-not [string]::IsNullOrWhiteSpace($User))) {
            $target_file = Get-WinRmSessionFilePath -TargetHost $ComputerName -TargetPort $effective_port -TargetUser $User -BaseDir $SessionDir

            if (Test-Path -LiteralPath $target_file) {
                Remove-Item -LiteralPath $target_file -Force
                Write-Host "  [PASS] Removed temporary DPAPI session file for $User@$ComputerName (port $effective_port)." -ForegroundColor Green
            } else {
                Write-Host "  [INFO] No stored DPAPI session file found for $User@$ComputerName (port $effective_port)." -ForegroundColor DarkGray
            }

        } elseif (Test-Path -LiteralPath $SessionDir) {
            $files = @(Get-ChildItem -LiteralPath $SessionDir -Filter "winrm_session_*.xml" -ErrorAction SilentlyContinue)

            foreach ($file in $files) {
                Remove-Item -LiteralPath $file.FullName -Force
            }

            Write-Host "  [PASS] Purged $($files.Count) temporary WinRM DPAPI session file(s) from '$SessionDir'." -ForegroundColor Green
        } else {
            Write-Host "  [INFO] No WinRM session directory exists ('$SessionDir')." -ForegroundColor DarkGray
        }

        exit 0
    }

    Write-Host "`n=== Windows Remote Connection Pre-Flight (WinRM / PowerShell Remoting) ===" -ForegroundColor Cyan

    Write-Host "`n[1/5] Checking local WinRM client, win-rm.ps1 helper, and settings..." -ForegroundColor Cyan

    $win_rm_script = Join-Path $PSScriptRoot "win-rm.ps1"

    if (-not (Test-Path -Path $win_rm_script)) {
        throw "Missing win-rm.ps1 helper alongside connect_winrm.ps1 ('$win_rm_script')."
    }

    Write-Host "  [PASS] WinRM execution wrapper found: $win_rm_script" -ForegroundColor Green

    $winrm_svc = Get-Service -Name WinRM -ErrorAction SilentlyContinue

    if ($winrm_svc -and ($winrm_svc.Status -eq "Running")) {
        Write-Host "  [PASS] Local WinRM service is Running." -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Local WinRM service is not running (usually fine for outbound Kerberos; required if configuring TrustedHosts)." -ForegroundColor Yellow
    }

    $git_bash_exe = Find-GitBashExecutable

    if ($git_bash_exe) {
        Write-Host "  [PASS] Git Bash detected: $git_bash_exe" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Git Bash not found; Step [5/5] Git Bash probe will be skipped." -ForegroundColor DarkGray
    }

    if ([string]::IsNullOrWhiteSpace($ComputerName)) {
        $ComputerName = (Read-Host "`nWindows Target Hostname (FQDN preferred for Kerberos) or IP").Trim()
    }

    if ([string]::IsNullOrWhiteSpace($ComputerName)) {
        throw "ComputerName is required."
    }

    if ((-not $PSBoundParameters.ContainsKey("UseSSL")) -and (-not $PSBoundParameters.ContainsKey("Port"))) {
        $ssl_reply = (Read-Host "Use HTTPS/SSL for WinRM? [y/N]").Trim()

        if ($ssl_reply -match '^[Yy]') {
            $UseSSL = $true

            if (-not $PSBoundParameters.ContainsKey("SkipCertCheck")) {
                $skip_reply = (Read-Host "Skip self-signed SSL certificate checks? [y/N]").Trim()

                if ($skip_reply -match '^[Yy]') {
                    $SkipCertCheck = $true
                }

            }

        }

    }

    $default_port = if ($UseSSL) { 5986 } else { 5985 }

    if ($Port -le 0) {
        $port_input = (Read-Host "WinRM Port (Enter for $default_port)").Trim()

        if ([string]::IsNullOrWhiteSpace($port_input)) {
            $effective_port = $default_port
        } elseif (($port_input -match '^\d+$') -and ([int]$port_input -ge 1) -and ([int]$port_input -le 65535)) {
            $effective_port = [int]$port_input
        } else {
            throw "Invalid TCP port '$port_input' (must be 1-65535)."
        }

    } else {
        $effective_port = $Port
    }

    if (-not $UseCurrentUser) {

        if ([string]::IsNullOrWhiteSpace($User)) {
            Write-Host "  [INFO] Enter Admin username (e.g. 'DOMAIN\\Administrator', 'admin@domain.com', or local 'Administrator')," -ForegroundColor DarkGray
            Write-Host "         or leave blank to use current Windows logon (Kerberos SSO)." -ForegroundColor DarkGray

            $entered_user = (Read-Host "Windows Admin Username (blank = Current User SSO)").Trim()

            if ([string]::IsNullOrWhiteSpace($entered_user)) {
                $UseCurrentUser = $true
            } else {
                $User = $entered_user
            }

        }

    }

    $is_ip_target = ($ComputerName -match '^\d{1,3}(\.\d{1,3}){3}$') -or ($ComputerName -match ':')

    if ($is_ip_target -and (-not $UseSSL)) {
        Write-Host "  [INFO] Connecting by IP over HTTP ($effective_port) uses NTLM, which requires '$ComputerName' in local TrustedHosts (or use -UseSSL on 5986)." -ForegroundColor Yellow

        $trusted = (Get-Item -Path "WSMan:\localhost\Client\TrustedHosts" -ErrorAction SilentlyContinue).Value

        if ([string]::IsNullOrWhiteSpace($trusted)) {
            Write-Host "  [HINT] Local TrustedHosts is empty. To allow this IP in elevated PowerShell:" -ForegroundColor DarkGray
            Write-Host "         Set-Item WSMan:\localhost\Client\TrustedHosts -Value '$ComputerName' -Concatenate -Force" -ForegroundColor DarkGray
        } else {
            Write-Host "  [INFO] Current local TrustedHosts: $trusted" -ForegroundColor DarkGray
        }

    }

    Write-Host "`n[2/5] Checking WinRM TCP port $effective_port on $ComputerName..." -ForegroundColor Cyan

    $tcp_open = Test-TcpPortOpen -TargetHost $ComputerName -TargetPort $effective_port -TimeoutMs 5000

    if (-not $tcp_open) {
        Write-Host "  [HINT] On Windows 10/11 or Server target (elevated PowerShell): Enable-PSRemoting -Force" -ForegroundColor Yellow
        Write-Host "  [HINT] Windows Server 2012 R2+ enables WinRM (5985) by default; verify Windows Firewall allows port $effective_port." -ForegroundColor Yellow
        Write-Host "  [HINT] For workgroup local admins (non-built-in Administrator), target may also need:" -ForegroundColor DarkGray
        Write-Host "         Set-ItemProperty HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System -Name LocalAccountTokenFilterPolicy -Value 1" -ForegroundColor DarkGray
        throw "WinRM TCP port $effective_port is not reachable on $ComputerName."
    }

    Write-Host "  [PASS] WinRM TCP port $effective_port is open on $ComputerName." -ForegroundColor Green

    Write-Host "`n[3/5] Preparing WinRM authentication..." -ForegroundColor Cyan

    $session_file = ""

    if ($UseCurrentUser) {
        Write-Host "  [PASS] Using current Windows logon credentials (Kerberos SSO; no credential file written)." -ForegroundColor Green
    } else {

        if (-not (Test-Path -LiteralPath $SessionDir)) {
            New-Item -ItemType Directory -Path $SessionDir -Force | Out-Null
        }

        $session_file = Get-WinRmSessionFilePath -TargetHost $ComputerName -TargetPort $effective_port -TargetUser $User -BaseDir $SessionDir

        $need_prompt = $true

        if (Test-Path -LiteralPath $session_file) {
            $existing_obj = Import-Clixml -Path $session_file -ErrorAction SilentlyContinue

            if ($existing_obj -and ([DateTime]::UtcNow -lt [DateTime]$existing_obj.ExpiresUtc)) {
                $exp_local   = $existing_obj.ExpiresUtc.ToLocalTime().ToString('HH:mm:ss')
                $reuse_reply = (Read-Host "  Active DPAPI WinRM session exists for $User@$ComputerName (expires $exp_local). Reuse? [Y/n]").Trim()

                if ([string]::IsNullOrWhiteSpace($reuse_reply) -or ($reuse_reply -match '^[Yy]')) {
                    $need_prompt = $false
                    Write-Host "  [PASS] Reusing active per-user DPAPI session credential for $User@$ComputerName (expires $exp_local)." -ForegroundColor Green
                } else {
                    Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
                }

            } else {
                Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
            }

        }

        if ($need_prompt) {
            Write-Host "  Prompting for password for $User@$ComputerName (encrypted per-user with Windows DPAPI; never shown to Cline)..." -ForegroundColor Yellow

            $secure_pw = Read-Host -Prompt "Password for $User" -AsSecureString
            $cred      = New-Object System.Management.Automation.PSCredential($User, $secure_pw)

            $session_payload = [PSCustomObject]@{
                ComputerName = $ComputerName
                Port         = $effective_port
                User         = $User
                CreatedUtc   = [DateTime]::UtcNow
                ExpiresUtc   = [DateTime]::UtcNow.AddMinutes($SessionTTLMinutes)
                Credential   = $cred
            }

            $session_payload | Export-Clixml -Path $session_file -Force

            Write-Host "  [PASS] Saved temporary DPAPI-encrypted session credential (TTL: ${SessionTTLMinutes}m)." -ForegroundColor Green
        }

    }

    Write-Host "`n[4/5] Verifying remote PowerShell, Windows CLI (cmd.exe), and Administrator privileges via win-rm.ps1..." -ForegroundColor Cyan

    $rm_common = @{
        ComputerName   = $ComputerName
        Port           = $effective_port
        Authentication = $Authentication
        SessionDir     = $SessionDir
        RawObject      = $true
    }

    if ($UseSSL) {
        $rm_common["UseSSL"] = $true
    }

    if ($UseCurrentUser) {
        $rm_common["UseCurrentUser"] = $true
    } else {
        $rm_common["User"] = $User
    }

    if ($SkipCertCheck) {
        $rm_common["SkipCertCheck"] = $true
    }

    # 4a. Identity, OS, PS version, and elevated Administrator check
    $ps_probe = @'
$os = Get-CimInstance Win32_OperatingSystem
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$pr = New-Object Security.Principal.WindowsPrincipal($id)
$adm = $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$admin_read_ok = $false
try {
    $null = & sc.exe sdshow WinRM 2>$null
    if ($LASTEXITCODE -eq 0) { $admin_read_ok = $true }
} catch {}
Write-Output ("HOST=" + $env:COMPUTERNAME)
Write-Output ("USER=" + $id.Name)
Write-Output ("OS=" + $os.Caption + " (" + $os.Version + ")")
Write-Output ("PSVER=" + $PSVersionTable.PSVersion.ToString())
Write-Output ("ISADMIN=" + $adm)
Write-Output ("ADMINPROBE=" + $admin_read_ok)
Write-Output ("PWD=" + (Get-Location).Path)
'@

    $probe_res = & $win_rm_script @rm_common -Shell "powershell" -Command $ps_probe

    if ($probe_res.ExitCode -ne 0) {
        throw "win-rm.ps1 identity probe failed (exit $($probe_res.ExitCode)): $($probe_res.Stderr) $($probe_res.Stdout)"
    }

    $id_map = Parse-KeyValueLines -Text $probe_res.Stdout

    $remote_host      = if ($id_map.ContainsKey("HOST"))       { $id_map["HOST"] }       else { "unknown" }
    $remote_user      = if ($id_map.ContainsKey("USER"))       { $id_map["USER"] }       else { "unknown" }
    $remote_os        = if ($id_map.ContainsKey("OS"))         { $id_map["OS"] }         else { "Windows" }
    $remote_psver     = if ($id_map.ContainsKey("PSVER"))      { $id_map["PSVER"] }      else { "unknown" }
    $remote_admin     = if ($id_map.ContainsKey("ISADMIN"))    { $id_map["ISADMIN"] }    else { "False" }
    $remote_adm_probe = if ($id_map.ContainsKey("ADMINPROBE")) { $id_map["ADMINPROBE"] } else { "False" }
    $remote_pwd       = if ($id_map.ContainsKey("PWD"))        { $id_map["PWD"] }        else { "unknown" }

    Write-Host "  [PASS] Target identity : HOST=$remote_host USER=$remote_user OS=$remote_os" -ForegroundColor Green
    Write-Host "  [PASS] Remote PS / PWD : WindowsPowerShell=$remote_psver | $remote_pwd" -ForegroundColor Green

    if ($remote_admin -eq "True") {
        Write-Host "  [PASS] Admin privileges: ELEVATED (Administrators role active; admin probe=$remote_adm_probe)." -ForegroundColor Green
    } else {
        Write-Host "  [WARN] Admin privileges: NOT ELEVATED (ISADMIN=$remote_admin)." -ForegroundColor Red

        if ($RequireAdmin) {
            throw "Administrator privileges are required (-RequireAdmin is True), but '$remote_user' is not elevated."
        }

    }

    # 4b. Windows CLI (cmd.exe) execution probe
    $cmd_res = & $win_rm_script @rm_common -Shell "cmd" -Command "ver && whoami"

    if (($cmd_res.ExitCode -ne 0) -or ([string]::IsNullOrWhiteSpace($cmd_res.Stdout))) {
        throw "Windows CLI (cmd.exe) probe failed (exit $($cmd_res.ExitCode)): $($cmd_res.Stderr) $($cmd_res.Stdout)"
    }

    $cmd_summary = ($cmd_res.Stdout -split "`r?`n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join " | "

    Write-Host "  [PASS] Windows CLI     : $cmd_summary" -ForegroundColor Green

    # 4c. Non-zero exit-code and stderr propagation check
    $rc_cmd = "[Console]::Error.WriteLine('WINRM_STDERR_PROBE'); Write-Output 'WINRM_EXIT_PROBE'; exit 42"
    $rc_res = & $win_rm_script @rm_common -Shell "powershell" -Command $rc_cmd

    if (($rc_res.ExitCode -ne 42) -or ($rc_res.Stdout -notmatch 'WINRM_EXIT_PROBE') -or ($rc_res.Stderr -notmatch 'WINRM_STDERR_PROBE')) {
        throw "Exit-code/stderr propagation check failed (expected exit 42 + WINRM_EXIT_PROBE + WINRM_STDERR_PROBE; got exit $($rc_res.ExitCode), stdout='$($rc_res.Stdout)', stderr='$($rc_res.Stderr)')."
    }

    Write-Host "  [PASS] Exit/stderr     : Remote exit code 42 and stderr propagated cleanly via win-rm.ps1." -ForegroundColor Green

    Write-Host "`n[5/5] Verifying Git Bash (VSCodium default terminal) -> win-rm.ps1 execution..." -ForegroundColor Cyan

    $bash_safe_host   = $ComputerName -replace "'", "'\''"
    $bash_safe_user   = $User -replace "'", "'\''"
    $bash_safe_script = $win_rm_script -replace "'", "'\''"

    $ps_safe_host = $ComputerName -replace "'", "''"
    $ps_safe_user = $User -replace "'", "''"

    $extra_flags = "-Port $effective_port"

    if ($UseSSL) {
        $extra_flags += " -UseSSL"
    }

    if ($SkipCertCheck) {
        $extra_flags += " -SkipCertCheck"
    }

    if ($Authentication -ne "Default") {
        $extra_flags += " -Authentication $Authentication"
    }

    if ($UseCurrentUser) {
        $auth_flag_bash = "-UseCurrentUser"
        $auth_flag_ps   = "-UseCurrentUser"
    } else {
        $auth_flag_bash = "-User '$bash_safe_user'"
        $auth_flag_ps   = "-User '$ps_safe_user'"
    }

    if ($git_bash_exe) {
        $bash_cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -ComputerName '$bash_safe_host' $auth_flag_bash $extra_flags -Command 'Write-Output GITBASH_WINRM_OK; Write-Output `$env:COMPUTERNAME'"
        $bash_res = Invoke-NativeClean -FilePath $git_bash_exe -Arguments @("-c", $bash_cmd)

        if (($bash_res.ExitCode -ne 0) -or ($bash_res.Output -notmatch 'GITBASH_WINRM_OK')) {
            throw "Git Bash -> win-rm.ps1 probe failed (exit $($bash_res.ExitCode)): $($bash_res.Output)"
        }

        $bash_summary = ($bash_res.Output -split "`r?`n") -join " | "

        Write-Host "  [PASS] Git Bash -> win-rm.ps1 verified ($bash_summary)." -ForegroundColor Green
    } else {
        Write-Host "  [SKIP] Git Bash executable not detected on this machine." -ForegroundColor Yellow
    }

    Write-Host "`n=== READY FOR CLINE (WinRM Connected & Verified) ===" -ForegroundColor Cyan
    Write-Host "Use WinRM (win-rm.ps1) for Windows target $ComputerName (port $effective_port, auth=$(if ($UseCurrentUser) { 'CurrentUser SSO' } else { $User }))." -ForegroundColor White
    Write-Host "Detected target: $remote_host ($remote_os, PS=$remote_psver, Admin=$remote_admin, pwd=$remote_pwd)." -ForegroundColor White
    Write-Host "Do NOT prompt for or embed passwords in commands; win-rm.ps1 uses Kerberos SSO or the per-user DPAPI session." -ForegroundColor White
    Write-Host "If Cline terminal is Git Bash (VSCodium default):" -ForegroundColor Cyan
    Write-Host "  PowerShell : powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -ComputerName '$bash_safe_host' $auth_flag_bash $extra_flags -Command '<powershell>'" -ForegroundColor Yellow
    Write-Host "  Windows CLI: powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -ComputerName '$bash_safe_host' $auth_flag_bash $extra_flags -Shell cmd -Command '<cmd>'" -ForegroundColor Yellow
    Write-Host "If Cline terminal is PowerShell:" -ForegroundColor Cyan
    Write-Host "  PowerShell : & '$win_rm_script' -ComputerName '$ps_safe_host' $auth_flag_ps $extra_flags -Command '<powershell>'" -ForegroundColor Yellow
    Write-Host "  Windows CLI: & '$win_rm_script' -ComputerName '$ps_safe_host' $auth_flag_ps $extra_flags -Shell cmd -Command '<cmd>'" -ForegroundColor Yellow

    if (-not $UseCurrentUser) {
        Write-Host "When finished, purge the temporary DPAPI credential file:" -ForegroundColor Cyan
        Write-Host "  & '$PSCommandPath' -Disconnect -ComputerName '$ps_safe_host' -User '$ps_safe_user' -Port $effective_port" -ForegroundColor DarkGray
    }

    Write-Host "Start with read-only diagnostics only, truncate output at the source, and log findings under Tasks/." -ForegroundColor White
    Write-Host "====================================================`n" -ForegroundColor Cyan
    exit 0
} catch {
    Write-Host "`n[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

