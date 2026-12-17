<#
.SYNOPSIS
    Default (PuTTY-free) Linux remote connection pre-flight script for Debian, Manjaro/Arch,
    Ubuntu, and RHEL targets using built-in Windows OpenSSH (ssh.exe) + SSH_ASKPASS +
    a temporary per-user Windows DPAPI encrypted credential (zero SSH keys stored on target).
.DESCRIPTION
    6-step Linux pre-flight script:
      [1/6] Local Windows ssh.exe, ssh-dpapi.ps1 / ssh-askpass.cmd, and Git Bash checks
      [2/6] Network TCP port reachability with Debian (ssh) & Manjaro/Arch (sshd) hints
      [3/6] Temporary per-user Windows DPAPI credential setup (auto-expires + -Disconnect purge)
      [4/6] Remote Linux CLI verification (POSIX uname -n, zsh-safe /etc/os-release parsing,
            kernel, arch, PATH, pipelines, exit codes/stderr, sudo/wheel/root group checks,
            sudo/systemd/journalctl/pkg_mgr/docker probes)
      [5/6] Git Bash (VSCodium default terminal) -> ssh-dpapi.ps1 end-to-end probe
      [6/6] Final connection confirmation (pwd) & optional Linux sleep prevention
            via systemd-inhibit (-KeepAwakeSeconds, defaults to 0 for servers)
    Pass -Disconnect to purge temporary DPAPI session credentials when finished.
#>

