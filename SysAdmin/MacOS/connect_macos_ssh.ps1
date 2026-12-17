<#
.SYNOPSIS
    Default (PuTTY-free) macOS remote connection pre-flight script using built-in
    Windows OpenSSH (ssh.exe) + SSH_ASKPASS + a temporary per-user Windows DPAPI
    encrypted credential (zero SSH keys stored on the target Mac).
.DESCRIPTION
    6-step macOS pre-flight script:
      [1/6] Local Windows ssh.exe, ssh-dpapi.ps1 / ssh-askpass.cmd, and Git Bash checks
      [2/6] Network TCP port reachability with macOS Tahoe Remote Login / Firewall hints
      [3/6] Temporary per-user Windows DPAPI credential setup (auto-expires + -Disconnect purge)
      [4/6] Remote macOS/Unix CLI verification (identity, PATH, pipelines, exit codes/stderr,
            read-only admin/sudo/log visibility, and Remote Login FDA probe)
      [5/6] Git Bash (VSCodium default terminal) -> ssh-dpapi.ps1 end-to-end probe
      [6/6] Final connection confirmation (pwd) & macOS sleep prevention (caffeinate)
    Pass -Disconnect to purge temporary DPAPI session credentials when finished.
#>

param(
    [string]$HostAddress = "",
    [string]$User = "",
    [int]$Port = 0,
    [int]$KeepAwakeSeconds = 3600,
    [int]$SessionTTLMinutes = 240,
    [string]$SessionDir = "",
    [switch]$OpenInteractiveTerminal,
    [switch]$Disconnect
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

function Find-WindowsSshExecutable {
    $win_ssh = Join-Path $env:WINDIR "System32\OpenSSH\ssh.exe"

    if (Test-Path -LiteralPath $win_ssh) {
        return $win_ssh
    }

    $cmd_ssh = Get-Command ssh.exe -ErrorAction SilentlyContinue

    if ($cmd_ssh) {
        return $cmd_ssh.Source
    }

    return $null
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
    if ([string]::IsNullOrWhiteSpace($SessionDir)) {
        $SessionDir = Join-Path $env:LOCALAPPDATA "Temp\SysAdmin_SSH"
    }

    if ($Disconnect) {
        Write-Host "`n=== Native SSH DPAPI Session Disconnect / Cleanup ===" -ForegroundColor Cyan

        if ((-not [string]::IsNullOrWhiteSpace($HostAddress)) -and (-not [string]::IsNullOrWhiteSpace($User))) {
            $disc_port   = if ($Port -gt 0) { $Port } else { 22 }
            $target_file = Get-SshSessionFilePath -TargetHost $HostAddress -TargetPort $disc_port -TargetUser $User -BaseDir $SessionDir

            if (Test-Path -LiteralPath $target_file) {
                Remove-Item -LiteralPath $target_file -Force
                Write-Host "  [PASS] Removed temporary DPAPI SSH session file for $User@$HostAddress (port $disc_port)." -ForegroundColor Green
            } else {
                Write-Host "  [INFO] No stored DPAPI SSH session file found for $User@$HostAddress (port $disc_port)." -ForegroundColor DarkGray
            }

        } elseif (Test-Path -LiteralPath $SessionDir) {
            $files = @(Get-ChildItem -LiteralPath $SessionDir -Filter "ssh_session_*.xml" -ErrorAction SilentlyContinue)

            foreach ($file in $files) {
                Remove-Item -LiteralPath $file.FullName -Force
            }

            Write-Host "  [PASS] Purged $($files.Count) temporary DPAPI SSH session file(s) from '$SessionDir'." -ForegroundColor Green
        } else {
            Write-Host "  [INFO] No DPAPI SSH session directory exists ('$SessionDir')." -ForegroundColor DarkGray
        }

        exit 0
    }

    Write-Host "`n=== macOS Remote Connection Pre-Flight (Default: Native ssh.exe + DPAPI) ===" -ForegroundColor Cyan

    Write-Host "`n[1/6] Checking built-in Windows OpenSSH, ssh-dpapi.ps1 helper, and Git Bash..." -ForegroundColor Cyan

    $ssh_exe = Find-WindowsSshExecutable

    if (-not $ssh_exe) {
        throw "Built-in Windows OpenSSH client (ssh.exe) was not found."
    }

    $ver_res   = Invoke-NativeClean -FilePath $ssh_exe -Arguments @("-V")
    $ver_first = ($ver_res.Output -split "`r?`n")[0]

    Write-Host "  [PASS] Windows OpenSSH found : $ssh_exe ($ver_first)" -ForegroundColor Green

    $sysadmin_root      = Split-Path -Path $PSScriptRoot -Parent
    $ssh_dpapi_script = Join-Path $sysadmin_root "bin\ssh-dpapi.ps1"
    $askpass_cmd      = Join-Path $sysadmin_root "bin\ssh-askpass.cmd"

    if ((-not (Test-Path -LiteralPath $ssh_dpapi_script)) -or (-not (Test-Path -LiteralPath $askpass_cmd))) {
        throw "Missing ssh-dpapi.ps1 or ssh-askpass.cmd under '$sysadmin_root\bin'."
    }

    Write-Host "  [PASS] DPAPI SSH helper found: $ssh_dpapi_script" -ForegroundColor Green

    $git_bash_exe = Find-GitBashExecutable

    if ($git_bash_exe) {
        Write-Host "  [PASS] Git Bash detected     : $git_bash_exe" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Git Bash not found; Step [5/6] Git Bash probe will be skipped." -ForegroundColor DarkGray
    }

    if ([string]::IsNullOrWhiteSpace($HostAddress)) {
        $HostAddress = (Read-Host "`nmacOS Target IP or Hostname").Trim()
    }

    if ($Port -le 0) {
        $port_input = (Read-Host "SSH Port (Enter for 22)").Trim()

        if ([string]::IsNullOrWhiteSpace($port_input)) {
            $Port = 22
        } elseif (($port_input -match '^\d+$') -and ([int]$port_input -ge 1) -and ([int]$port_input -le 65535)) {
            $Port = [int]$port_input
        } else {
            throw "Invalid TCP port '$port_input' (must be 1-65535)."
        }

    }

    if ([string]::IsNullOrWhiteSpace($User)) {
        $User = (Read-Host "macOS Short Username (from 'whoami')").Trim()
    }

    if (-not $PSBoundParameters.ContainsKey("KeepAwakeSeconds")) {
        $ka_input = (Read-Host "Keep macOS awake in seconds (Enter for 3600, 0 to disable)").Trim()

        if (-not [string]::IsNullOrWhiteSpace($ka_input)) {

            if ($ka_input -match '^\d+$') {
                $KeepAwakeSeconds = [int]$ka_input
            } else {
                throw "Invalid KeepAwakeSeconds value '$ka_input' (must be 0 or a positive integer)."
            }

        }

    }

    if ([string]::IsNullOrWhiteSpace($HostAddress) -or [string]::IsNullOrWhiteSpace($User)) {
        throw "Both HostAddress and User are required."
    }

    Write-Host "`n[2/6] Checking TCP port $Port on $HostAddress..." -ForegroundColor Cyan

    $tcp_open = Test-TcpPortOpen -TargetHost $HostAddress -TargetPort $Port -TimeoutMs 5000

    if (-not $tcp_open) {
        Write-Host "  [HINT] On macOS: System Settings -> General -> Sharing -> Remote Login ON." -ForegroundColor Yellow
        Write-Host "  [HINT] If still blocked: Network -> Firewall -> Options -> Stealth Mode OFF &" -ForegroundColor Yellow
        Write-Host "         'Automatically allow built-in software to receive incoming connections' ON." -ForegroundColor Yellow
        throw "TCP port $Port is not reachable on $HostAddress."
    }

    Write-Host "  [PASS] TCP port $Port is open on $HostAddress." -ForegroundColor Green

    Write-Host "`n[3/6] Preparing temporary per-user Windows DPAPI SSH session..." -ForegroundColor Cyan

    if (-not (Test-Path -LiteralPath $SessionDir)) {
        New-Item -ItemType Directory -Path $SessionDir -Force | Out-Null
    }

    $session_file = Get-SshSessionFilePath -TargetHost $HostAddress -TargetPort $Port -TargetUser $User -BaseDir $SessionDir

    $need_prompt = $true

    if (Test-Path -LiteralPath $session_file) {
        $existing_obj = Import-Clixml -Path $session_file -ErrorAction SilentlyContinue

        if ($existing_obj -and ([DateTime]::UtcNow -lt [DateTime]$existing_obj.ExpiresUtc)) {
            $exp_local   = $existing_obj.ExpiresUtc.ToLocalTime().ToString('HH:mm:ss')
            $reuse_reply = (Read-Host "  Active DPAPI SSH session exists for $User@$HostAddress (expires $exp_local). Reuse? [Y/n]").Trim()

            if ([string]::IsNullOrWhiteSpace($reuse_reply) -or ($reuse_reply -match '^[Yy]')) {
                $need_prompt = $false
                Write-Host "  [PASS] Reusing active DPAPI SSH session for $User@$HostAddress (expires $exp_local)." -ForegroundColor Green
            } else {
                Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
            }

        } else {
            Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
        }

    }

    if ($need_prompt) {
        Write-Host "  Prompting for macOS password for $User@$HostAddress (DPAPI-encrypted per-user; never shown to Cline)..." -ForegroundColor Yellow

        $secure_pw = Read-Host -Prompt "Password for $User@$HostAddress" -AsSecureString
        $cred      = New-Object System.Management.Automation.PSCredential($User, $secure_pw)

        $session_payload = [PSCustomObject]@{
            HostAddress = $HostAddress
            Port        = $Port
            User        = $User
            CreatedUtc  = [DateTime]::UtcNow
            ExpiresUtc  = [DateTime]::UtcNow.AddMinutes($SessionTTLMinutes)
            Credential  = $cred
        }

        $session_payload | Export-Clixml -Path $session_file -Force

        Write-Host "  [PASS] Saved temporary DPAPI-encrypted SSH session (TTL: ${SessionTTLMinutes}m; zero keys on target)." -ForegroundColor Green
    }

    if ($OpenInteractiveTerminal) {
        Start-Process -FilePath $ssh_exe -ArgumentList "-F NUL -o BatchMode=no -o PubkeyAuthentication=no -p $Port $User@$HostAddress"
        Write-Host "  [INFO] Launched separate interactive ssh.exe window for manual sudo commands." -ForegroundColor DarkGray
    }

    Write-Host "`n[4/6] Verifying non-interactive macOS/Unix CLI execution via ssh-dpapi.ps1..." -ForegroundColor Cyan

    $ssh_common = @{
        HostAddress = $HostAddress
        User        = $User
        Port        = $Port
        SessionDir  = $SessionDir
        SshExe      = $ssh_exe
        RawObject   = $true
    }

    # 4a. Identity, macOS version, architecture, login shell, and non-interactive PATH
    $id_cmd = 'echo HOST=$(hostname); echo USER=$(whoami); echo OS=macOS_$(sw_vers -productVersion); echo ARCH=$(uname -m); echo SHELL=$SHELL; echo PATH=$PATH'
    $id_res = & $ssh_dpapi_script @ssh_common -Command $id_cmd

    if ($id_res.ExitCode -ne 0) {
        Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
        throw "Native ssh.exe identity/OS command failed (exit $($id_res.ExitCode); temporary credential cleared): $($id_res.Stderr) $($id_res.Stdout)"
    }

    $id_map = Parse-KeyValueLines -Text $id_res.Stdout

    $remote_host  = if ($id_map.ContainsKey("HOST"))  { $id_map["HOST"] }  else { "unknown" }
    $remote_user  = if ($id_map.ContainsKey("USER"))  { $id_map["USER"] }  else { "unknown" }
    $remote_os    = if ($id_map.ContainsKey("OS"))    { $id_map["OS"] }    else { "unknown" }
    $remote_arch  = if ($id_map.ContainsKey("ARCH"))  { $id_map["ARCH"] }  else { "unknown" }
    $remote_shell = if ($id_map.ContainsKey("SHELL")) { $id_map["SHELL"] } else { "unknown" }
    $remote_path  = if ($id_map.ContainsKey("PATH"))  { $id_map["PATH"] }  else { "" }

    Write-Host "  [PASS] Target identity : HOST=$remote_host USER=$remote_user OS=$remote_os ARCH=$remote_arch" -ForegroundColor Green
    Write-Host "  [PASS] Remote shell    : $remote_shell" -ForegroundColor Green
    Write-Host "  [INFO] Remote PATH     : $remote_path" -ForegroundColor DarkGray

    if (($remote_path -notmatch '/opt/homebrew/bin') -and ($remote_path -notmatch '/usr/local/bin')) {
        Write-Host "  [INFO] Non-interactive SSH PATH omits Homebrew dirs (/opt/homebrew/bin, /usr/local/bin); use full paths for brew tools if needed." -ForegroundColor Yellow
    }

    # 4b. Unix pipeline and output truncation test
    $pipe_cmd = 'uname -sm | tr a-z A-Z && uptime | head -n 1'
    $pipe_res = & $ssh_dpapi_script @ssh_common -Command $pipe_cmd

    if (($pipe_res.ExitCode -ne 0) -or ([string]::IsNullOrWhiteSpace($pipe_res.Stdout))) {
        throw "Pipeline probe failed (exit $($pipe_res.ExitCode)): $($pipe_res.Stderr) $($pipe_res.Stdout)"
    }

    $pipe_summary = ($pipe_res.Stdout.Trim() -split "`r?`n") -join " | "

    Write-Host "  [PASS] Unix pipeline   : $pipe_summary" -ForegroundColor Green

    # 4c. Non-zero exit-code and stderr propagation check
    $rc_cmd = 'echo STDERR_PROBE >&2; exit 42'
    $rc_res = & $ssh_dpapi_script @ssh_common -Command $rc_cmd

    if (($rc_res.ExitCode -ne 42) -or ($rc_res.Stderr -notmatch 'STDERR_PROBE')) {
        throw "Exit-code/stderr propagation check failed (expected exit 42 + STDERR_PROBE; got exit $($rc_res.ExitCode), stderr '$($rc_res.Stderr)')."
    }

    Write-Host "  [PASS] Exit/stderr     : Remote exit code 42 and stderr propagated cleanly." -ForegroundColor Green

    # 4d. Read-only admin group, non-interactive sudo, unified log (/usr/bin/log), and Remote Login FDA probe
    $priv_cmd = 'echo GROUPS=$(id -Gn); if sudo -n true 2>/dev/null; then echo SUDO_NOPASS=YES; else echo SUDO_NOPASS=NO; fi; if /usr/bin/log show --last 5s --style compact >/dev/null 2>&1; then echo LOG_SHOW=OK; else echo LOG_SHOW=LIMITED; fi; if ls ~/Library/Accounts >/dev/null 2>&1; then echo REMOTE_FDA=ON; else echo REMOTE_FDA=OFF; fi'
    $priv_res = & $ssh_dpapi_script @ssh_common -Command $priv_cmd

    $priv_map = Parse-KeyValueLines -Text $priv_res.Stdout

    $remote_groups = if ($priv_map.ContainsKey("GROUPS"))      { $priv_map["GROUPS"] }      else { "" }
    $sudo_nopass   = if ($priv_map.ContainsKey("SUDO_NOPASS")) { $priv_map["SUDO_NOPASS"] } else { "NO" }
    $log_show_ok   = if ($priv_map.ContainsKey("LOG_SHOW"))    { $priv_map["LOG_SHOW"] }    else { "UNKNOWN" }
    $remote_fda    = if ($priv_map.ContainsKey("REMOTE_FDA"))  { $priv_map["REMOTE_FDA"] }  else { "UNKNOWN" }

    $is_admin_grp = ($remote_groups -split '\s+') -contains "admin"

    Write-Host "  [PASS] Admin group     : $(if ($is_admin_grp) { 'YES (member of admin)' } else { 'NO (standard user)' })" -ForegroundColor Green

    if ($sudo_nopass -eq "YES") {
        Write-Host "  [PASS] Passwordless sudo: YES (sudo -n works non-interactively)" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Passwordless sudo: NO (expected on macOS; run sudo manually in an interactive ssh window)" -ForegroundColor Yellow
    }

    if ($log_show_ok -eq "OK") {
        Write-Host "  [PASS] Unified logs    : '/usr/bin/log show' accessible." -ForegroundColor Green
    } else {
        Write-Host "  [WARN] Unified logs    : '/usr/bin/log show' limited." -ForegroundColor Yellow
    }

    if ($remote_fda -eq "ON") {
        Write-Host "  [PASS] Remote Login FDA: ON (TCC-protected folders like ~/Library/Accounts & ~/Library/Mail readable)." -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Remote Login FDA: OFF. Enable 'Allow full disk access for remote users' in Sharing -> Remote Login (i) if Mail/TCC folders are needed." -ForegroundColor Yellow
    }

    Write-Host "`n[5/6] Verifying Git Bash (VSCodium default terminal) -> ssh-dpapi.ps1 execution..." -ForegroundColor Cyan

    $bash_safe_host   = $HostAddress -replace "'", "'\''"
    $bash_safe_user   = $User -replace "'", "'\''"
    $bash_safe_script = $ssh_dpapi_script -replace "'", "'\''"

    if ($git_bash_exe) {
        $bash_cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -HostAddress '$bash_safe_host' -User '$bash_safe_user' -Port $Port -Command 'echo GITBASH_SSH_DPAPI_OK'"
        $bash_res = Invoke-NativeClean -FilePath $git_bash_exe -Arguments @("-c", $bash_cmd)

        if (($bash_res.ExitCode -ne 0) -or ($bash_res.Output -notmatch 'GITBASH_SSH_DPAPI_OK')) {
            throw "Git Bash -> ssh-dpapi.ps1 probe failed (exit $($bash_res.ExitCode)): $($bash_res.Output)"
        }

        Write-Host "  [PASS] Git Bash -> ssh-dpapi.ps1 verified (GITBASH_SSH_DPAPI_OK)." -ForegroundColor Green
    } else {
        Write-Host "  [SKIP] Git Bash executable not detected on this machine." -ForegroundColor Yellow
    }

    Write-Host "`n[6/6] Confirming CLI access (pwd) & enabling macOS sleep prevention..." -ForegroundColor Cyan

    # 6a. Final pwd confirmation
    $pwd_res = & $ssh_dpapi_script @ssh_common -Command 'pwd'

    if (($pwd_res.ExitCode -ne 0) -or ($pwd_res.Stdout.Trim() -notmatch '^/')) {
        throw "Final 'pwd' confirmation failed (exit $($pwd_res.ExitCode)): $($pwd_res.Stderr) $($pwd_res.Stdout)"
    }

    $remote_pwd = ($pwd_res.Stdout.Trim() -split "`r?`n")[0].Trim()

    Write-Host "  [PASS] Remote pwd      : $remote_pwd" -ForegroundColor Green

    # 6b. Idempotent macOS sleep prevention via detached caffeinate
    $caffeinate_pid    = ""
    $caffeinate_status = "SKIPPED"

    if ($KeepAwakeSeconds -gt 0) {
        $caf_check = & $ssh_dpapi_script @ssh_common -Command 'pgrep -fl caffeinate || true'

        if (-not [string]::IsNullOrWhiteSpace($caf_check.Stdout)) {
            $caf_line = ($caf_check.Stdout.Trim() -split "`r?`n")[0].Trim()

            if ($caf_line -match '^([0-9]+)\s+') {
                $caffeinate_pid = $Matches[1]
            }

            $caffeinate_status = "ACTIVE ($caf_line)"

            Write-Host "  [PASS] Sleep prevention: Already active ($caf_line)." -ForegroundColor Green
        } else {
            $caf_start_cmd = "nohup caffeinate -dims -t $KeepAwakeSeconds </dev/null >/dev/null 2>&1 & sleep 1; pgrep -fl caffeinate"
            $caf_start_res = & $ssh_dpapi_script @ssh_common -Command $caf_start_cmd

            if (($caf_start_res.ExitCode -ne 0) -or ([string]::IsNullOrWhiteSpace($caf_start_res.Stdout))) {
                throw "Failed to start caffeinate sleep prevention (exit $($caf_start_res.ExitCode)): $($caf_start_res.Stderr) $($caf_start_res.Stdout)"
            }

            $caf_line = ($caf_start_res.Stdout.Trim() -split "`r?`n")[0].Trim()

            if ($caf_line -match '^([0-9]+)\s+') {
                $caffeinate_pid = $Matches[1]
            }

            $pm_res = & $ssh_dpapi_script @ssh_common -Command 'pmset -g assertions | grep -i caffeinate | head -n 4'

            if (($pm_res.ExitCode -ne 0) -or ($pm_res.Stdout -notmatch 'PreventUserIdleSystemSleep')) {
                throw "caffeinate started ($caf_line) but power assertion was not confirmed in pmset."
            }

            $caffeinate_status = "ACTIVE ($caf_line)"

            Write-Host "  [PASS] Sleep prevention: Started $caf_line (verified in pmset assertions)." -ForegroundColor Green
        }

        if (-not [string]::IsNullOrWhiteSpace($caffeinate_pid)) {
            Write-Host "  [INFO] Cancel early    : kill $caffeinate_pid" -ForegroundColor DarkGray
        }

    } else {
        Write-Host "  [SKIP] Sleep prevention disabled (-KeepAwakeSeconds 0)." -ForegroundColor DarkGray
    }

    $ps_safe_host = $HostAddress -replace "'", "''"
    $ps_safe_user = $User -replace "'", "''"

    Write-Host "`n=== READY FOR CLINE (Connected & Verified - Native ssh.exe + DPAPI) ===" -ForegroundColor Cyan
    Write-Host "Use ssh-dpapi.ps1 (built-in Windows ssh.exe + DPAPI) for macOS target $User@$HostAddress (port $Port)." -ForegroundColor White
    Write-Host "Detected target: $remote_host ($remote_os, $remote_arch, pwd=$remote_pwd, shell=$remote_shell, sudo_nopass=$sudo_nopass, log_show=$log_show_ok, fda=$remote_fda)." -ForegroundColor White
    Write-Host "Sleep prevention: $caffeinate_status." -ForegroundColor White
    Write-Host "Do NOT edit ~/.ssh/config or inventory.md, do NOT install SSH keys, and do NOT embed passwords." -ForegroundColor White
    Write-Host "Always wrap the remote command in SINGLE quotes so the local shell does not expand `$variables." -ForegroundColor White
    Write-Host "If Cline terminal is Git Bash (VSCodium default):" -ForegroundColor Cyan
    Write-Host "  powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -HostAddress '$bash_safe_host' -User '$bash_safe_user' -Port $Port -Command '<command>'" -ForegroundColor Yellow
    Write-Host "If Cline terminal is PowerShell:" -ForegroundColor Cyan
    Write-Host "  & '$ssh_dpapi_script' -HostAddress '$ps_safe_host' -User '$ps_safe_user' -Port $Port -Command '<command>'" -ForegroundColor Yellow

    if ($sudo_nopass -ne "YES") {
        Write-Host "Note: Passwordless sudo is NOT enabled; present any sudo command for the user to run in an interactive ssh window (ssh -F NUL -o BatchMode=no -p $Port $User@$HostAddress)." -ForegroundColor Yellow
    }

    Write-Host "When finished, purge the temporary DPAPI credential file:" -ForegroundColor Cyan
    Write-Host "  & '$PSCommandPath' -Disconnect -HostAddress '$ps_safe_host' -User '$ps_safe_user' -Port $Port" -ForegroundColor DarkGray
    Write-Host "Start with read-only diagnostics only, truncate output at the source, and log findings under Tasks/." -ForegroundColor White
    Write-Host "=======================================================================`n" -ForegroundColor Cyan
    exit 0
} catch {
    Write-Host "`n[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