param(
    [string]$HostAddress = "",
    [string]$User = "",
    [int]$Port = 0,
    [int]$KeepAwakeSeconds = 0,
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

    Write-Host "`n=== Linux Remote Connection Pre-Flight (Default: Native ssh.exe + DPAPI) ===" -ForegroundColor Cyan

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
        $HostAddress = (Read-Host "`nLinux Target IP or Hostname").Trim()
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
        $User = (Read-Host "Linux Username (from 'whoami')").Trim()
    }

    if (-not $PSBoundParameters.ContainsKey("KeepAwakeSeconds")) {
        $ka_input = (Read-Host "Keep Linux target awake in seconds (Enter for 0/off, e.g. 3600 for laptops)").Trim()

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
        Write-Host "  [HINT] Debian/Ubuntu : sudo systemctl start ssh   (install: sudo apt install openssh-server)" -ForegroundColor Yellow
        Write-Host "  [HINT] Manjaro/Arch  : sudo systemctl start sshd  (install: sudo pacman -S openssh)" -ForegroundColor Yellow
        Write-Host "  [HINT] Check firewall (ufw/firewalld/nftables) allows TCP port $Port." -ForegroundColor Yellow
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
        Write-Host "  Prompting for Linux password for $User@$HostAddress (DPAPI-encrypted per-user; never shown to Cline)..." -ForegroundColor Yellow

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

    Write-Host "`n[4/6] Verifying non-interactive Linux CLI execution via ssh-dpapi.ps1..." -ForegroundColor Cyan

    $ssh_common = @{
        HostAddress = $HostAddress
        User        = $User
        Port        = $Port
        SessionDir  = $SessionDir
        SshExe      = $ssh_exe
        RawObject   = $true
    }

    # 4a. Identity, distro, kernel, arch, shell, and PATH (POSIX uname -n + zsh-safe quoted grep)
    $id_cmd = 'echo HOST=$(uname -n); echo USER=$(whoami); echo KERNEL=$(uname -r); echo ARCH=$(uname -m); echo SHELL=$SHELL; echo PATH=$PATH; if [ -r /etc/os-release ]; then grep ''^PRETTY_NAME='' /etc/os-release | head -n 1; grep ''^ID='' /etc/os-release | head -n 1; fi'
    $id_res = & $ssh_dpapi_script @ssh_common -Command $id_cmd

    if ($id_res.ExitCode -ne 0) {
        Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
        throw "Native ssh.exe identity/OS command failed (exit $($id_res.ExitCode); temporary credential cleared): $($id_res.Stderr) $($id_res.Stdout)"
    }

    $id_map = Parse-KeyValueLines -Text $id_res.Stdout

    $remote_host      = if ($id_map.ContainsKey("HOST"))        { $id_map["HOST"] }                            else { "unknown" }
    $remote_user      = if ($id_map.ContainsKey("USER"))        { $id_map["USER"] }                            else { "unknown" }
    $remote_kernel    = if ($id_map.ContainsKey("KERNEL"))      { $id_map["KERNEL"] }                          else { "unknown" }
    $remote_arch      = if ($id_map.ContainsKey("ARCH"))        { $id_map["ARCH"] }                            else { "unknown" }
    $remote_shell     = if ($id_map.ContainsKey("SHELL"))       { $id_map["SHELL"] }                           else { "unknown" }
    $remote_path      = if ($id_map.ContainsKey("PATH"))        { $id_map["PATH"] }                            else { "" }
    $remote_distro    = if ($id_map.ContainsKey("PRETTY_NAME")) { $id_map["PRETTY_NAME"].Trim('"').Trim("'") } else { "Linux" }
    $remote_distro_id = if ($id_map.ContainsKey("ID"))          { $id_map["ID"].Trim('"').Trim("'") }          else { "linux" }

    Write-Host "  [PASS] Target identity : HOST=$remote_host USER=$remote_user OS=$remote_distro [$remote_distro_id] ($remote_kernel, $remote_arch)" -ForegroundColor Green
    Write-Host "  [PASS] Remote shell    : $remote_shell" -ForegroundColor Green
    Write-Host "  [INFO] Remote PATH     : $remote_path" -ForegroundColor DarkGray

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

    # 4d. Read-only privilege groups, sudo, systemd, journalctl, package manager, docker, and systemd-inhibit probes
    $priv_cmd = 'echo GROUPS=$(id -Gn); if command -v sudo >/dev/null 2>&1; then echo HAS_SUDO=YES; if sudo -n true 2>/dev/null; then echo SUDO_NOPASS=YES; else echo SUDO_NOPASS=NO; fi; else echo HAS_SUDO=NO; echo SUDO_NOPASS=NO; fi; if command -v systemctl >/dev/null 2>&1; then echo SYSTEMD=YES; else echo SYSTEMD=NO; fi; if command -v journalctl >/dev/null 2>&1; then if journalctl -n 1 --no-pager >/dev/null 2>&1; then echo JOURNAL=OK; else echo JOURNAL=LIMITED; fi; else echo JOURNAL=NONE; fi; if command -v docker >/dev/null 2>&1; then echo DOCKER=YES; else echo DOCKER=NO; fi; if command -v apt-get >/dev/null 2>&1; then echo PKG_MGR=apt; elif command -v pacman >/dev/null 2>&1; then echo PKG_MGR=pacman; elif command -v dnf >/dev/null 2>&1; then echo PKG_MGR=dnf; else echo PKG_MGR=other; fi; if command -v systemd-inhibit >/dev/null 2>&1; then echo INHIBIT=YES; else echo INHIBIT=NO; fi'
    $priv_res = & $ssh_dpapi_script @ssh_common -Command $priv_cmd

    $priv_map = Parse-KeyValueLines -Text $priv_res.Stdout

    $remote_groups = if ($priv_map.ContainsKey("GROUPS"))      { $priv_map["GROUPS"] }      else { "" }
    $has_sudo      = if ($priv_map.ContainsKey("HAS_SUDO"))    { $priv_map["HAS_SUDO"] }    else { "NO" }
    $sudo_nopass   = if ($priv_map.ContainsKey("SUDO_NOPASS")) { $priv_map["SUDO_NOPASS"] } else { "NO" }
    $has_systemd   = if ($priv_map.ContainsKey("SYSTEMD"))     { $priv_map["SYSTEMD"] }     else { "NO" }
    $journal_ok    = if ($priv_map.ContainsKey("JOURNAL"))     { $priv_map["JOURNAL"] }     else { "UNKNOWN" }
    $has_docker    = if ($priv_map.ContainsKey("DOCKER"))      { $priv_map["DOCKER"] }      else { "NO" }
    $pkg_mgr       = if ($priv_map.ContainsKey("PKG_MGR"))     { $priv_map["PKG_MGR"] }     else { "other" }
    $has_inhibit   = if ($priv_map.ContainsKey("INHIBIT"))     { $priv_map["INHIBIT"] }     else { "NO" }

    $group_list = @($remote_groups -split '\s+' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })

    $priv_groups = @()

    if ($remote_user -eq "root") {
        $priv_groups += "root"
    }

    if ($group_list -contains "sudo") {
        $priv_groups += "sudo"
    }

    if ($group_list -contains "wheel") {
        $priv_groups += "wheel"
    }

    if ($group_list -contains "admin") {
        $priv_groups += "admin"
    }

    $priv_summary = if ($priv_groups.Count -gt 0) { $priv_groups -join "," } else { "none" }

    if ($priv_groups.Count -gt 0) {
        Write-Host "  [PASS] Privilege group : YES ($priv_summary)" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Privilege group : NO (not root and not in sudo/wheel/admin; groups: $remote_groups)" -ForegroundColor Yellow
    }

    if ($remote_user -eq "root") {
        Write-Host "  [PASS] Elevation       : Connected as root." -ForegroundColor Green
    } elseif ($has_sudo -ne "YES") {
        Write-Host "  [INFO] Elevation       : 'sudo' binary not installed (common on minimal Debian; use 'su -' in an interactive ssh window)." -ForegroundColor Yellow
    } elseif ($sudo_nopass -eq "YES") {
        Write-Host "  [PASS] Passwordless sudo: YES (sudo -n works non-interactively)" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Passwordless sudo: NO (expected; run sudo manually in an interactive ssh window)" -ForegroundColor Yellow
    }

    if ($journal_ok -eq "OK") {
        Write-Host "  [PASS] Systemd/Journal : systemd=$has_systemd | journalctl=OK" -ForegroundColor Green
    } else {
        Write-Host "  [INFO] Systemd/Journal : systemd=$has_systemd | journalctl=$journal_ok (may require sudo or systemd-journal/adm group)" -ForegroundColor Yellow
    }

    Write-Host "  [INFO] Tools           : pkg_mgr=$pkg_mgr | docker=$has_docker | systemd-inhibit=$has_inhibit" -ForegroundColor DarkGray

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

    Write-Host "`n[6/6] Confirming CLI access (pwd) & optional Linux sleep prevention..." -ForegroundColor Cyan

    # 6a. Final pwd confirmation
    $pwd_res = & $ssh_dpapi_script @ssh_common -Command 'pwd'

    if (($pwd_res.ExitCode -ne 0) -or ($pwd_res.Stdout.Trim() -notmatch '^/')) {
        throw "Final 'pwd' confirmation failed (exit $($pwd_res.ExitCode)): $($pwd_res.Stderr) $($pwd_res.Stdout)"
    }

    $remote_pwd = ($pwd_res.Stdout.Trim() -split "`r?`n")[0].Trim()

    Write-Host "  [PASS] Remote pwd      : $remote_pwd" -ForegroundColor Green

    # 6b. Optional idempotent Linux sleep prevention via detached systemd-inhibit
    $inhibit_pid    = ""
    $inhibit_status = "SKIPPED (default -KeepAwakeSeconds 0)"

    if ($KeepAwakeSeconds -gt 0) {

        if ($has_inhibit -ne "YES") {
            $inhibit_status = "UNAVAILABLE (systemd-inhibit not installed)"

            Write-Host "  [WARN] Sleep prevention: systemd-inhibit not found on target; skipping." -ForegroundColor Yellow
        } else {
            $inh_check_cmd = 'systemd-inhibit --list --no-pager --no-legend 2>/dev/null | grep SysAdmin | head -n 1 || true'
            $inh_check_res = & $ssh_dpapi_script @ssh_common -Command $inh_check_cmd

            if (-not [string]::IsNullOrWhiteSpace($inh_check_res.Stdout)) {
                $inh_line = ($inh_check_res.Stdout.Trim() -split "`r?`n")[0].Trim()

                $pid_res = & $ssh_dpapi_script @ssh_common -Command 'pgrep -fa systemd-inhibit 2>/dev/null | grep SysAdmin | head -n 1 || true'

                if ($pid_res.Stdout.Trim() -match '^([0-9]+)\s+') {
                    $inhibit_pid = $Matches[1]
                }

                $inhibit_status = "ACTIVE ($inh_line)"

                Write-Host "  [PASS] Sleep prevention: Already active ($inh_line)." -ForegroundColor Green
            } else {
                $inh_start_cmd = "nohup systemd-inhibit --no-ask-password --what=idle:sleep --who=SysAdmin --why=Remote_SysAdmin_Session --mode=block sleep $KeepAwakeSeconds </dev/null >/dev/null 2>&1 & sleep 1; systemd-inhibit --list --no-pager --no-legend 2>/dev/null | grep SysAdmin | head -n 1 || true"
                $inh_start_res = & $ssh_dpapi_script @ssh_common -Command $inh_start_cmd

                if (-not [string]::IsNullOrWhiteSpace($inh_start_res.Stdout)) {
                    $inh_line = ($inh_start_res.Stdout.Trim() -split "`r?`n")[0].Trim()

                    $pid_res = & $ssh_dpapi_script @ssh_common -Command 'pgrep -fa systemd-inhibit 2>/dev/null | grep SysAdmin | head -n 1 || true'

                    if ($pid_res.Stdout.Trim() -match '^([0-9]+)\s+') {
                        $inhibit_pid = $Matches[1]
                    }

                    $inhibit_status = "ACTIVE ($inh_line)"

                    Write-Host "  [PASS] Sleep prevention: Started systemd-inhibit for ${KeepAwakeSeconds}s ($inh_line)." -ForegroundColor Green
                } else {
                    $inhibit_status = "FAILED (polkit denied or logind unavailable)"

                    Write-Host "  [WARN] Sleep prevention: Could not acquire non-interactive systemd-inhibit lock (polkit may require sudo over SSH)." -ForegroundColor Yellow
                    Write-Host "  [HINT] To prevent sleep manually, run in an interactive ssh window:" -ForegroundColor DarkGray
                    Write-Host "         sudo systemd-inhibit --what=idle:sleep --who=SysAdmin --why=Remote_SysAdmin_Session sleep $KeepAwakeSeconds &" -ForegroundColor DarkGray
                }

            }

            if (-not [string]::IsNullOrWhiteSpace($inhibit_pid)) {
                Write-Host "  [INFO] Cancel early    : kill $inhibit_pid" -ForegroundColor DarkGray
            }

        }

    } else {
        Write-Host "  [SKIP] Sleep prevention disabled (-KeepAwakeSeconds 0; pass -KeepAwakeSeconds 3600 for Linux laptops/workstations)." -ForegroundColor DarkGray
    }

    $ps_safe_host = $HostAddress -replace "'", "''"
    $ps_safe_user = $User -replace "'", "''"

    Write-Host "`n=== READY FOR CLINE (Connected & Verified - Native ssh.exe + DPAPI) ===" -ForegroundColor Cyan
    Write-Host "Use ssh-dpapi.ps1 (built-in Windows ssh.exe + DPAPI) for Linux target $User@$HostAddress (port $Port)." -ForegroundColor White
    Write-Host "Detected target: $remote_host ($remote_distro [$remote_distro_id], $remote_kernel, $remote_arch, pwd=$remote_pwd, shell=$remote_shell, pkg_mgr=$pkg_mgr, priv_group=$priv_summary, sudo_nopass=$sudo_nopass, systemd=$has_systemd, journal=$journal_ok, docker=$has_docker)." -ForegroundColor White
    Write-Host "Sleep prevention: $inhibit_status." -ForegroundColor White
    Write-Host "Do NOT edit ~/.ssh/config or inventory.md, do NOT install SSH keys, and do NOT embed passwords." -ForegroundColor White
    Write-Host "Always wrap the remote command in SINGLE quotes so the local shell does not expand `$variables." -ForegroundColor White
    Write-Host "If Cline terminal is Git Bash (VSCodium default):" -ForegroundColor Cyan
    Write-Host "  powershell.exe -NoProfile -ExecutionPolicy Bypass -File '$bash_safe_script' -HostAddress '$bash_safe_host' -User '$bash_safe_user' -Port $Port -Command '<command>'" -ForegroundColor Yellow
    Write-Host "If Cline terminal is PowerShell:" -ForegroundColor Cyan
    Write-Host "  & '$ssh_dpapi_script' -HostAddress '$ps_safe_host' -User '$ps_safe_user' -Port $Port -Command '<command>'" -ForegroundColor Yellow

    if (($remote_user -ne "root") -and ($sudo_nopass -ne "YES")) {
        Write-Host "Note: Passwordless sudo is NOT enabled; present any sudo/root command for the user to run in an interactive ssh window (ssh -F NUL -o BatchMode=no -p $Port $User@$HostAddress)." -ForegroundColor Yellow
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

