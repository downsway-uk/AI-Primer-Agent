<#
.SYNOPSIS
    Unified, self-contained, self-healing setup script (AI_Dev_Setup.ps1) for Windows 11
    covering Shared Core Portable IDEs + 3 Selectable Cline Deployments:
      - Deployment 1: WordPress & Websites (Local/XAMPP, Novamira, AIOS, Browser MCP, Live/Dev)
      - Deployment 2: Remote Diagnostics & Repair (SSH + PowerShell/Bash SysAdmin)
      - Deployment 3: Excel VBA Projects (VBA Syntax, vba-edit CLI, Backup/Sync Bridge)

.DESCRIPTION
    Provides an interactive menu (or -Mode parameter) with six modes:
      1) Deployment1 - Shared Core + Deployment 1 (WordPress & Websites)
      2) Deployment2 - Shared Core + Deployment 2 (Remote SSH PowerShell/Bash)
      3) Deployment3 - Shared Core + Deployment 3 (Excel VBA Projects)
      4) CoreOnly    - Shared Core Portable IDE Suite + LLM & Web Search Sync Only
      5) SwitchModel - Fast LLM Provider, Model, Token Limits, Global Rule & MCP Profile Sync
      6) WpCli       - Standalone XAMPP WP-CLI download, wp.bat wrapper & System PATH

.NOTES
    PRODUCTION SAFETY:
    - Keep get_ssl.ps1 separate for live GoDaddy SSH/SSL operations.
    - Never push Novamira, Tasks/, WP_ENVIRONMENT_TYPE='local', or AIOS_NO_FIREWALL to live hosting.
    - Never auto-approve remote ssh commands in Cline.
#>

param(
    [ValidateSet("", "Deployment1", "Deployment2", "Deployment3", "CoreOnly", "SwitchModel", "WpCli")]
    [string]$Mode = ""
)

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# ==============================================================================
# SHARED CORE HELPERS
# ==============================================================================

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

function Read-ConfirmedValue {
    param(
        [string]$PromptLabel,
        [string]$DefaultValue
    )

    $input_val = Read-Host "$PromptLabel [$DefaultValue]"

    if ([string]::IsNullOrWhiteSpace($input_val)) {
        return $DefaultValue
    }

    return $input_val.Trim()
}

function Write-Utf8NoBom {
    param(
        [string]$FilePath,
        [string]$Content
    )

    $parent_dir = Split-Path -Path $FilePath -Parent

    if (-not [string]::IsNullOrWhiteSpace($parent_dir) -and (-not (Test-Path -Path $parent_dir))) {
        New-Item -ItemType Directory -Path $parent_dir -Force | Out-Null
    }

    $utf8_no_bom = New-Object System.Text.UTF8Encoding($false)

    [System.IO.File]::WriteAllText($FilePath, $Content, $utf8_no_bom)
}

function Write-TemplateFileIfMissing {
    param(
        [string]$FilePath,
        [string]$Content,
        [string]$Label
    )

    if (Test-Path -Path $FilePath) {
        Write-Host "  [OK] Existing $Label preserved: $FilePath" -ForegroundColor DarkGray
        return $false
    }

    Write-Utf8NoBom -FilePath $FilePath -Content $Content
    Write-Host "  Created template $Label : $FilePath" -ForegroundColor Green

    return $true
}

function Test-IsAdministrator {
    $identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)

    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Refresh-SessionPath {
    param(
        [string]$IdeToolsRoot = "C:\Development\AI\AI Agents\AI Primer Agent"
    )

    $machine_path = [Environment]::GetEnvironmentVariable("Path", [EnvironmentVariableTarget]::Machine)
    $user_path    = [Environment]::GetEnvironmentVariable("Path", [EnvironmentVariableTarget]::User)

    $env:Path = "$machine_path;$user_path"

    $extra_dirs = @(
        "C:\Program Files\nodejs",
        (Join-Path $env:APPDATA "npm"),
        (Join-Path $IdeToolsRoot "VBA_Tools")
    )

    foreach ($dir in $extra_dirs) {
        if ((Test-Path -Path $dir) -and ($env:Path -notmatch [regex]::Escape($dir))) {
            $env:Path = "$env:Path;$dir"
        }
    }
}

function Add-ToUserPath {
    param(
        [string]$DirectoryPath
    )

    $current_user_path = [Environment]::GetEnvironmentVariable("Path", [EnvironmentVariableTarget]::User)

    if ([string]::IsNullOrWhiteSpace($current_user_path)) {
        $current_user_path = ""
    }

    $path_items = $current_user_path -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }

    if ($path_items | Where-Object { $_ -ieq $DirectoryPath }) {
        return $false
    }

    $updated_path = if ([string]::IsNullOrWhiteSpace($current_user_path)) {
        $DirectoryPath
    } else {
        $current_user_path.TrimEnd(";") + ";" + $DirectoryPath
    }

    [Environment]::SetEnvironmentVariable("Path", $updated_path, [EnvironmentVariableTarget]::User)
    Refresh-SessionPath

    return $true
}

function Invoke-FastDownload {
    param(
        [string]$Uri,
        [string]$OutFile
    )

    $file_name     = Split-Path -Path $OutFile -Leaf
    $prev_progress = $ProgressPreference

    $ProgressPreference = "Continue"

    $resp       = $null
    $in_stream  = $null
    $out_stream = $null

    try {
        $req                   = [System.Net.HttpWebRequest]::Create($Uri)
        $req.UserAgent         = "PowerShell-AI-Dev-Setup"
        $req.AllowAutoRedirect = $true

        $resp        = $req.GetResponse()
        $total_bytes = $resp.ContentLength

        $in_stream  = $resp.GetResponseStream()
        $out_stream = [System.IO.File]::Create($OutFile)

        $buffer     = New-Object byte[] 65536
        $downloaded = [long]0
        $sw         = [System.Diagnostics.Stopwatch]::StartNew()

        while (($read = $in_stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
            $out_stream.Write($buffer, 0, $read)
            $downloaded += $read

            if ($sw.ElapsedMilliseconds -ge 250) {
                $mb_done = [math]::Round($downloaded / 1MB, 1)

                if ($total_bytes -gt 0) {
                    $mb_total = [math]::Round($total_bytes / 1MB, 1)
                    $pct      = [int][math]::Min(100, ($downloaded * 100) / $total_bytes)

                    Write-Progress -Activity "Downloading $file_name" -Status "$mb_done MB / $mb_total MB ($pct%)" -PercentComplete $pct
                } else {
                    Write-Progress -Activity "Downloading $file_name" -Status "$mb_done MB downloaded"
                }

                $sw.Restart()
            }
        }
    } finally {
        Write-Progress -Activity "Downloading $file_name" -Completed

        if ($out_stream) {
            $out_stream.Dispose()
        }

        if ($in_stream) {
            $in_stream.Dispose()
        }

        if ($resp) {
            $resp.Close()
        }

        $ProgressPreference = $prev_progress
    }
}

function Expand-ZipSafe {
    param(
        [string]$ZipPath,
        [string]$DestinationPath
    )

    if (-not (Test-Path -Path $DestinationPath)) {
        New-Item -ItemType Directory -Path $DestinationPath -Force | Out-Null
    }

    if (Get-Command "tar.exe" -ErrorAction SilentlyContinue) {
        $tar_res = Invoke-NativeClean -FilePath "tar.exe" -Arguments @("-xf", $ZipPath, "-C", $DestinationPath)

        if ($tar_res.ExitCode -eq 0) {
            return
        }

        Write-Host "  [WARN] tar.exe exited with $($tar_res.ExitCode); falling back to Expand-Archive..." -ForegroundColor Yellow
    }

    Expand-Archive -Path $ZipPath -DestinationPath $DestinationPath -Force
}

function Find-LocalPythonExe {
    param(
        [string]$IdeToolsRoot = "C:\Development\AI\AI Agents\AI Primer Agent"
    )

    $thonny_root = Join-Path $IdeToolsRoot "Thonny"

    if (Test-Path -Path $thonny_root) {
        $thonny_py = Get-ChildItem -Path $thonny_root -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName

        if ($thonny_py) {
            return $thonny_py
        }
    }

    $py_cmd = Get-Command "python.exe" -ErrorAction SilentlyContinue

    if ($py_cmd) {
        return $py_cmd.Source
    }

    return $null
}

function Find-GitBashExecutable {
    $git_bash_paths = @(
        "C:\Program Files\Git\bin\bash.exe",
        "C:\Program Files (x86)\Git\bin\bash.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Git\bin\bash.exe")
    )

    foreach ($gb_path in $git_bash_paths) {
        if (Test-Path -Path $gb_path) {
            return $gb_path
        }
    }

    $git_cmd = Get-Command "git.exe" -ErrorAction SilentlyContinue

    if ($git_cmd) {
        $git_root     = Split-Path -Path (Split-Path -Path $git_cmd.Source -Parent) -Parent
        $derived_bash = Join-Path $git_root "bin\bash.exe"

        if (Test-Path -Path $derived_bash) {
            return $derived_bash
        }
    }

    return $null
}

function Get-ClineMcpSettingsPath {
    return (Join-Path $env:USERPROFILE ".cline\data\settings\cline_mcp_settings.json")
}

function Write-CheckResult {
    param(
        [bool]$Passed,
        [string]$Name,
        [string]$Detail
    )

    if ($Passed) {
        Write-Host "  [PASS] $Name : $Detail" -ForegroundColor Green
        return 0
    } else {
        Write-Host "  [FAIL] $Name : $Detail" -ForegroundColor Red
        return 1
    }
}

# ==============================================================================
# WORKSPACE & IDE TEMPLATE SCAFFOLDING (NON-DESTRUCTIVE)
# ==============================================================================

function Ensure-SysAdminSubfolderTemplates {
    param(
        [string]$SysAdminRoot
    )

    $wp_dir  = Join-Path $SysAdminRoot "Wordpress"
    $win_dir = Join-Path $SysAdminRoot "Windows"
    $mac_dir = Join-Path $SysAdminRoot "MacOS"
    $lin_dir = Join-Path $SysAdminRoot "Linux"

    foreach ($dir in @($SysAdminRoot, $wp_dir, $win_dir, $mac_dir, $lin_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
            Write-Host "  Created folder: $dir" -ForegroundColor Green
        }
    }

    # --- SysAdmin\Wordpress ---
    $wp_rules = @'
# Template Rules: Remote WordPress SysAdmin (SSH + WP-CLI / Bash)

## Discovery & Read-Only First
- Read `../inventory.md` first to confirm the target SSH alias, webroot path, and risk tier.
- Start every session with read-only inspection (`wp core version`, `wp plugin list --fields=name,status,version`, `wp theme list`, `tail -n 60 <error_log>`).
- Never mutate production files, database rows, or `.htaccess` without first presenting the exact command and a rollback/backup plan.

## Production Safety Boundaries
- Never push or leave local development tooling (`novamira`, `Tasks/`, `WP_ENVIRONMENT_TYPE='local'`, `AIOS_NO_FIREWALL`) on live hosting.
- Back up affected config files or export the relevant DB tables (`wp db export`) before making live changes.

## Token & Context Discipline
- Constrain WP-CLI output with `--fields=...` and `--limit=20`; pipe logs through `tail -n 60`.
- Never run interactive editors (`vim`, `nano`, `less`) over SSH.

## Task Documentation & Logging (Mandatory)
- Log every session under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Include: 1) Target & Symptom, 2) Findings, 3) Changes & Rollback Plan, 4) Post-Fix Verification.
- Only read or write files inside the current task subfolder.
'@

    $wp_readme = @'
# SysAdmin - WordPress Targets

Template workspace for remote WordPress diagnostics, maintenance, and hardening over SSH (cPanel/GoDaddy or Linux VPS hosts).

## Usage
1. Ensure the host alias is defined in `%USERPROFILE%\.ssh\config` and listed in `..\inventory.md`.
2. Open this folder (or `..\SysAdmin`) in Portable VSCodium (`launch_codium.bat`).
3. Customize `.clinerules` with site-specific webroot paths or hosting notes as needed.
4. Keep Cline terminal approval enabled for all remote SSH commands.
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $wp_dir ".clinerules") -Content $wp_rules -Label "SysAdmin\Wordpress .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $wp_dir "README.md") -Content $wp_readme -Label "SysAdmin\Wordpress README.md" | Out-Null

    # --- SysAdmin\Windows ---
    $win_rules = @'
# Template Rules: Remote Windows SysAdmin (Dual-Mode: PuTTY/Plink or OpenSSH + PowerShell)

## Connection & Shell Execution
- **Temporary Client PCs (Zero-Key Mode):** Launch `connect_windows.ps1` from a non-elevated terminal to establish a shared PuTTY session (`C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` + `plink.exe`). Run all remote PowerShell via `.\win-plink.ps1 -HostAddress <ip> -User <user> -Command '<powershell>'` (UTF-16LE Base64). Do NOT edit `~/.ssh/config`, `inventory.md`, or install SSH keys on temporary client targets.
- **Managed / Repeatable Hosts (Key-Based OpenSSH):** Read `../inventory.md` first to verify the Windows target SSH alias and risk tier. For multi-line PowerShell or commands using `$variables`, pipelines, or quotes, ALWAYS run via `../bin/win-ssh.sh <alias> '<powershell>'` (UTF-16LE Base64).

## Strict Safety & Two-Phase Repair
- Start with read-only diagnostics (`Get-Service`, `Get-WinEvent -MaxEvents 25`, `Get-NetAdapter`, `Get-Volume`).
- Summarize the root cause, exact repair command, and rollback step before requesting approval for any mutating command.
- Targets keep `sshd` stopped when idle; if connection fails, notify the user to run `Start-Service sshd` on the target. Offer to run `Stop-Service sshd` when finished.

## Token & Context Discipline
- Truncate output on the remote host (`Select-Object -First 30`, `-MaxEvents 25`, `Format-Table -AutoSize`).

## Task Documentation & Logging (Mandatory)
- Log every session under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Include: 1) Target & Symptom, 2) Diagnostic Findings, 3) Repair & Rollback Plan, 4) Verification.
- Only read or write files inside the current task subfolder.
'@

    $win_readme = @'
# SysAdmin - Windows Targets

Template workspace for remote diagnostics and repair of Windows 10/11 and Windows Server targets using either:
1. **Temporary Client PCs (Zero-Key PuTTY/Plink):** Run `connect_windows.ps1` (non-elevated) and execute PowerShell via `win-plink.ps1` (uses `C:\Development\AI\AI Agents\AI Primer Agent\PuTTY`).
2. **Managed Hosts (Key-Based OpenSSH):** Use `../bin/win-ssh.sh <host_alias> '<powershell>'` with `../inventory.md`.

## Target Quick Reference (On Windows Target)
- Turn SSH ON  : `Start-Service sshd` (elevated PowerShell)
- Turn SSH OFF : `Stop-Service sshd`
- Admin keys (managed hosts only): `C:\ProgramData\ssh\administrators_authorized_keys` (ACLs restricted to `SYSTEM` and `Administrators`)
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $win_dir ".clinerules") -Content $win_rules -Label "SysAdmin\Windows .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $win_dir "README.md") -Content $win_readme -Label "SysAdmin\Windows README.md" | Out-Null

    # --- SysAdmin\MacOS ---
    $mac_rules = @'
# Template Rules: Remote macOS SysAdmin (Dual-Mode: PuTTY/Plink or OpenSSH + Zsh/Bash)

## Connection & Discovery
- **Temporary Client Macs (Zero-Key Mode):** Launch `connect_macos_v2.ps1` from a non-elevated terminal to open a shared PuTTY session (`C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` + `plink.exe -ssh -share -batch -T -noagent`). Wrap remote commands in SINGLE quotes (and prefix `MSYS_NO_PATHCONV=1` in Git Bash). Do NOT edit `~/.ssh/config`, `inventory.md`, or install SSH keys on temporary client Macs.
- **Managed / Repeatable Macs (Key-Based OpenSSH):** Read `../inventory.md` first to verify the macOS target SSH alias and risk tier. Connect via native OpenSSH (`ssh <alias> "<cmd>"`).
- Never launch interactive tools (`top`, `less`, `vim`, `nano`). Remember `log` is a `zsh` builtin; always invoke `/usr/bin/log` for unified logs.

## Strict Safety & Two-Phase Repair
- Start with read-only diagnostics (`sw_vers`, `uptime`, `df -h`, `pmset -g`, `scutil --nc list`, `/usr/bin/log show --last 15m --style compact | tail -n 60`).
- Summarize the root cause, proposed repair command, and rollback step before requesting approval for any mutating command or `sudo` operation.
- Targets keep Remote Login off when idle; if SSH fails, ask the user to toggle Remote Login ON (and verify Firewall Stealth Mode is OFF if ping/SSH times out, and enable Full Disk Access for remote users if Mail/TCC folders are needed).

## Token & Context Discipline
- Truncate all remote output before it crosses SSH/Plink (`| tail -n 60`, `| head -n 50`).

## Task Documentation & Logging (Mandatory)
- Log every session under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Include: 1) Target & Symptom, 2) Diagnostic Findings, 3) Repair & Rollback Plan, 4) Verification.
- Only read or write files inside the current task subfolder.
'@

    $mac_readme = @'
# SysAdmin - macOS Targets

Template workspace for remote diagnostics and repair of macOS computers over built-in Remote Login (SSH).

## Modes
1. **Temporary Client Macs (Zero-Key PuTTY/Plink):** Run `connect_macos_v2.ps1` from a non-elevated terminal (uses `C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` and `plink.exe`).
2. **Managed Macs (Key-Based OpenSSH):** Register alias in `%USERPROFILE%\.ssh\config` and `../inventory.md`; initial password login uses `ssh -o BatchMode=no <mac-user>@<mac-ip>`.

## Target Quick Reference (On macOS Target)
1. Enable SSH: **System Settings -> General -> Sharing -> Remote Login** -> ON (`Only these users`; enable **Allow full disk access for remote users** if Mail/TCC folders or system logs are needed).
2. If `ping` or SSH times out: **System Settings -> Network -> Firewall -> Options** -> turn **Enable stealth mode** OFF and ensure **Automatically allow built-in software to receive incoming connections** is ON.
3. Turn SSH (and Remote Login Full Disk Access) OFF after the session.
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $mac_dir ".clinerules") -Content $mac_rules -Label "SysAdmin\MacOS .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $mac_dir "README.md") -Content $mac_readme -Label "SysAdmin\MacOS README.md" | Out-Null

    # --- SysAdmin\Linux ---
    $lin_rules = @'
# Template Rules: Remote Linux SysAdmin (Dual-Mode: PuTTY/Plink or OpenSSH + Bash)

## Connection & Discovery
- **Temporary Client Machines (Zero-Key Mode):** Launch `connect_linux.ps1` from a non-elevated terminal to open a shared PuTTY session (`C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` + `plink.exe -ssh -share -batch -T -noagent`). Wrap remote commands in SINGLE quotes (and prefix `MSYS_NO_PATHCONV=1` in Git Bash). Do NOT edit `~/.ssh/config`, `inventory.md`, or install SSH keys on temporary targets.
- **Managed / Repeatable Hosts (Key-Based OpenSSH):** Read `../inventory.md` first to verify the Linux target SSH alias, distro, and risk tier. Connect via native OpenSSH (`ssh <alias> "<cmd>"`).
- Never launch interactive tools (`top`, `htop`, `tail -f`, `less`, `vim`, `nano`).

## Strict Safety & Two-Phase Repair
- Start with read-only diagnostics (`uname -a`, `uptime`, `df -h`, `free -h`, `systemctl --failed`, `journalctl -p err -n 50 --no-pager`, `docker ps`).
- Summarize the root cause, proposed repair command, and rollback step before requesting approval for any mutating command (editing `/etc/`, restarting services, Docker changes, firewall rules).

## Token & Context Discipline
- Cap every remote command output at the source (`--no-pager`, `-n 50`, `| tail -n 60`, `| head -n 50`).

## Task Documentation & Logging (Mandatory)
- Log every session under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Include: 1) Target & Symptom, 2) Diagnostic Findings, 3) Repair & Rollback Plan, 4) Verification.
- Only read or write files inside the current task subfolder.
'@

    $lin_readme = @'
# SysAdmin - Linux Targets

Template workspace for remote diagnostics and repair of Linux servers, workstations, and SBCs (Manjaro, Debian/Ubuntu, Proxmox, Raspberry Pi, Jetson).

## Modes
1. **Temporary Targets (Zero-Key PuTTY/Plink):** Run `connect_linux.ps1` from a non-elevated terminal (uses `C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` and `plink.exe`).
2. **Managed Hosts (Key-Based OpenSSH):** Register alias in `%USERPROFILE%\.ssh\config` and `../inventory.md`.

## Target Quick Reference (On Linux Target)
- Turn SSH ON  : `sudo systemctl start ssh` (or `sshd` on Arch/Manjaro/RHEL)
- Turn SSH OFF : `sudo systemctl stop ssh` (or `sshd`)
- Key file (managed hosts only): `~/.ssh/authorized_keys` (`chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys`)
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $lin_dir ".clinerules") -Content $lin_rules -Label "SysAdmin\Linux .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $lin_dir "README.md") -Content $lin_readme -Label "SysAdmin\Linux README.md" | Out-Null
}

function Ensure-WorkspaceTemplates {
    param(
        [string]$DevRoot,
        [string]$IdeToolsRoot
    )

    $excel_vba_dir = Join-Path $DevRoot "Excel_VBA"
    $sysadmin_dir    = Join-Path $IdeToolsRoot "SysAdmin"
    $netbeans_dir  = Join-Path $IdeToolsRoot "NetBeans"
    $thonny_dir    = Join-Path $IdeToolsRoot "Thonny"

    foreach ($dir in @($excel_vba_dir, $sysadmin_dir, $netbeans_dir, $thonny_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
            Write-Host "  Created folder: $dir" -ForegroundColor Green
        }
    }

    # --- Excel_VBA ---
    $vba_rules = @'
# Template Rules: Excel VBA Projects

## Workbook Sync & Backup Safety (Mandatory)
- NEVER edit binary `.xlsm`/`.xlsb` files directly; work only on exported plain-text `.bas`, `.cls`, and `.frm` modules under `src/`.
- Always back up the target workbook into `Backups/` before importing changes (`scripts/backup_workbook.ps1`).
- Use `excel-vba` (`vba-edit`) to sync modules and COM references (`excel-vba check`, `export`, `import`, `edit`).
- After every import, remind the user to run **Debug -> Compile VBAProject** in Excel's VBA Editor (`Alt+F11`).

## Coding & 64-Bit Office Standards
- Always declare `Option Explicit` at the top of every module.
- All Win32 API declarations MUST be 64-bit compatible (`Declare PtrSafe ...`, `LongPtr` for pointers/handles).
- Formatting: blank lines before and after multi-line control blocks (`If/End If`, `Do/Loop`, `For/Next`, `Select Case/End Select`, `Case` sub-blocks) and between variable assignment groups with dissimilar name prefixes; `snake_case` for local variables and `PascalCase` for non-local variables/procedures.
- Prefer targeted diffs (`replace_in_file`) over rewriting entire modules.

## Task Documentation & Logging (Mandatory)
- Log every task under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Only read or write files inside the current task subfolder.
'@

    $vba_readme = @'
# Excel VBA Projects

Root directory for Excel VBA projects managed with Portable VSCodium, Cline, and `excel-vba` (`vba-edit`).

## Creating a New Project
Run Deployment 3 to scaffold a project subfolder (`src/`, `Backups/`, `Tasks/`, `vba-config.toml`, `scripts/backup_workbook.ps1`, `.clineignore`, `.clinerules`):

    C:\Development\AI\AI Agents\AI Primer Agent\Scripts\AI_Dev_Setup.ps1 -Mode Deployment3

## One-Time Excel Prerequisite
In Excel: **File -> Options -> Trust Center -> Trust Center Settings -> Macro Settings** -> enable **Trust access to the VBA project object model**, then verify with `excel-vba check`.
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $excel_vba_dir ".clinerules") -Content $vba_rules -Label "Excel_VBA .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $excel_vba_dir "README.md") -Content $vba_readme -Label "Excel_VBA README.md" | Out-Null

    # --- SysAdmin Subfolders ---
    Ensure-SysAdminSubfolderTemplates -SysAdminRoot $sysadmin_dir

    # --- IDE_Tools\NetBeans ---
    $nb_rules = @'
# Template Rules: Apache NetBeans Portable Projects

## Runtime & Workspace Safety
- NEVER modify or scan NetBeans runtime folders (`netbeans/`, `jdk/`, `userdir/`, `cachedir/`) when working on source projects.
- Copy this template `.clinerules` into individual PHP, Java, or Web project roots and tailor paths as needed.

## Engineering & Style Standards
- Always verify framework, PHP, Java, or library APIs via your active web search MCP before coding.
- Prefer targeted diffs (`replace_in_file`) over full-file rewrites.
- Formatting: blank lines around multi-line control blocks (`if`, `while`, `for`, `switch`/`case` sub-blocks) and between dissimilar variable assignment groups; `snake_case` for local variables and `PascalCase` for non-local identifiers where idiomatic.

## Task Documentation & Logging (Mandatory)
- Log every enhancement or fix under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Only read or write files inside the current task subfolder.
'@

    $nb_readme = @'
# Apache NetBeans Portable

Self-contained Apache NetBeans installation paired with Portable Eclipse Temurin JDK 21.

## Launching
- Use `launch_netbeans.bat` in this folder so NetBeans uses the bundled `--jdkhome`, `--userdir`, and `--cachedir`.
- Copy `.clinerules` from this folder into any new NetBeans project root if you want Cline to follow these rules inside that project.
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $netbeans_dir ".clinerules") -Content $nb_rules -Label "NetBeans .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $netbeans_dir "README.md") -Content $nb_readme -Label "NetBeans README.md" | Out-Null

    # --- IDE_Tools\Thonny ---
    $th_rules = @'
# Template Rules: Thonny Portable & Python Projects

## Runtime & Environment
- NEVER modify or scan Thonny's internal runtime directories (`Lib/`, `Scripts/`, `DLLs/`, `tcl/`).
- Copy this template `.clinerules` into individual Python project roots.
- Verify third-party Python package APIs and CLI flags via your active web search MCP before writing code.

## Coding & Style Standards
- Use `snake_case` for local variables and functions, and `PascalCase` for classes and non-local constants/types as appropriate.
- Add blank lines around multi-line control blocks (`if`/`elif`/`else`, `for`, `while`, `try`/`except`, `match`/`case`) and between variable assignment groups with dissimilar prefixes.
- Prefer targeted diffs (`replace_in_file`) and include a quick verification command after every change.

## Task Documentation & Logging (Mandatory)
- Log every enhancement or fix under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Only read or write files inside the current task subfolder.
'@

    $th_readme = @'
# Thonny Portable (Python)

Self-contained Thonny Portable IDE with bundled Python runtime.

## Usage
- Launch `thonny.exe` from this folder for lightweight Python development and debugging.
- Copy `.clinerules` from this folder into individual Python project directories when editing with Cline in Portable VSCodium.
'@

    Write-TemplateFileIfMissing -FilePath (Join-Path $thonny_dir ".clinerules") -Content $th_rules -Label "Thonny .clinerules" | Out-Null
    Write-TemplateFileIfMissing -FilePath (Join-Path $thonny_dir "README.md") -Content $th_readme -Label "Thonny README.md" | Out-Null
}

function Test-WorkspaceTemplatesReady {
    param(
        [string]$DevRoot,
        [string]$IdeToolsRoot
    )

    $template_dirs = @(
        (Join-Path $DevRoot "Excel_VBA"),
        (Join-Path $IdeToolsRoot "SysAdmin\Wordpress"),
        (Join-Path $IdeToolsRoot "SysAdmin\Windows"),
        (Join-Path $IdeToolsRoot "SysAdmin\MacOS"),
        (Join-Path $IdeToolsRoot "SysAdmin\Linux"),
        (Join-Path $IdeToolsRoot "NetBeans"),
        (Join-Path $IdeToolsRoot "Thonny")
    )

    $missing_items = @()

    foreach ($dir in $template_dirs) {
        if (-not (Test-Path -Path (Join-Path $dir ".clinerules"))) {
            $missing_items += "$dir\.clinerules"
        }

        if (-not (Test-Path -Path (Join-Path $dir "README.md"))) {
            $missing_items += "$dir\README.md"
        }
    }

    if ($missing_items.Count -eq 0) {
        return [PSCustomObject]@{
            Passed = $true
            Detail = "All 7 template folders (.clinerules & README.md) verified"
        }
    }

    return [PSCustomObject]@{
        Passed = $false
        Detail = "Missing: $($missing_items -join ', ')"
    }
}

# ==============================================================================
# AI PROVIDER SELECTION & FULL CLINE / CONTINUE / VSCODIUM / MCP SYNC
# ==============================================================================

function Resolve-MandatoryAiConfig {
    Write-Host "`nSelect your AI Provider:" -ForegroundColor Cyan
    Write-Host "  1) Jan LLM Server (Local - http://127.0.0.1:1337/v1) [Recommended Default]"
    Write-Host "  2) DELL-Xeon Ollama Docker (LAN OpenAI-Compatible - http://192.168.0.16:11434/v1)"
    Write-Host "  3) Custom OpenAI-Compatible Server (LAN or Cloud)"
    Write-Host "  4) Google Gemini API (Cloud - Native Gemini in Cline)"
    Write-Host "  5) Claude Code / Anthropic (CLI or https://api.anthropic.com/v1)"

    $prov_choice = Read-ConfirmedValue -PromptLabel "Select AI Provider (1-5)" -DefaultValue "1"

    $provider_key    = "jan"
    $default_url     = "http://127.0.0.1:1337/v1"
    $preferred_model = "qwen3.6-35b"
    $default_ctx     = 32768
    $default_max_out = 16384
    $prompt_for_key  = $false
    $require_key     = $false

    switch ($prov_choice) {
        "1" {
            $provider_key    = "jan"
            $default_url     = "http://127.0.0.1:1337/v1"
            $preferred_model = "qwen3.6-35b"
            $default_ctx     = 32768
            $default_max_out = 16384
        }

        "2" {
            $provider_key    = "dell-xeon-ollama"
            $default_url     = "http://192.168.0.16:11434/v1"
            $preferred_model = "qwen3.8-flash-next"
            $default_ctx     = 65536
            $default_max_out = 32768
        }

        "3" {
            $provider_key    = "custom"
            $default_url     = "http://127.0.0.1:1337/v1"
            $preferred_model = ""
            $default_ctx     = 32768
            $default_max_out = 16384
            $prompt_for_key  = $true
        }

        "4" {
            $provider_key    = "gemini"
            $default_url     = "https://generativelanguage.googleapis.com/v1beta/openai/"
            $preferred_model = "gemini-flash-latest"
            $prompt_for_key  = $true
            $require_key     = $true
        }

        "5" {
            $provider_key    = "claude"
            $default_url     = "https://api.anthropic.com/v1"
            $preferred_model = "claude-sonnet"
        }

        default {
            throw "Invalid AI Provider selection '$prov_choice'. Enter 1-5."
        }
    }

    if ($provider_key -eq "claude") {
        $claude_mode = Read-ConfirmedValue -PromptLabel "Use Claude Code CLI only ('cli') or Anthropic API key ('sk-ant-...')" -DefaultValue "cli"

        if ($claude_mode -ieq "cli") {
            Write-Host "  [OK] Selected Claude Code CLI mode (skipping OpenAI-compatible API ping)." -ForegroundColor Green

            return [PSCustomObject]@{
                Provider      = "claude-cli"
                BaseUrl       = ""
                Model         = "claude-code-cli"
                ApiKey        = "none"
                ContextWindow = 200000
                MaxTokens     = 16384
            }
        }

        $api_key  = $claude_mode
        $base_url = $default_url
    } elseif ($provider_key -in @("jan", "dell-xeon-ollama")) {
        $base_url = $default_url
        $api_key  = "none"
    } else {
        $base_url = if ($provider_key -eq "gemini") {
            $default_url
        } else {
            Read-ConfirmedValue -PromptLabel "AI API Base URL" -DefaultValue $default_url
        }

        if ($require_key) {
            $api_key = ""

            while ([string]::IsNullOrWhiteSpace($api_key)) {
                $api_key = (Read-Host "Enter your API Key (required for $provider_key)").Trim()
            }
        } elseif ($prompt_for_key) {
            $api_key = Read-ConfirmedValue -PromptLabel "AI API Key (enter 'none' if not required)" -DefaultValue "none"
        } else {
            $api_key = "none"
        }
    }

    $uri_obj      = $null
    $is_valid_uri = [System.Uri]::TryCreate($base_url, [System.UriKind]::Absolute, [ref]$uri_obj)

    if (-not $is_valid_uri -or ($uri_obj.Scheme -notin @("http", "https"))) {
        throw "Invalid AI API Base URL: '$base_url'. Must start with http:// or https://."
    }

    $clean_base_url = $base_url.TrimEnd("/")
    $models_url     = "$clean_base_url/models"
    $chat_url       = "$clean_base_url/chat/completions"

    $headers = @{
        "User-Agent"   = "PowerShell-AI-Dev-Setup"
        "Content-Type" = "application/json"
    }

    if (-not [string]::IsNullOrWhiteSpace($api_key) -and ($api_key -ine "none")) {
        $headers["Authorization"] = "Bearer $api_key"
    }

    Write-Host "`n  Connecting to OpenAI-compatible API: $models_url ..." -ForegroundColor Cyan

    $available_models = @()

    try {
        $models_resp = Invoke-RestMethod -Uri $models_url -Headers $headers -Method Get -TimeoutSec 15

        if ($models_resp -and $models_resp.data) {
            $available_models = @($models_resp.data | ForEach-Object { $_.id } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Sort-Object -Unique)
        }
    } catch {
        throw "LLM Server is not accessible at '$models_url'. Verify the server/API key and re-run. Details: $($_.Exception.Message)"
    }

    if ($available_models.Count -eq 0) {
        throw "LLM Server at '$clean_base_url' is reachable, but returned no available models. Load a model and re-run."
    }

    Write-Host "`n  Available Models on $clean_base_url :" -ForegroundColor Yellow

    $default_index   = 1
    $matched_default = $false

    for ($i = 0; $i -lt $available_models.Count; $i++) {
        $num    = $i + 1
        $mod_id = $available_models[$i]

        if ((-not $matched_default) -and (-not [string]::IsNullOrWhiteSpace($preferred_model)) -and ($mod_id -like "*$preferred_model*")) {
            $default_index   = $num
            $matched_default = $true
            Write-Host "    $num) $mod_id (recommended default)" -ForegroundColor Green
        } else {
            Write-Host "    $num) $mod_id"
        }
    }

    $selected_model = $null

    while (-not $selected_model) {
        $pick_raw = Read-ConfirmedValue -PromptLabel "`n  Select a model number (1-$($available_models.Count))" -DefaultValue "$default_index"

        $pick_num = 0

        if ([int]::TryParse($pick_raw, [ref]$pick_num) -and ($pick_num -ge 1) -and ($pick_num -le $available_models.Count)) {
            $selected_model = $available_models[$pick_num - 1]
        } else {
            Write-Host "  [WARN] Enter a valid number between 1 and $($available_models.Count)." -ForegroundColor Yellow
        }
    }

    $ctx_window = $default_ctx
    $max_tokens = $default_max_out

    if ($provider_key -in @("jan", "dell-xeon-ollama", "custom")) {
        $ctx_raw = Read-ConfirmedValue -PromptLabel "  Context Window Size (match server OLLAMA_CONTEXT_LENGTH / Jan context)" -DefaultValue "$default_ctx"
        $out_raw = Read-ConfirmedValue -PromptLabel "  Max Output Tokens (raise to prevent mid-response cutoffs on thinking models)" -DefaultValue "$default_max_out"

        $parsed_ctx = 0
        $parsed_out = 0

        if ([int]::TryParse($ctx_raw, [ref]$parsed_ctx) -and ($parsed_ctx -ge 8192)) {
            $ctx_window = $parsed_ctx
        }

        if ([int]::TryParse($out_raw, [ref]$parsed_out) -and ($parsed_out -ge 4096)) {
            $max_tokens = $parsed_out
        }
    }

    Write-Host "  Verifying that model '$selected_model' is actively serving via $chat_url ..." -ForegroundColor Cyan

    $ping_payload = @{
        model       = $selected_model
        max_tokens  = 1
        temperature = 0
        messages    = @(
            @{
                role    = "user"
                content = "ping"
            }
        )
    } | ConvertTo-Json -Depth 5

    try {
        $chat_resp = Invoke-RestMethod -Uri $chat_url -Headers $headers -Method Post -Body $ping_payload -TimeoutSec 60

        if (-not ($chat_resp -and $chat_resp.choices -and $chat_resp.choices.Count -gt 0)) {
            throw "Server responded, but did not return a valid completion choice."
        }

        Write-Host "  [OK] Verified: '$selected_model' is running and responding at $clean_base_url." -ForegroundColor Green
    } catch {
        throw "Model '$selected_model' failed live verification at '$chat_url'. Details: $($_.Exception.Message)"
    }

    return [PSCustomObject]@{
        Provider      = $provider_key
        BaseUrl       = $clean_base_url
        Model         = $selected_model
        ApiKey        = $api_key
        ContextWindow = $ctx_window
        MaxTokens     = $max_tokens
    }
}

function Sync-VSCodiumUserSettings {
    param(
        [string]$IdeToolsRoot
    )

    $git_bash_exe = Find-GitBashExecutable

    if (-not $git_bash_exe) {
        Ensure-GitForWindows
        $git_bash_exe = Find-GitBashExecutable
    }

    if (-not $git_bash_exe) {
        throw "Git Bash (bash.exe) was not found. Install Git for Windows and re-run."
    }

    $user_settings_dir  = Join-Path $IdeToolsRoot "VSCodium\data\user-data\User"
    $user_settings_path = Join-Path $user_settings_dir "settings.json"

    if (-not (Test-Path -Path $user_settings_dir)) {
        New-Item -ItemType Directory -Path $user_settings_dir -Force | Out-Null
    }

    $vsc_settings = $null

    if (Test-Path -Path $user_settings_path) {
        $raw_settings = Get-Content -Path $user_settings_path -Raw

        if (-not [string]::IsNullOrWhiteSpace($raw_settings)) {
            try {
                $vsc_settings = $raw_settings | ConvertFrom-Json
            } catch {
                $vsc_settings = $null
            }
        }
    }

    if (-not $vsc_settings) {
        $vsc_settings = [PSCustomObject]@{}
    }

    $desired_gb_profile = [PSCustomObject]@{
        path = $git_bash_exe
        args = @("-l")
        icon = "terminal-git-bash"
    }

    $settings_changed = $false

    if (-not ($vsc_settings.PSObject.Properties.Name -contains "terminal.integrated.profiles.windows") -or (-not $vsc_settings.'terminal.integrated.profiles.windows')) {
        $vsc_settings | Add-Member -NotePropertyName "terminal.integrated.profiles.windows" -NotePropertyValue ([PSCustomObject]@{}) -Force
        $settings_changed = $true
    }

    $profiles_win = $vsc_settings.'terminal.integrated.profiles.windows'
    $current_gb   = if ($profiles_win.PSObject.Properties.Name -contains "Git Bash") { $profiles_win.'Git Bash' } else { $null }

    if ((-not $current_gb) -or (($current_gb | ConvertTo-Json -Compress) -ne ($desired_gb_profile | ConvertTo-Json -Compress))) {
        $profiles_win | Add-Member -NotePropertyName "Git Bash" -NotePropertyValue $desired_gb_profile -Force
        $settings_changed = $true
    }

    $scalar_settings = [ordered]@{
        "terminal.integrated.defaultProfile.windows"   = "Git Bash"
        "terminal.integrated.shellIntegration.enabled" = $true
        "security.workspace.trust.enabled"             = $false
        "workbench.editor.limit.enabled"               = $true
        "workbench.editor.limit.value"                 = 5
        "workbench.editor.limit.perEditorGroup"        = $true
        "workbench.editor.limit.excludeDirty"          = $false
    }

    foreach ($key in $scalar_settings.Keys) {
        $val = $scalar_settings[$key]

        if ((-not ($vsc_settings.PSObject.Properties.Name -contains $key)) -or ($vsc_settings.$key -ne $val)) {
            $vsc_settings | Add-Member -NotePropertyName $key -NotePropertyValue $val -Force
            $settings_changed = $true
        }
    }

    if (-not ($vsc_settings.PSObject.Properties.Name -contains "workbench.editor.autoLockGroups") -or (-not $vsc_settings.'workbench.editor.autoLockGroups')) {
        $vsc_settings | Add-Member -NotePropertyName "workbench.editor.autoLockGroups" -NotePropertyValue ([PSCustomObject]@{}) -Force
        $settings_changed = $true
    }

    $lock_groups = $vsc_settings.'workbench.editor.autoLockGroups'

    foreach ($lock_key in @("mainThreadWebview-simpleBrowser.view", "workbench.editor.browser")) {
        if ((-not ($lock_groups.PSObject.Properties.Name -contains $lock_key)) -or ($lock_groups.$lock_key -ne $true)) {
            $lock_groups | Add-Member -NotePropertyName $lock_key -NotePropertyValue $true -Force
            $settings_changed = $true
        }
    }

    if ($settings_changed) {
        Write-Utf8NoBom -FilePath $user_settings_path -Content ($vsc_settings | ConvertTo-Json -Depth 10)
        Write-Host "  Updated VSCodium settings.json (Git Bash + 5-tab limit + locked browser group)." -ForegroundColor Green
    } else {
        Write-Host "  [OK] VSCodium settings.json already configured (Git Bash + 5-tab limit + locked browser)." -ForegroundColor DarkGray
    }
}

function Test-VSCodiumUserSettingsConfigured {
    param(
        [string]$IdeToolsRoot
    )

    $user_settings_path = Join-Path $IdeToolsRoot "VSCodium\data\user-data\User\settings.json"

    if (-not (Test-Path -Path $user_settings_path)) {
        return [PSCustomObject]@{
            Passed = $false
            Detail = "Missing $user_settings_path"
        }
    }

    try {
        $s_json   = Get-Content -Path $user_settings_path -Raw | ConvertFrom-Json
        $gb_path  = $s_json.'terminal.integrated.profiles.windows'.'Git Bash'.path
        $def_ok   = ($s_json.'terminal.integrated.defaultProfile.windows' -eq "Git Bash")
        $path_ok  = (-not [string]::IsNullOrWhiteSpace($gb_path)) -and (Test-Path -Path $gb_path)
        $integ_ok = ($s_json.'terminal.integrated.shellIntegration.enabled' -eq $true)
        $trust_ok = ($s_json.'security.workspace.trust.enabled' -eq $false)
        $tab_ok   = ($s_json.'workbench.editor.limit.enabled' -eq $true) -and ($s_json.'workbench.editor.limit.value' -eq 5)

        if ($def_ok -and $path_ok -and $integ_ok -and $trust_ok -and $tab_ok) {
            return [PSCustomObject]@{
                Passed = $true
                Detail = "Git Bash ($gb_path), Shell Integration=true, Trust=false, MaxTabs=5"
            }
        }

        return [PSCustomObject]@{
            Passed = $false
            Detail = "Mismatch (default=$def_ok, path=$path_ok, shellIntegration=$integ_ok, trustOff=$trust_ok, maxTabs5=$tab_ok)"
        }
    } catch {
        return [PSCustomObject]@{
            Passed = $false
            Detail = "Invalid JSON in $user_settings_path"
        }
    }
}

function Sync-VSCodiumArgvProposedApi {
    param(
        [string]$IdeToolsRoot
    )

    $argv_path = Join-Path $IdeToolsRoot "VSCodium\data\argv.json"
    $ext_id    = "thimo.integrated-browser-mcp"
    $argv_obj  = $null

    if (Test-Path -Path $argv_path) {
        $raw_argv   = Get-Content -Path $argv_path -Raw
        $clean_argv = [regex]::Replace($raw_argv, "(?m)^\s*//.*$", "")

        if (-not [string]::IsNullOrWhiteSpace($clean_argv)) {
            try {
                $argv_obj = $clean_argv | ConvertFrom-Json
            } catch {
                $argv_obj = $null
            }
        }
    }

    if (-not $argv_obj) {
        $argv_obj = [PSCustomObject]@{}
    }

    $current_list = @()

    if ($argv_obj.PSObject.Properties.Name -contains "enable-proposed-api") {
        $current_list = @($argv_obj.'enable-proposed-api')
    }

    if ($current_list -contains $ext_id) {
        Write-Host "  [OK] Portable VSCodium argv.json already enables proposed API for $ext_id." -ForegroundColor DarkGray
        return
    }

    $updated_list = @($current_list + $ext_id | Select-Object -Unique)

    $argv_obj | Add-Member -NotePropertyName "enable-proposed-api" -NotePropertyValue $updated_list -Force
    Write-Utf8NoBom -FilePath $argv_path -Content ($argv_obj | ConvertTo-Json -Depth 5)
    Write-Host "  Updated Portable VSCodium argv.json with enable-proposed-api: $ext_id." -ForegroundColor Green
}

function Install-VSCodiumExtensionSafe {
    param(
        [string]$IdeToolsRoot,
        [string]$ExtensionId
    )

    $codium_cli = Join-Path $IdeToolsRoot "VSCodium\bin\codium.cmd"

    if (-not (Test-Path -Path $codium_cli)) {
        Write-Host "  [WARN] VSCodium CLI not found at $codium_cli; skipping $ExtensionId." -ForegroundColor Yellow
        return
    }

    $list_res = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--list-extensions")
    $ext_list = $list_res.Output -split "`r?`n"

    if ($ext_list -contains $ExtensionId) {
        Write-Host "  [OK] Already installed: $ExtensionId" -ForegroundColor DarkGray
        return
    }

    Write-Host "  Installing VSCodium extension: $ExtensionId..." -ForegroundColor Cyan

    $inst_res = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--install-extension", $ExtensionId)

    if ($inst_res.ExitCode -ne 0) {
        Write-Host "  [WARN] Failed to install $ExtensionId : $($inst_res.Output)" -ForegroundColor Yellow
    } else {
        Write-Host "  Installed: $ExtensionId" -ForegroundColor Green
    }
}

function Install-IntegratedBrowserMcp {
    param(
        [string]$IdeToolsRoot
    )

    $codium_cli = Join-Path $IdeToolsRoot "VSCodium\bin\codium.cmd"
    $ext_id     = "thimo.integrated-browser-mcp"

    if (-not (Test-Path -Path $codium_cli)) {
        Write-Host "  [WARN] VSCodium CLI not found at $codium_cli; skipping $ext_id." -ForegroundColor Yellow
        return
    }

    Sync-VSCodiumArgvProposedApi -IdeToolsRoot $IdeToolsRoot

    $list_res = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--list-extensions")
    $ext_list = $list_res.Output -split "`r?`n"

    if ($ext_list -contains $ext_id) {
        Write-Host "  [OK] Extension already installed: $ext_id" -ForegroundColor DarkGray
        return
    }

    Ensure-GitForWindows
    Ensure-NodeJsInstalled

    $build_dir = Join-Path $env:TEMP ("integrated_browser_mcp_" + (Get-Date -Format "yyyyMMdd_HHmmss"))

    try {
        Write-Host "  Cloning thimo/vscode-integrated-browser-mcp..." -ForegroundColor Cyan

        $clone_res = Invoke-NativeClean -FilePath "git" -Arguments @("clone", "--depth", "1", "https://github.com/thimo/vscode-integrated-browser-mcp.git", $build_dir)

        if ($clone_res.ExitCode -ne 0) {
            throw "git clone failed for integrated-browser-mcp: $($clone_res.Output)"
        }

        Push-Location -Path $build_dir

        try {
            Write-Host "  Installing npm dependencies & packaging .vsix..." -ForegroundColor Cyan

            $npm_res = Invoke-NativeClean -FilePath "cmd.exe" -Arguments @("/c", "npm install --no-audit --no-fund 2>&1")

            if ($npm_res.ExitCode -ne 0) {
                throw "npm install failed: $($npm_res.Output)"
            }

            $vsce_res = Invoke-NativeClean -FilePath "cmd.exe" -Arguments @("/c", "npx --yes @vscode/vsce package 2>&1")

            if ($vsce_res.ExitCode -ne 0) {
                throw "vsce package failed: $($vsce_res.Output)"
            }
        } finally {
            Pop-Location
        }

        $vsix_file = Get-ChildItem -Path $build_dir -Filter "*.vsix" | Select-Object -First 1

        if (-not $vsix_file) {
            throw "No .vsix package was produced in $build_dir."
        }

        Write-Host "  Installing $($vsix_file.Name) into Portable VSCodium..." -ForegroundColor Cyan

        $inst_res = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--install-extension", $vsix_file.FullName)

        if ($inst_res.ExitCode -ne 0) {
            throw "Failed to install $($vsix_file.Name): $($inst_res.Output)"
        }

        Write-Host "  Installed: $ext_id" -ForegroundColor Green
    } finally {
        Remove-Item -Path $build_dir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Sync-ContinueConfigYaml {
    param(
        [string]$ContinueDir,
        [string]$AiProvider,
        [string]$BaseUrl,
        [string]$ModelId,
        [string]$ApiKey
    )

    if ($AiProvider -eq "claude-cli") {
        Write-Host "  [OK] Claude Code CLI mode selected; skipping Continue config.yaml sync." -ForegroundColor DarkGray
        return
    }

    if (-not (Test-Path -Path $ContinueDir)) {
        New-Item -ItemType Directory -Path $ContinueDir -Force | Out-Null
    }

    $yaml_path   = Join-Path $ContinueDir "config.yaml"
    $legacy_json = Join-Path $ContinueDir "config.json"

    if (Test-Path -Path $legacy_json) {
        $legacy_bak = "$legacy_json.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"

        Move-Item -Path $legacy_json -Destination $legacy_bak -Force
        Write-Host "  Archived deprecated Continue config.json to: $legacy_bak" -ForegroundColor DarkGray
    }

    $effective_key = if ([string]::IsNullOrWhiteSpace($ApiKey) -or ($ApiKey -ieq "none")) { "local-key" } else { $ApiKey }

    $desired_yaml = @"
name: Local Config
version: 1.0.0
schema: v1
models:
  - name: "Selected AI ($AiProvider)"
    provider: openai
    model: "$ModelId"
    apiBase: "$BaseUrl"
    apiKey: "$effective_key"
    roles:
      - chat
      - edit
      - apply
      - autocomplete
"@

    if ((Test-Path -Path $yaml_path) -and ((Get-Content -Path $yaml_path -Raw).Trim() -eq $desired_yaml.Trim())) {
        Write-Host "  [OK] Continue config.yaml already synced ($BaseUrl | $ModelId)." -ForegroundColor DarkGray
        return
    }

    if (Test-Path -Path $yaml_path) {
        $yaml_bak = "$yaml_path.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"

        Copy-Item -Path $yaml_path -Destination $yaml_bak -Force
        Write-Host "  Backed up Continue config.yaml to: $yaml_bak" -ForegroundColor DarkGray
    }

    Write-Utf8NoBom -FilePath $yaml_path -Content $desired_yaml
    Write-Host "  Synced Continue config.yaml to $BaseUrl ($ModelId)." -ForegroundColor Green
}

function Sync-ClineGlobalRules {
    $rules_dir = Join-Path $env:USERPROFILE "Documents\Cline\Rules"
    $rule_file = Join-Path $rules_dir "always-search-web.md"

    $desired_rule = @'
# Mandatory Web Search Verification

Before answering questions, writing code against external libraries, or troubleshooting errors, you MUST search the internet using your active web search MCP tool (`searxng_web_search` or `duckduckgo`) instead of relying on internal memory.

Always search first for:
- WordPress core, plugin (e.g., AIOS, tagDiv Newspaper, Novamira), PHP, PowerShell, Bash, Excel VBA/Win32 API, or Node.js APIs, hooks, CLI flags, and version-specific behavior.
- Exact error messages, HTTP status codes, or security/configuration recommendations.
- Any fact, release version, or syntax you are not 100% certain about from files already read in this workspace.

Rules:
- Never guess API signatures, config keys, or CLI flags from memory.
- If a search returns relevant documentation URLs, use `fetch_web_content` (or `integrated-browser` when enabled) to read the primary source before writing code.
- Only skip web search when the answer is already verified in local workspace files you have read in this task.
'@

    if ((Test-Path -Path $rule_file) -and ((Get-Content -Path $rule_file -Raw).Trim() -eq $desired_rule.Trim())) {
        Write-Host "  [OK] Cline Global Rule already up to date ($rule_file)." -ForegroundColor DarkGray
        return
    }

    Write-Utf8NoBom -FilePath $rule_file -Content $desired_rule
    Write-Host "  Deployed Cline Global Rule: $rule_file" -ForegroundColor Green
}

function Sync-ClineV4UserFiles {
    param(
        [string]$AiProvider,
        [string]$BaseUrl,
        [string]$ModelId,
        [string]$ApiKey,
        [int]$ContextWindow = 32768,
        [int]$MaxTokens = 16384
    )

    if ($AiProvider -eq "claude-cli") {
        return
    }

    $cline_data     = Join-Path $env:USERPROFILE ".cline\data"
    $cline_settings = Join-Path $cline_data "settings"
    $providers_path = Join-Path $cline_settings "providers.json"
    $secrets_path   = Join-Path $cline_data "secrets.json"
    $global_path    = Join-Path $cline_data "globalState.json"
    $effective_key  = if ([string]::IsNullOrWhiteSpace($ApiKey) -or ($ApiKey -ieq "none")) { "local-key" } else { $ApiKey }
    $is_gemini      = ($AiProvider -eq "gemini")
    $native_model   = $ModelId -replace "^models/", ""
    $stamp          = Get-Date -Format "yyyyMMdd_HHmmss"

    foreach ($dir in @($cline_data, $cline_settings)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
    }

    # 1. Create or update settings\providers.json
    $prov_json = $null

    if (Test-Path -Path $providers_path) {
        Copy-Item -Path $providers_path -Destination "$providers_path.bak_$stamp" -Force
        $raw_prov = Get-Content -Path $providers_path -Raw

        if (-not [string]::IsNullOrWhiteSpace($raw_prov)) {
            try {
                $prov_json = $raw_prov | ConvertFrom-Json
            } catch {
                $prov_json = $null
            }
        }
    }

    if (-not $prov_json) {
        $prov_json = [PSCustomObject]@{}
    }

    if (-not ($prov_json.PSObject.Properties.Name -contains "providers") -or (-not $prov_json.providers)) {
        $prov_json | Add-Member -NotePropertyName "providers" -NotePropertyValue ([PSCustomObject]@{}) -Force
    }

    if ($prov_json.providers.PSObject.Properties.Name -contains "openai") {
        $prov_json.providers.PSObject.Properties.Remove("openai")
    }

    $prov_json | Add-Member -NotePropertyName "version" -NotePropertyValue 1 -Force

    if ($is_gemini) {
        $gem_entry = [PSCustomObject]@{
            settings = [PSCustomObject]@{
                provider = "gemini"
                model    = $native_model
                apiKey   = $effective_key
            }
            updatedAt   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
            tokenSource = "manual"
        }

        $prov_json | Add-Member -NotePropertyName "lastUsedProvider" -NotePropertyValue "gemini" -Force
        $prov_json.providers | Add-Member -NotePropertyName "gemini" -NotePropertyValue $gem_entry -Force
    } else {
        $oai_entry = [PSCustomObject]@{
            settings = [PSCustomObject]@{
                provider = "openai-compatible"
                baseUrl  = $BaseUrl
                model    = $ModelId
                apiKey   = $effective_key
            }
            updatedAt   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
            tokenSource = "manual"
        }

        $prov_json | Add-Member -NotePropertyName "lastUsedProvider" -NotePropertyValue "openai-compatible" -Force
        $prov_json.providers | Add-Member -NotePropertyName "openai-compatible" -NotePropertyValue $oai_entry -Force
    }

    Write-Utf8NoBom -FilePath $providers_path -Content ($prov_json | ConvertTo-Json -Depth 10)
    Write-Host "  Synced Cline v4 providers.json ($(if ($is_gemini) { "native gemini | $native_model" } else { "$BaseUrl | $ModelId" }))." -ForegroundColor Green

    # 2. Create or update secrets.json
    $sec_json = $null

    if (Test-Path -Path $secrets_path) {
        Copy-Item -Path $secrets_path -Destination "$secrets_path.bak_$stamp" -Force
        $raw_sec = Get-Content -Path $secrets_path -Raw

        if (-not [string]::IsNullOrWhiteSpace($raw_sec)) {
            try {
                $sec_json = $raw_sec | ConvertFrom-Json
            } catch {
                $sec_json = $null
            }
        }
    }

    if (-not $sec_json) {
        $sec_json = [PSCustomObject]@{}
    }

    if ($is_gemini) {
        $sec_json | Add-Member -NotePropertyName "geminiApiKey" -NotePropertyValue $effective_key -Force
    } else {
        $sec_json | Add-Member -NotePropertyName "openAiApiKey" -NotePropertyValue $effective_key -Force
    }

    Write-Utf8NoBom -FilePath $secrets_path -Content ($sec_json | ConvertTo-Json -Depth 5)
    Write-Host "  Synced Cline v4 secrets.json ($(if ($is_gemini) { "geminiApiKey" } else { "openAiApiKey" }))." -ForegroundColor Green

    # 3. Create or update globalState.json
    $glob_json = $null

    if (Test-Path -Path $global_path) {
        Copy-Item -Path $global_path -Destination "$global_path.bak_$stamp" -Force
        $raw_glob = Get-Content -Path $global_path -Raw

        if (-not [string]::IsNullOrWhiteSpace($raw_glob)) {
            try {
                $glob_json = $raw_glob | ConvertFrom-Json
            } catch {
                $glob_json = $null
            }
        }
    }

    if (-not $glob_json) {
        $glob_json = [PSCustomObject]@{}
    }

    $glob_json | Add-Member -NotePropertyName "welcomeViewCompleted" -NotePropertyValue $true -Force
    $glob_json | Add-Member -NotePropertyName "defaultTerminalProfile" -NotePropertyValue "default" -Force
    $glob_json | Add-Member -NotePropertyName "useAutoCondense" -NotePropertyValue $true -Force

    if ($is_gemini) {
        $glob_json | Add-Member -NotePropertyName "apiProvider" -NotePropertyValue "gemini" -Force
        $glob_json | Add-Member -NotePropertyName "planModeApiProvider" -NotePropertyValue "gemini" -Force
        $glob_json | Add-Member -NotePropertyName "actModeApiProvider" -NotePropertyValue "gemini" -Force
        $glob_json | Add-Member -NotePropertyName "apiModelId" -NotePropertyValue $native_model -Force
        $glob_json | Add-Member -NotePropertyName "planModeApiModelId" -NotePropertyValue $native_model -Force
        $glob_json | Add-Member -NotePropertyName "actModeApiModelId" -NotePropertyValue $native_model -Force
    } else {
        $oai_model_info = [PSCustomObject]@{
            maxTokens      = $MaxTokens
            contextWindow  = $ContextWindow
            supportsImages = $false
            inputPrice     = 0
            outputPrice    = 0
        }

        $glob_json | Add-Member -NotePropertyName "apiProvider" -NotePropertyValue "openai" -Force
        $glob_json | Add-Member -NotePropertyName "planModeApiProvider" -NotePropertyValue "openai" -Force
        $glob_json | Add-Member -NotePropertyName "actModeApiProvider" -NotePropertyValue "openai" -Force
        $glob_json | Add-Member -NotePropertyName "openAiBaseUrl" -NotePropertyValue $BaseUrl -Force
        $glob_json | Add-Member -NotePropertyName "openAiModelId" -NotePropertyValue $ModelId -Force
        $glob_json | Add-Member -NotePropertyName "planModeOpenAiModelId" -NotePropertyValue $ModelId -Force
        $glob_json | Add-Member -NotePropertyName "actModeOpenAiModelId" -NotePropertyValue $ModelId -Force
        $glob_json | Add-Member -NotePropertyName "planModeApiModelId" -NotePropertyValue $ModelId -Force
        $glob_json | Add-Member -NotePropertyName "actModeApiModelId" -NotePropertyValue $ModelId -Force
        $glob_json | Add-Member -NotePropertyName "openAiModelInfo" -NotePropertyValue $oai_model_info -Force
        $glob_json | Add-Member -NotePropertyName "planModeOpenAiModelInfo" -NotePropertyValue $oai_model_info -Force
        $glob_json | Add-Member -NotePropertyName "actModeOpenAiModelInfo" -NotePropertyValue $oai_model_info -Force
    }

    Write-Utf8NoBom -FilePath $global_path -Content ($glob_json | ConvertTo-Json -Depth 10)
    Write-Host "  Synced Cline v4 globalState.json ($ContextWindow ctx / $MaxTokens maxTokens + Auto Condense + Terminal=default)." -ForegroundColor Green
}

function Test-ClineV4ConfigSynced {
    param(
        [string]$AiProvider,
        [string]$ExpectedBaseUrl,
        [string]$ExpectedModel,
        [int]$ExpectedContext = 32768,
        [int]$ExpectedMaxTokens = 16384
    )

    $cline_data     = Join-Path $env:USERPROFILE ".cline\data"
    $providers_path = Join-Path $cline_data "settings\providers.json"
    $secrets_path   = Join-Path $cline_data "secrets.json"
    $global_path    = Join-Path $cline_data "globalState.json"
    $mcp_path       = Get-ClineMcpSettingsPath
    $rule_path      = Join-Path $env:USERPROFILE "Documents\Cline\Rules\always-search-web.md"

    if ((-not (Test-Path -Path $providers_path)) -or (-not (Test-Path -Path $secrets_path)) -or (-not (Test-Path -Path $global_path))) {
        return [PSCustomObject]@{
            Passed = $false
            Detail = "Missing providers.json, secrets.json, or globalState.json in $cline_data"
        }
    }

    try {
        $prov    = Get-Content -Path $providers_path -Raw | ConvertFrom-Json
        $sec     = Get-Content -Path $secrets_path -Raw | ConvertFrom-Json
        $glob    = Get-Content -Path $global_path -Raw | ConvertFrom-Json
        $term_ok = $glob.defaultTerminalProfile -in @("default", "bash", "git-bash", "Git Bash")
        $rule_ok = Test-Path -Path $rule_path
        $mcp_ok  = Test-Path -Path $mcp_path

        if ($AiProvider -eq "gemini") {
            $native_model = $ExpectedModel -replace "^models/", ""
            $gem          = $prov.providers.gemini.settings
            $prov_ok      = ($prov.lastUsedProvider -eq "gemini") -and ($gem.model -eq $native_model) -and (-not [string]::IsNullOrWhiteSpace($gem.apiKey))
            $sec_ok       = -not [string]::IsNullOrWhiteSpace($sec.geminiApiKey)
            $glob_ok      = ($glob.welcomeViewCompleted -eq $true) -and $term_ok -and ($glob.apiProvider -eq "gemini") -and ($glob.planModeApiModelId -eq $native_model)

            if ($prov_ok -and $sec_ok -and $glob_ok -and $rule_ok -and $mcp_ok) {
                return [PSCustomObject]@{
                    Passed = $true
                    Detail = "Synced (Native Gemini | $native_model | Terminal=default | MCP & Global Rule ready)"
                }
            }

            return [PSCustomObject]@{
                Passed = $false
                Detail = "Sync mismatch (providers=$prov_ok, secrets=$sec_ok, globalState=$glob_ok, mcp=$mcp_ok, rule=$rule_ok)"
            }
        } else {
            $oai     = $prov.providers.'openai-compatible'.settings
            $prov_ok = ($prov.lastUsedProvider -eq "openai-compatible") -and ($oai.baseUrl -eq $ExpectedBaseUrl) -and ($oai.model -eq $ExpectedModel) -and (-not [string]::IsNullOrWhiteSpace($oai.apiKey))
            $sec_ok  = -not [string]::IsNullOrWhiteSpace($sec.openAiApiKey)
            $tok_ok  = $glob.openAiModelInfo -and ($glob.openAiModelInfo.contextWindow -eq $ExpectedContext) -and ($glob.openAiModelInfo.maxTokens -eq $ExpectedMaxTokens)
            $glob_ok = ($glob.welcomeViewCompleted -eq $true) -and $term_ok -and $tok_ok -and ($glob.openAiBaseUrl -eq $ExpectedBaseUrl) -and ($glob.openAiModelId -eq $ExpectedModel)

            if ($prov_ok -and $sec_ok -and $glob_ok -and $rule_ok -and $mcp_ok) {
                return [PSCustomObject]@{
                    Passed = $true
                    Detail = "Synced ($ExpectedContext/$ExpectedMaxTokens tokens | Terminal=default | MCP & Global Rule ready | $ExpectedModel)"
                }
            }

            return [PSCustomObject]@{
                Passed = $false
                Detail = "Sync mismatch (providers=$prov_ok, secrets=$sec_ok, globalState=$glob_ok, mcp=$mcp_ok, rule=$rule_ok)"
            }
        }
    } catch {
        return [PSCustomObject]@{
            Passed = $false
            Detail = "Invalid JSON in $cline_data : $($_.Exception.Message)"
        }
    }
}

function Sync-ClinePortableConfig {
    param(
        [string]$IdeToolsRoot,
        [string]$AiProvider,
        [string]$BaseUrl,
        [string]$ModelId,
        [string]$ApiKey,
        [int]$ContextWindow = 32768,
        [int]$MaxTokens = 16384,
        [bool]$AllowBootstrap = $false
    )

    if ($AiProvider -eq "claude-cli") {
        Write-Host "  [OK] Claude Code CLI mode selected; skipping Cline sync." -ForegroundColor DarkGray
        return
    }

    if (Get-Process -Name "VSCodium" -ErrorAction SilentlyContinue) {
        throw "VSCodium is currently running. Close VSCodium completely and re-run so Cline configs are not overwritten on exit."
    }

    Sync-ClineV4UserFiles -AiProvider $AiProvider -BaseUrl $BaseUrl -ModelId $ModelId -ApiKey $ApiKey -ContextWindow $ContextWindow -MaxTokens $MaxTokens
    Sync-ClineGlobalRules

    $codium_exe = Join-Path $IdeToolsRoot "VSCodium\VSCodium.exe"
    $state_db   = Join-Path $IdeToolsRoot "VSCodium\data\user-data\User\globalStorage\state.vscdb"

    if ((-not (Test-Path -Path $state_db)) -and $AllowBootstrap -and (Test-Path -Path $codium_exe)) {
        Write-Host "  Bootstrapping Portable VSCodium database (first launch)..." -ForegroundColor Cyan

        Start-Process -FilePath $codium_exe -WindowStyle Minimized | Out-Null

        $waited = 0

        while ((-not (Test-Path -Path $state_db)) -and ($waited -lt 25)) {
            Start-Sleep -Seconds 1
            $waited++
        }

        Start-Sleep -Seconds 3

        Get-Process -Name "VSCodium" -ErrorAction SilentlyContinue | ForEach-Object {
            $_.CloseMainWindow() | Out-Null
        }

        Start-Sleep -Seconds 2

        Get-Process -Name "VSCodium" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    }

    if (-not (Test-Path -Path $state_db)) {
        Write-Host "  [WARN] state.vscdb not found yet; Cline v4 JSON files were still configured." -ForegroundColor Yellow
        return
    }

    $python_exe = Find-LocalPythonExe -IdeToolsRoot $IdeToolsRoot

    if (-not $python_exe) {
        Write-Host "  [WARN] Python not found to update state.vscdb; Cline v4 JSON files were still configured." -ForegroundColor Yellow
        return
    }

    $py_script = @'
import json
import sqlite3
import sys

db_path = sys.argv[1]
base_url = sys.argv[2]
model_id = sys.argv[3]
provider_key = sys.argv[4]
ctx_window = int(sys.argv[5])
max_tokens = int(sys.argv[6])

conn = sqlite3.connect(db_path)
cur = conn.cursor()

cur.execute("CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
cur.execute("SELECT value FROM ItemTable WHERE key = ?", ("saoudrizwan.claude-dev",))
row = cur.fetchone()

data = {}

if row and row[0]:
    raw = row[0].decode("utf-8") if isinstance(row[0], bytes) else row[0]

    try:
        data = json.loads(raw)
    except Exception:
        data = {}

data["welcomeViewCompleted"] = True
data["defaultTerminalProfile"] = "default"
data["useAutoCondense"] = True

if provider_key == "gemini":
    native_model = model_id[7:] if model_id.startswith("models/") else model_id
    data["apiProvider"] = "gemini"
    data["planModeApiProvider"] = "gemini"
    data["actModeApiProvider"] = "gemini"
    data["apiModelId"] = native_model
    data["planModeApiModelId"] = native_model
    data["actModeApiModelId"] = native_model
else:
    model_info = {
        "maxTokens": max_tokens,
        "contextWindow": ctx_window,
        "supportsImages": False,
        "inputPrice": 0,
        "outputPrice": 0,
    }
    data["apiProvider"] = "openai"
    data["planModeApiProvider"] = "openai"
    data["actModeApiProvider"] = "openai"
    data["openAiBaseUrl"] = base_url
    data["openAiModelId"] = model_id
    data["planModeOpenAiModelId"] = model_id
    data["actModeOpenAiModelId"] = model_id
    data["planModeApiModelId"] = model_id
    data["actModeApiModelId"] = model_id
    data["openAiModelInfo"] = model_info
    data["planModeOpenAiModelInfo"] = model_info
    data["actModeOpenAiModelInfo"] = model_info

cur.execute(
    "INSERT OR REPLACE INTO ItemTable (key, value) VALUES (?, ?)",
    ("saoudrizwan.claude-dev", json.dumps(data))
)

conn.commit()
conn.close()
'@

    $temp_py = Join-Path $env:TEMP "sync_cline_unified.py"

    try {
        Write-Utf8NoBom -FilePath $temp_py -Content $py_script

        $res = Invoke-NativeClean -FilePath $python_exe -Arguments @($temp_py, $state_db, $BaseUrl, $ModelId, $AiProvider, "$ContextWindow", "$MaxTokens")

        if ($res.ExitCode -ne 0) {
            Write-Host "  [WARN] Failed to sync Cline state.vscdb: $($res.Output)" -ForegroundColor Yellow
        } else {
            Write-Host "  Synced Cline state.vscdb (Terminal=default + $ContextWindow/$MaxTokens + $AiProvider | $ModelId)." -ForegroundColor Green
        }
    } finally {
        Remove-Item -Path $temp_py -Force -ErrorAction SilentlyContinue
    }
}

function Find-EdgeExecutable {
    $reg_paths = @(
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
        "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
    )

    foreach ($reg_path in $reg_paths) {
        if (Test-Path -Path $reg_path) {
            $exe_path = (Get-ItemProperty -Path $reg_path -ErrorAction SilentlyContinue).'(default)'

            if (-not [string]::IsNullOrWhiteSpace($exe_path) -and (Test-Path -Path $exe_path)) {
                return $exe_path
            }
        }
    }

    $std_paths = @(
        "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
    )

    foreach ($std_path in $std_paths) {
        if (Test-Path -Path $std_path) {
            return $std_path
        }
    }

    $cmd = Get-Command "msedge.exe" -ErrorAction SilentlyContinue

    if ($cmd -and (Test-Path -Path $cmd.Source)) {
        return $cmd.Source
    }

    return $null
}

function Ensure-NodeJsInstalled {
    Refresh-SessionPath

    if ((Get-Command "node" -ErrorAction SilentlyContinue) -and (Get-Command "npm" -ErrorAction SilentlyContinue)) {
        $node_ver = (Invoke-NativeClean -FilePath "node" -Arguments @("-v")).Output

        Write-Host "  [OK] Node.js is already installed ($node_ver)." -ForegroundColor DarkGray
        return
    }

    if (Get-Command "winget" -ErrorAction SilentlyContinue) {
        Write-Host "  Installing OpenJS.NodeJS.LTS via winget..." -ForegroundColor Cyan

        $wg_res = Invoke-NativeClean -FilePath "winget" -Arguments @(
            "install",
            "-e",
            "--id", "OpenJS.NodeJS.LTS",
            "--accept-package-agreements",
            "--accept-source-agreements"
        )

        Refresh-SessionPath

        if (Get-Command "node" -ErrorAction SilentlyContinue) {
            $node_ver = (Invoke-NativeClean -FilePath "node" -Arguments @("-v")).Output

            Write-Host "  Node.js LTS ready ($node_ver)." -ForegroundColor Green
            return
        }

        Write-Host "  [WARN] winget did not make node available (exit $($wg_res.ExitCode)); falling back to direct nodejs.org MSI..." -ForegroundColor Yellow
    } else {
        Write-Host "  winget not available; downloading official Node.js LTS MSI from nodejs.org..." -ForegroundColor Cyan
    }

    $lts_release = (Invoke-RestMethod -Uri "https://nodejs.org/dist/index.json" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }) | Where-Object { $_.lts -ne $false } | Select-Object -First 1

    if (-not $lts_release) {
        throw "Could not resolve latest Node.js LTS release from nodejs.org."
    }

    $node_arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "x64" }
    $node_ver  = $lts_release.version
    $msi_name  = "node-$node_ver-$node_arch.msi"
    $msi_url   = "https://nodejs.org/dist/$node_ver/$msi_name"
    $temp_msi  = Join-Path $env:TEMP $msi_name

    try {
        Write-Host "  Downloading $msi_name..." -ForegroundColor Cyan
        Invoke-FastDownload -Uri $msi_url -OutFile $temp_msi

        Write-Host "  Installing $msi_name silently..." -ForegroundColor Cyan
        $msi_proc = Start-Process -FilePath "msiexec.exe" -ArgumentList "/i `"$temp_msi`" /qn /norestart" -Wait -PassThru

        if ($msi_proc.ExitCode -notin @(0, 3010)) {
            throw "msiexec.exe failed installing $msi_name with exit code $($msi_proc.ExitCode)."
        }
    } finally {
        Remove-Item -Path $temp_msi -Force -ErrorAction SilentlyContinue
    }

    Refresh-SessionPath

    if (-not (Get-Command "node" -ErrorAction SilentlyContinue)) {
        throw "Node.js MSI completed, but node.exe is not yet on PATH. Open a new terminal and re-run."
    }

    $installed_ver = (Invoke-NativeClean -FilePath "node" -Arguments @("-v")).Output
    Write-Host "  Node.js LTS ready ($installed_ver)." -ForegroundColor Green
}

function Update-ClineMcpConfig {
    param(
        [string]$AiProvider,
        [ValidateSet("WebBrowser", "SearchOnly")]
        [string]$McpProfile = "WebBrowser"
    )

    Ensure-NodeJsInstalled

    $mcp_file = Get-ClineMcpSettingsPath
    $mcp_dir  = Split-Path -Path $mcp_file -Parent

    if (-not (Test-Path -Path $mcp_dir)) {
        New-Item -ItemType Directory -Path $mcp_dir -Force | Out-Null
    }

    $edge_path = Find-EdgeExecutable

    if (-not $edge_path) {
        $edge_path = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    }

    $is_xeon        = ($AiProvider -eq "dell-xeon-ollama")
    $enable_browser = ($McpProfile -eq "WebBrowser")
    $ib_mcp_script  = Join-Path $env:USERPROFILE ".integrated-browser-mcp\mcp-server.mjs"

    $integrated_browser_cfg = [PSCustomObject]@{
        command     = "node"
        args        = @($ib_mcp_script)
        disabled    = (-not $enable_browser)
        autoApprove = @()
    }

    $chrome_devtools_cfg = [PSCustomObject]@{
        command     = "npx"
        args        = @(
            "-y",
            "chrome-devtools-mcp@latest",
            "--slim",
            "--headless",
            "--no-usage-statistics",
            "--executablePath",
            $edge_path
        )
        disabled    = $true
        autoApprove = @()
    }

    $searxng_cfg = [PSCustomObject]@{
        command     = "npx"
        args        = @("-y", "mcp-searxng")
        env         = [PSCustomObject]@{
            SEARXNG_URL = "http://192.168.0.16:8081"
        }
        disabled    = (-not $is_xeon)
        autoApprove = @("searxng_web_search")
    }

    $ddg_cfg = [PSCustomObject]@{
        command     = "npx"
        args        = @("-y", "@ericthered926/duckduckgo-mcp-server")
        disabled    = $is_xeon
        autoApprove = @("search")
    }

    if (Test-Path -Path $mcp_file) {
        $mcp_json = Get-Content -Path $mcp_file -Raw | ConvertFrom-Json
    } else {
        $mcp_json = [PSCustomObject]@{ mcpServers = [PSCustomObject]@{} }
    }

    if (-not ($mcp_json.PSObject.Properties.Name -contains "mcpServers")) {
        $mcp_json | Add-Member -NotePropertyName "mcpServers" -NotePropertyValue ([PSCustomObject]@{})
    }

    $changed = $false

    $desired_servers = [ordered]@{
        "integrated-browser" = $integrated_browser_cfg
        "chrome-devtools"    = $chrome_devtools_cfg
        "searxng"            = $searxng_cfg
        "duckduckgo"         = $ddg_cfg
    }

    foreach ($srv_key in $desired_servers.Keys) {
        $srv_val = $desired_servers[$srv_key]

        if ($mcp_json.mcpServers.PSObject.Properties.Name -contains $srv_key) {
            if (($mcp_json.mcpServers.$srv_key | ConvertTo-Json -Compress) -ne ($srv_val | ConvertTo-Json -Compress)) {
                $mcp_json.mcpServers.$srv_key = $srv_val
                $changed = $true
            }
        } else {
            $mcp_json.mcpServers | Add-Member -NotePropertyName $srv_key -NotePropertyValue $srv_val
            $changed = $true
        }
    }

    $active_search = if ($is_xeon) { "searxng (auto-approved)" } else { "duckduckgo (auto-approved)" }
    $browser_state = if ($enable_browser) { "integrated-browser ON" } else { "integrated-browser OFF (token-lean)" }

    if (-not $changed) {
        Write-Host "  [OK] Cline v4 MCP config already up to date ($browser_state + $active_search)." -ForegroundColor DarkGray
        return
    }

    if (Test-Path -Path $mcp_file) {
        $mcp_backup = "$mcp_file.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"

        Copy-Item -Path $mcp_file -Destination $mcp_backup -Force
        Write-Host "  Backed up Cline MCP config to: $mcp_backup" -ForegroundColor DarkGray
    }

    Write-Utf8NoBom -FilePath $mcp_file -Content ($mcp_json | ConvertTo-Json -Depth 10)
    Write-Host "  Updated Cline v4 MCP settings ($browser_state + $active_search): $mcp_file" -ForegroundColor Green
}

# ==============================================================================
# SHARED CORE: PORTABLE IDE SUITE FUNCTIONS
# ==============================================================================

function Ensure-VcRedistX64 {
    $vc_dll = Join-Path $env:SystemRoot "System32\vcruntime140.dll"

    if (Test-Path -Path $vc_dll) {
        Write-Host "  [OK] Visual C++ Redistributable (x64) already present." -ForegroundColor DarkGray
        return
    }

    if (Get-Command "winget" -ErrorAction SilentlyContinue) {
        Write-Host "  Installing Microsoft Visual C++ Redistributable (x64) via winget..." -ForegroundColor Cyan

        $wg_res = Invoke-NativeClean -FilePath "winget" -Arguments @(
            "install",
            "-e",
            "--id", "Microsoft.VCRedist.2015+.x64",
            "--accept-package-agreements",
            "--accept-source-agreements"
        )

        if (($wg_res.ExitCode -eq 0) -or (Test-Path -Path $vc_dll)) {
            Write-Host "  Visual C++ Redistributable (x64) ready." -ForegroundColor Green
            return
        }

        Write-Host "  [WARN] winget VC++ install failed; falling back to direct Microsoft installer..." -ForegroundColor Yellow
    }

    $vc_url  = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
    $temp_vc = Join-Path $env:TEMP "vc_redist.x64.exe"

    try {
        Write-Host "  Downloading Visual C++ Redistributable (x64) directly from Microsoft..." -ForegroundColor Cyan
        Invoke-FastDownload -Uri $vc_url -OutFile $temp_vc

        $proc = Start-Process -FilePath $temp_vc -ArgumentList "/install /quiet /norestart" -Wait -PassThru

        if ($proc.ExitCode -notin @(0, 1638, 3010)) {
            throw "vc_redist.x64.exe exited with code $($proc.ExitCode)."
        }

        Write-Host "  Visual C++ Redistributable (x64) installed." -ForegroundColor Green
    } finally {
        Remove-Item -Path $temp_vc -Force -ErrorAction SilentlyContinue
    }
}

function Ensure-GitForWindows {
    $existing_bash = Find-GitBashExecutable

    if ($existing_bash) {
        Write-Host "  [OK] Git for Windows (Git Bash) already installed ($existing_bash)." -ForegroundColor DarkGray
        return
    }

    if (Get-Command "winget" -ErrorAction SilentlyContinue) {
        Write-Host "  Installing Git for Windows (Git Bash) via winget..." -ForegroundColor Cyan

        $wg_res = Invoke-NativeClean -FilePath "winget" -Arguments @(
            "install",
            "-e",
            "--id", "Git.Git",
            "--accept-package-agreements",
            "--accept-source-agreements"
        )

        Refresh-SessionPath

        if (($wg_res.ExitCode -eq 0) -or (Find-GitBashExecutable)) {
            Write-Host "  Git for Windows installed." -ForegroundColor Green
            return
        }

        Write-Host "  [WARN] winget Git install failed; falling back to direct GitHub installer..." -ForegroundColor Yellow
    }

    Write-Host "  Querying GitHub for latest Git for Windows x64 installer..." -ForegroundColor Cyan

    $git_rel   = Invoke-RestMethod -Uri "https://api.github.com/repos/git-for-windows/git/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
    $git_asset = $git_rel.assets | Where-Object { $_.name -match "^Git-.*-64-bit\.exe$" } | Select-Object -First 1

    if (-not $git_asset) {
        throw "Could not locate Git for Windows 64-bit installer on GitHub Releases."
    }

    $temp_git = Join-Path $env:TEMP $git_asset.name

    try {
        Write-Host "  Downloading $($git_asset.name)..." -ForegroundColor Cyan
        Invoke-FastDownload -Uri $git_asset.browser_download_url -OutFile $temp_git

        Write-Host "  Installing Git for Windows silently..." -ForegroundColor Cyan
        $proc = Start-Process -FilePath $temp_git -ArgumentList "/VERYSILENT /NORESTART /NOCANCEL /SP-" -Wait -PassThru

        if ($proc.ExitCode -ne 0) {
            throw "Git for Windows installer exited with code $($proc.ExitCode)."
        }

        Refresh-SessionPath
        Write-Host "  Git for Windows installed." -ForegroundColor Green
    } finally {
        Remove-Item -Path $temp_git -Force -ErrorAction SilentlyContinue
    }
}

function Test-VSCodiumHealthy {
    param(
        [string]$CodiumRoot,
        [string]$CodiumExe,
        [string]$CodiumCli
    )

    if ((-not (Test-Path -Path $CodiumExe)) -or (-not (Test-Path -Path $CodiumCli))) {
        return [PSCustomObject]@{
            Healthy = $false
            Reason  = "Missing VSCodium.exe or bin\codium.cmd"
        }
    }

    $spdlog_node = Join-Path $CodiumRoot "resources\app\node_modules.asar.unpacked\@vscode\spdlog\build\Release\spdlog.node"

    if (-not (Test-Path -Path $spdlog_node)) {
        return [PSCustomObject]@{
            Healthy = $false
            Reason  = "Missing native module spdlog.node (incomplete extraction)"
        }
    }

    $probe_res = Invoke-NativeClean -FilePath $CodiumCli -Arguments @("--list-extensions")

    if (($probe_res.ExitCode -ne 0) -or ($probe_res.Output -match "ERR_DLOPEN_FAILED")) {
        return [PSCustomObject]@{
            Healthy = $false
            Reason  = "codium.cmd failed native module load (ERR_DLOPEN_FAILED)"
        }
    }

    return [PSCustomObject]@{
        Healthy = $true
        Reason  = "OK"
    }
}

function New-AppShortcut {
    param(
        [string]$DirectoryPath,
        [string]$ShortcutName,
        [string]$TargetPath,
        [string]$WorkingDir,
        [string]$IconLocation,
        [int]$WindowStyle = 1
    )

    $shortcut_path = Join-Path $DirectoryPath "$ShortcutName.lnk"

    $wsh_shell                 = New-Object -ComObject WScript.Shell
    $shortcut                  = $wsh_shell.CreateShortcut($shortcut_path)
    $shortcut.TargetPath       = $TargetPath
    $shortcut.WorkingDirectory = $WorkingDir

    if (-not [string]::IsNullOrWhiteSpace($IconLocation)) {
        $shortcut.IconLocation = $IconLocation
    }

    $shortcut.WindowStyle = $WindowStyle
    $shortcut.Save()

    return $shortcut_path
}

function Test-ProgramAlreadyInstalled {
    param(
        [bool]$PortableExistedBeforeRun,
        [string[]]$DisplayNamePatterns = @(),
        [string[]]$KnownExePaths = @()
    )

    if ($PortableExistedBeforeRun) {
        return $true
    }

    foreach ($exe_path in $KnownExePaths) {
        if (-not [string]::IsNullOrWhiteSpace($exe_path) -and (Test-Path -Path $exe_path)) {
            return $true
        }
    }

    if ($DisplayNamePatterns.Count -gt 0) {
        $uninstall_roots = @(
            "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
            "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
            "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
        )

        try {
            $installed_names = @(
                Get-ItemProperty -Path $uninstall_roots -ErrorAction SilentlyContinue |
                    Where-Object { -not [string]::IsNullOrWhiteSpace($_.DisplayName) } |
                    Select-Object -ExpandProperty DisplayName
            )

            foreach ($pattern in $DisplayNamePatterns) {
                if ($installed_names | Where-Object { $_ -like $pattern }) {
                    return $true
                }
            }
        } catch {
            # Ignore inaccessible registry keys
        }
    }

    return $false
}

function New-DesktopShortcutIfFresh {
    param(
        [string]$AppLabel,
        [bool]$AlreadyInstalled,
        [string]$DirectoryPath,
        [string]$ShortcutName,
        [string]$TargetPath,
        [string]$WorkingDir,
        [string]$IconLocation,
        [int]$WindowStyle = 1
    )

    if ($AlreadyInstalled) {
        Write-Host "  [OK] $AppLabel already installed; skipping Desktop shortcut creation." -ForegroundColor DarkGray
        return $null
    }

    $shortcut_path = Join-Path $DirectoryPath "$ShortcutName.lnk"

    if (Test-Path -Path $shortcut_path) {
        Write-Host "  [OK] Desktop shortcut already exists: $shortcut_path" -ForegroundColor DarkGray
        return $shortcut_path
    }

    $created_path = New-AppShortcut `
        -DirectoryPath $DirectoryPath `
        -ShortcutName $ShortcutName `
        -TargetPath $TargetPath `
        -WorkingDir $WorkingDir `
        -IconLocation $IconLocation `
        -WindowStyle $WindowStyle

    Write-Host "  Created Desktop shortcut: $created_path" -ForegroundColor Green

    return $created_path
}

function Register-NotepadPlusPlusIntegration {
    param(
        [string]$NppExePath
    )

    $start_menu_dir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $npp_dir        = Split-Path -Path $NppExePath -Parent

    New-AppShortcut `
        -DirectoryPath $start_menu_dir `
        -ShortcutName "Notepad++ Portable" `
        -TargetPath $NppExePath `
        -WorkingDir $npp_dir `
        -IconLocation "$NppExePath,0" `
        -WindowStyle 1 | Out-Null

    $reg_base = "HKCU\Software\Classes\*\shell\EditWithNotepadPlusPlus"
    $reg_cmd  = "$reg_base\command"

    & reg.exe add $reg_base /ve /d "Edit with Notepad++" /f | Out-Null
    & reg.exe add $reg_base /v "Icon" /d "$NppExePath,0" /f | Out-Null
    & reg.exe add $reg_cmd /ve /d "\`"$NppExePath\`" \`"%1\`"" /f | Out-Null

    Write-Host "  Registered Notepad++ Portable in Windows Search & Explorer right-click menu." -ForegroundColor Green
}

function Invoke-IdeSuiteWorkflow {
    param(
        [string]$IdeToolsRoot,
        [PSCustomObject]$AiConfig,
        [ValidateSet("WebBrowser", "SearchOnly")]
        [string]$McpProfile = "SearchOnly"
    )

    $desktop_path = [Environment]::GetFolderPath("Desktop")
    $dev_root     = Split-Path -Path $IdeToolsRoot -Parent

    if ([string]::IsNullOrWhiteSpace($dev_root)) {
        $dev_root = "C:\Development"
    }

    $ai_provider = $AiConfig.Provider
    $ai_base_url = $AiConfig.BaseUrl
    $ai_model    = $AiConfig.Model
    $ai_api_key  = $AiConfig.ApiKey
    $ai_ctx      = $AiConfig.ContextWindow
    $ai_max_out  = $AiConfig.MaxTokens

    if (-not (Test-Path -Path $IdeToolsRoot)) {
        New-Item -ItemType Directory -Path $IdeToolsRoot -Force | Out-Null
    }

    Write-Host "`n=== Shared Core: Portable IDE Suite ($IdeToolsRoot) ===" -ForegroundColor Cyan

    Write-Host "`n[CORE 1/10] Checking system prerequisites (VC++ x64 & Git for Windows)..." -ForegroundColor Cyan
    Ensure-VcRedistX64
    Ensure-GitForWindows

    $codium_root     = Join-Path $IdeToolsRoot "VSCodium"
    $codium_data_dir = Join-Path $codium_root "data"
    $continue_dir    = Join-Path $codium_data_dir "continue-data"
    $codium_exe      = Join-Path $codium_root "VSCodium.exe"
    $codium_cli      = Join-Path $codium_root "bin\codium.cmd"

    $codium_already_installed = Test-ProgramAlreadyInstalled `
        -PortableExistedBeforeRun (Test-Path -Path $codium_exe) `
        -DisplayNamePatterns @("*VSCodium*") `
        -KnownExePaths @(
            (Join-Path $env:LOCALAPPDATA "Programs\VSCodium\VSCodium.exe"),
            "C:\Program Files\VSCodium\VSCodium.exe"
        )

    Write-Host "`n[CORE 2/10] Checking Portable VSCodium health at $codium_root..." -ForegroundColor Cyan

    $codium_health = Test-VSCodiumHealthy -CodiumRoot $codium_root -CodiumExe $codium_exe -CodiumCli $codium_cli

    if (-not $codium_health.Healthy) {
        if (Test-Path -Path $codium_root) {
            Write-Host "  [WARN] VSCodium needs repair ($($codium_health.Reason)). Preserving portable data..." -ForegroundColor Yellow

            if (Get-Process -Name "VSCodium" -ErrorAction SilentlyContinue) {
                throw "VSCodium is currently running. Close VSCodium and re-run this script to complete the repair."
            }
        }

        $data_rescue_dir = $null

        if (Test-Path -Path $codium_data_dir) {
            $data_rescue_dir = Join-Path $env:TEMP ("vscodium_data_rescue_" + (Get-Date -Format "yyyyMMdd_HHmmss"))

            Move-Item -Path $codium_data_dir -Destination $data_rescue_dir -Force
            Write-Host "  Backed up portable data to: $data_rescue_dir" -ForegroundColor DarkGray
        }

        try {
            if (Test-Path -Path $codium_root) {
                Remove-Item -Path $codium_root -Recurse -Force
            }

            New-Item -ItemType Directory -Path $codium_root -Force | Out-Null

            Write-Host "  Querying GitHub for latest VSCodium Windows x64 portable ZIP..." -ForegroundColor Cyan

            $codium_release = Invoke-RestMethod -Uri "https://api.github.com/repos/VSCodium/vscodium/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
            $codium_asset   = $codium_release.assets | Where-Object { $_.name -match "^VSCodium-win32-x64-.*\.zip$" } | Select-Object -First 1

            if (-not $codium_asset) {
                throw "Could not locate a VSCodium-win32-x64 ZIP on GitHub Releases."
            }

            $temp_zip = Join-Path $env:TEMP $codium_asset.name

            try {
                Write-Host "  Downloading $($codium_asset.name)..." -ForegroundColor Cyan
                Invoke-FastDownload -Uri $codium_asset.browser_download_url -OutFile $temp_zip

                Write-Host "  Extracting cleanly to $codium_root..." -ForegroundColor Cyan
                Expand-ZipSafe -ZipPath $temp_zip -DestinationPath $codium_root
                Write-Host "  Portable VSCodium extracted." -ForegroundColor Green
            } finally {
                Remove-Item -Path $temp_zip -Force -ErrorAction SilentlyContinue
            }
        } finally {
            if ($data_rescue_dir -and (Test-Path -Path $data_rescue_dir)) {
                if (-not (Test-Path -Path $codium_root)) {
                    New-Item -ItemType Directory -Path $codium_root -Force | Out-Null
                }

                Move-Item -Path $data_rescue_dir -Destination $codium_data_dir -Force
                Write-Host "  Restored portable data folder." -ForegroundColor Green
            }
        }

        $post_health = Test-VSCodiumHealthy -CodiumRoot $codium_root -CodiumExe $codium_exe -CodiumCli $codium_cli

        if (-not $post_health.Healthy) {
            throw "VSCodium failed health check after fresh extraction: $($post_health.Reason)"
        }
    } else {
        Write-Host "  [OK] Portable VSCodium is healthy." -ForegroundColor DarkGray
    }

    foreach ($dir in @($codium_data_dir, $continue_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
    }

    Write-Host "`n[CORE 3/10] Installing core VSCodium AI & web extensions..." -ForegroundColor Cyan

    $extensions = @(
        "saoudrizwan.claude-dev",
        "Continue.continue",
        "ritwickdey.LiveServer",
        "bmewburn.vscode-intelephense-client",
        "xdebug.php-debug",
        "esbenp.prettier-vscode"
    )

    foreach ($ext_id in $extensions) {
        Install-VSCodiumExtensionSafe -IdeToolsRoot $IdeToolsRoot -ExtensionId $ext_id
    }

    Write-Host "`n[CORE 4/10] Syncing Continue.dev config.yaml, VSCodium settings & root launcher..." -ForegroundColor Cyan

    $continue_yaml_path = Join-Path $continue_dir "config.yaml"

    Sync-ContinueConfigYaml -ContinueDir $continue_dir -AiProvider $ai_provider -BaseUrl $ai_base_url -ModelId $ai_model -ApiKey $ai_api_key
    Sync-VSCodiumUserSettings -IdeToolsRoot $IdeToolsRoot

    $codium_launcher  = Join-Path $IdeToolsRoot "launch_codium.bat"
    $codium_bat_lines = @(
        "@ECHO OFF",
        "SETLOCAL",
        "SET `"CONTINUE_GLOBAL_DIR=%~dp0VSCodium\data\continue-data`"",
        "START `"`" `"%~dp0VSCodium\VSCodium.exe`" %*"
    )

    Set-Content -Path $codium_launcher -Value ($codium_bat_lines -join "`r`n") -Encoding ASCII
    Write-Host "  Ready: $codium_launcher" -ForegroundColor Green

    New-DesktopShortcutIfFresh `
        -AppLabel "VSCodium" `
        -AlreadyInstalled $codium_already_installed `
        -DirectoryPath $desktop_path `
        -ShortcutName "VSCodium Portable (AI)" `
        -TargetPath $codium_launcher `
        -WorkingDir $IdeToolsRoot `
        -IconLocation "$codium_exe,0" `
        -WindowStyle 7 | Out-Null

    $npp_root = Join-Path $IdeToolsRoot "Notepad++"
    $npp_exe  = Join-Path $npp_root "notepad++.exe"

    Write-Host "`n[CORE 5/10] Checking Notepad++ Portable at $npp_root..." -ForegroundColor Cyan

    if (-not (Test-Path -Path $npp_exe)) {
        New-Item -ItemType Directory -Path $npp_root -Force | Out-Null

        $npp_release = Invoke-RestMethod -Uri "https://api.github.com/repos/notepad-plus-plus/notepad-plus-plus/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
        $npp_asset   = $npp_release.assets | Where-Object { $_.name -match "^npp\..*\.portable\.x64\.zip$" } | Select-Object -First 1

        if (-not $npp_asset) {
            throw "Could not locate a Notepad++ portable x64 ZIP on GitHub Releases."
        }

        $temp_npp = Join-Path $env:TEMP $npp_asset.name

        try {
            Write-Host "  Downloading $($npp_asset.name)..." -ForegroundColor Cyan
            Invoke-FastDownload -Uri $npp_asset.browser_download_url -OutFile $temp_npp

            Write-Host "  Extracting to $npp_root..." -ForegroundColor Cyan
            Expand-ZipSafe -ZipPath $temp_npp -DestinationPath $npp_root
            Write-Host "  Notepad++ Portable extracted." -ForegroundColor Green
        } finally {
            Remove-Item -Path $temp_npp -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  [OK] Notepad++ Portable already exists." -ForegroundColor DarkGray
    }

    Register-NotepadPlusPlusIntegration -NppExePath $npp_exe

    $nb_root      = Join-Path $IdeToolsRoot "NetBeans"
    $nb_bin_dir   = Join-Path $nb_root "netbeans"
    $nb_exe       = Join-Path $nb_bin_dir "bin\netbeans64.exe"
    $nb_jdk_dir   = Join-Path $nb_root "jdk"
    $nb_user_dir  = Join-Path $nb_root "userdir"
    $nb_cache_dir = Join-Path $nb_root "cachedir"

    $nb_already_installed = Test-ProgramAlreadyInstalled `
        -PortableExistedBeforeRun (Test-Path -Path $nb_exe) `
        -DisplayNamePatterns @("*NetBeans*") `
        -KnownExePaths @(
            "C:\Program Files\NetBeans*\netbeans\bin\netbeans64.exe",
            "C:\Program Files (x86)\NetBeans*\netbeans\bin\netbeans64.exe"
        )

    Write-Host "`n[CORE 6/10] Checking Apache NetBeans Portable & Temurin JDK 21 at $nb_root..." -ForegroundColor Cyan

    foreach ($dir in @($nb_root, $nb_user_dir, $nb_cache_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
    }

    $jdk_java_exe = Get-ChildItem -Path $nb_jdk_dir -Filter "java.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1

    if (-not $jdk_java_exe) {
        Write-Host "  Downloading Portable Eclipse Temurin JDK 21 (x64)..." -ForegroundColor Cyan

        $temp_jdk = Join-Path $env:TEMP "temurin-jdk21-win-x64.zip"
        $jdk_url  = "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jdk/hotspot/normal/eclipse?project=jdk"

        try {
            Invoke-FastDownload -Uri $jdk_url -OutFile $temp_jdk
            Expand-ZipSafe -ZipPath $temp_jdk -DestinationPath $nb_jdk_dir
            $jdk_java_exe = Get-ChildItem -Path $nb_jdk_dir -Filter "java.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
            Write-Host "  Portable JDK ready." -ForegroundColor Green
        } finally {
            Remove-Item -Path $temp_jdk -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  [OK] Portable JDK already present." -ForegroundColor DarkGray
    }

    $resolved_jdk_home = Split-Path -Path (Split-Path -Path $jdk_java_exe.FullName -Parent) -Parent

    if (-not (Test-Path -Path $nb_exe)) {
        $nb_release = Invoke-RestMethod -Uri "https://api.github.com/repos/apache/netbeans/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
        $nb_ver     = $nb_release.tag_name.TrimStart("v")
        $nb_url     = "https://dlcdn.apache.org/netbeans/netbeans/$nb_ver/netbeans-$nb_ver-bin.zip"
        $temp_nb    = Join-Path $env:TEMP "netbeans-$nb_ver-bin.zip"

        try {
            Write-Host "  Downloading NetBeans $nb_ver..." -ForegroundColor Cyan
            Invoke-FastDownload -Uri $nb_url -OutFile $temp_nb

            Write-Host "  Extracting NetBeans to $nb_root..." -ForegroundColor Cyan
            Expand-ZipSafe -ZipPath $temp_nb -DestinationPath $nb_root
            Write-Host "  Apache NetBeans $nb_ver extracted." -ForegroundColor Green
        } finally {
            Remove-Item -Path $temp_nb -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  [OK] Apache NetBeans Portable already exists." -ForegroundColor DarkGray
    }

    $nb_launcher  = Join-Path $nb_root "launch_netbeans.bat"
    $nb_bat_lines = @(
        "@ECHO OFF",
        "SETLOCAL",
        "START `"`" `"%~dp0netbeans\bin\netbeans64.exe`" --jdkhome `"$resolved_jdk_home`" --userdir `"%~dp0userdir`" --cachedir `"%~dp0cachedir`" %*"
    )

    Set-Content -Path $nb_launcher -Value ($nb_bat_lines -join "`r`n") -Encoding ASCII
    Write-Host "  Ready: $nb_launcher" -ForegroundColor Green

    New-DesktopShortcutIfFresh `
        -AppLabel "Apache NetBeans" `
        -AlreadyInstalled $nb_already_installed `
        -DirectoryPath $desktop_path `
        -ShortcutName "Apache NetBeans Portable" `
        -TargetPath $nb_launcher `
        -WorkingDir $nb_root `
        -IconLocation "$nb_exe,0" `
        -WindowStyle 7 | Out-Null

    $thonny_root = Join-Path $IdeToolsRoot "Thonny"
    $thonny_exe  = Join-Path $thonny_root "thonny.exe"

    $thonny_already_installed = Test-ProgramAlreadyInstalled `
        -PortableExistedBeforeRun (Test-Path -Path $thonny_exe) `
        -DisplayNamePatterns @("*Thonny*") `
        -KnownExePaths @(
            (Join-Path $env:LOCALAPPDATA "Programs\Thonny\thonny.exe"),
            "C:\Program Files\Thonny\thonny.exe",
            "C:\Program Files (x86)\Thonny\thonny.exe"
        )

    Write-Host "`n[CORE 7/10] Checking Thonny Portable at $thonny_root..." -ForegroundColor Cyan

    if (-not (Test-Path -Path $thonny_exe)) {
        New-Item -ItemType Directory -Path $thonny_root -Force | Out-Null

        $thonny_release = Invoke-RestMethod -Uri "https://api.github.com/repos/thonny/thonny/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
        $thonny_asset   = $thonny_release.assets | Where-Object { $_.name -match "^thonny-.*-windows-portable-x64\.zip$" } | Select-Object -First 1

        if (-not $thonny_asset) {
            $thonny_asset = $thonny_release.assets | Where-Object { $_.name -match "^thonny-.*-windows-portable\.zip$" } | Select-Object -First 1
        }

        if (-not $thonny_asset) {
            throw "Could not locate a Thonny Windows portable ZIP on GitHub Releases."
        }

        $temp_thonny = Join-Path $env:TEMP $thonny_asset.name

        try {
            Write-Host "  Downloading $($thonny_asset.name)..." -ForegroundColor Cyan
            Invoke-FastDownload -Uri $thonny_asset.browser_download_url -OutFile $temp_thonny

            Write-Host "  Extracting to $thonny_root..." -ForegroundColor Cyan
            Expand-ZipSafe -ZipPath $temp_thonny -DestinationPath $thonny_root
            Write-Host "  Thonny Portable extracted." -ForegroundColor Green
        } finally {
            Remove-Item -Path $temp_thonny -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  [OK] Thonny Portable already exists." -ForegroundColor DarkGray
    }

    Write-Host "  Ready: $thonny_exe" -ForegroundColor Green

    New-DesktopShortcutIfFresh `
        -AppLabel "Thonny" `
        -AlreadyInstalled $thonny_already_installed `
        -DirectoryPath $desktop_path `
        -ShortcutName "Thonny Portable" `
        -TargetPath $thonny_exe `
        -WorkingDir $thonny_root `
        -IconLocation "$thonny_exe,0" `
        -WindowStyle 1 | Out-Null

    Write-Host "`n[CORE 8/10] Fully configuring Cline (Git Bash + v4 JSON + Global Rule + MCPs)..." -ForegroundColor Cyan
    Sync-ClinePortableConfig -IdeToolsRoot $IdeToolsRoot -AiProvider $ai_provider -BaseUrl $ai_base_url -ModelId $ai_model -ApiKey $ai_api_key -ContextWindow $ai_ctx -MaxTokens $ai_max_out -AllowBootstrap $true
    Update-ClineMcpConfig -AiProvider $ai_provider -McpProfile $McpProfile

    Write-Host "`n[CORE 9/10] Creating missing project & IDE template folders (.clinerules & README.md)..." -ForegroundColor Cyan
    Ensure-WorkspaceTemplates -DevRoot $dev_root -IdeToolsRoot $IdeToolsRoot

    Write-Host "`n[CORE 10/10] Verifying Shared Core Portable IDE Suite..." -ForegroundColor Cyan

    $failures = 0

    $vc_ok  = Test-Path -Path (Join-Path $env:SystemRoot "System32\vcruntime140.dll")
    $git_ok = $null -ne (Find-GitBashExecutable)
    $failures += Write-CheckResult -Passed ($vc_ok -and $git_ok) -Name "System Prerequisites" -Detail $(if ($vc_ok -and $git_ok) { "VC++ x64 & Git Bash verified" } else { "VC++=$vc_ok, GitBash=$git_ok" })

    $final_health = Test-VSCodiumHealthy -CodiumRoot $codium_root -CodiumExe $codium_exe -CodiumCli $codium_cli
    $codium_ver   = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--version")
    $codium_ok    = $final_health.Healthy -and (Test-Path -Path $codium_launcher) -and ($codium_ver.ExitCode -eq 0)
    $codium_line  = ($codium_ver.Output -split "`r?`n")[0]
    $failures += Write-CheckResult -Passed $codium_ok -Name "VSCodium Portable" -Detail $(if ($codium_ok) { "Version $codium_line ($codium_launcher)" } else { $final_health.Reason })

    $usr_check = Test-VSCodiumUserSettingsConfigured -IdeToolsRoot $IdeToolsRoot
    $failures += Write-CheckResult -Passed $usr_check.Passed -Name "VSCodium Settings" -Detail $usr_check.Detail

    $ext_res        = Invoke-NativeClean -FilePath $codium_cli -Arguments @("--list-extensions")
    $installed_exts = $ext_res.Output -split "`r?`n"
    $missing_exts   = @($extensions | Where-Object { $installed_exts -notcontains $_ })
    $failures += Write-CheckResult -Passed ($missing_exts.Count -eq 0) -Name "Core Extensions" -Detail $(if ($missing_exts.Count -eq 0) { "All $($extensions.Count) core extensions installed" } else { "Missing: $($missing_exts -join ', ')" })

    if ($ai_provider -ne "claude-cli") {
        $cont_ok = (Test-Path -Path $continue_yaml_path) -and ((Get-Content -Path $continue_yaml_path -Raw) -match [regex]::Escape($ai_base_url)) -and ((Get-Content -Path $continue_yaml_path -Raw) -match [regex]::Escape($ai_model))
        $failures += Write-CheckResult -Passed $cont_ok -Name "Continue config.yaml" -Detail $(if ($cont_ok) { "Synced to $ai_base_url ($ai_model)" } else { "Mismatch in $continue_yaml_path" })

        $cline_v4 = Test-ClineV4ConfigSynced -AiProvider $ai_provider -ExpectedBaseUrl $ai_base_url -ExpectedModel $ai_model -ExpectedContext $ai_ctx -ExpectedMaxTokens $ai_max_out
        $failures += Write-CheckResult -Passed $cline_v4.Passed -Name "Cline v4 Config" -Detail $cline_v4.Detail
    }

    $npp_start_lnk = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Notepad++ Portable.lnk"
    $reg_check     = Invoke-NativeClean -FilePath "reg.exe" -Arguments @("query", "HKCU\Software\Classes\*\shell\EditWithNotepadPlusPlus\command")
    $npp_ok        = (Test-Path -Path $npp_exe) -and (Test-Path -Path $npp_start_lnk) -and ($reg_check.ExitCode -eq 0)
    $failures += Write-CheckResult -Passed $npp_ok -Name "Notepad++ Portable" -Detail $(if ($npp_ok) { "Binary, Start Menu & Explorer context menu verified" } else { "Binary, shortcut, or registry key missing" })

    $java_ver  = Invoke-NativeClean -FilePath $jdk_java_exe.FullName -Arguments @("-version")
    $java_line = ($java_ver.Output -split "`r?`n")[0]
    $nb_ok     = (Test-Path -Path $nb_exe) -and (Test-Path -Path $nb_launcher) -and ($java_ver.ExitCode -eq 0)
    $failures += Write-CheckResult -Passed $nb_ok -Name "NetBeans & Temurin JDK" -Detail $(if ($nb_ok) { "Ready ($java_line)" } else { "Launcher or JDK check failed" })

    $py_exe    = Find-LocalPythonExe -IdeToolsRoot $IdeToolsRoot
    $py_ok     = $false
    $py_detail = "Python not found"

    if ($py_exe) {
        $py_ver    = Invoke-NativeClean -FilePath $py_exe -Arguments @("--version")
        $py_ok     = (Test-Path -Path $thonny_exe) -and ($py_ver.ExitCode -eq 0)
        $py_detail = $py_ver.Output
    }

    $failures += Write-CheckResult -Passed $py_ok -Name "Thonny Portable" -Detail $py_detail

    $tpl_check = Test-WorkspaceTemplatesReady -DevRoot $dev_root -IdeToolsRoot $IdeToolsRoot
    $failures += Write-CheckResult -Passed $tpl_check.Passed -Name "Workspace Templates" -Detail $tpl_check.Detail

    $putty_dir = Join-Path $IdeToolsRoot "PuTTY"
    $putty_ok  = (Test-Path -Path (Join-Path $putty_dir "putty.exe")) -and (Test-Path -Path (Join-Path $putty_dir "plink.exe"))
    $failures += Write-CheckResult -Passed $putty_ok -Name "Portable PuTTY & Plink" -Detail $(if ($putty_ok) { "$putty_dir (putty.exe & plink.exe verified)" } else { "Missing putty.exe or plink.exe in $putty_dir" })

    if ($failures -gt 0) {
        throw "Shared Core Portable IDE Suite finished with $failures failed verification check(s)."
    }

    Write-Host "`n  [OK] Shared Core Portable IDE Suite verified." -ForegroundColor Green
}

# ==============================================================================
# DEPLOYMENT 1: WORDPRESS & WEBSITES
# ==============================================================================

function Install-XamppWpCli {
    param(
        [string]$XamppPath
    )

    $php_path    = Join-Path $XamppPath "php"
    $mysql_bin   = Join-Path $XamppPath "mysql\bin"
    $wp_cli_path = Join-Path $XamppPath "wp-cli"
    $wp_cli_phar = Join-Path $wp_cli_path "wp-cli.phar"
    $wp_cli_bat  = Join-Path $wp_cli_path "wp.bat"

    if (-not (Test-Path -Path $wp_cli_path)) {
        New-Item -ItemType Directory -Path $wp_cli_path -Force | Out-Null
    }

    if (-not (Test-Path -Path $wp_cli_phar)) {
        Write-Host "  Downloading wp-cli.phar..." -ForegroundColor Cyan
        Invoke-WebRequest -Uri "https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar" -OutFile $wp_cli_phar
        Write-Host "  Downloaded wp-cli.phar." -ForegroundColor Green
    } else {
        Write-Host "  [OK] wp-cli.phar already present." -ForegroundColor DarkGray
    }

    $desired_bat = "@ECHO OFF`r`nphp `"%~dp0wp-cli.phar`" %*"

    if (-not (Test-Path -Path $wp_cli_bat) -or ((Get-Content -Path $wp_cli_bat -Raw).Trim() -ne $desired_bat.Trim())) {
        Set-Content -Path $wp_cli_bat -Value $desired_bat -Encoding ASCII
        Write-Host "  Created/updated wp.bat wrapper." -ForegroundColor Green
    } else {
        Write-Host "  [OK] wp.bat wrapper already up to date." -ForegroundColor DarkGray
    }

    $current_path = [Environment]::GetEnvironmentVariable("Path", [EnvironmentVariableTarget]::Machine)
    $path_items   = $current_path -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    $new_segments = @()

    if (-not ($path_items | Where-Object { $_ -ieq $php_path })) {
        $new_segments += $php_path
    }

    if (-not ($path_items | Where-Object { $_ -ieq $wp_cli_path })) {
        $new_segments += $wp_cli_path
    }

    if ((Test-Path -Path $mysql_bin) -and (-not ($path_items | Where-Object { $_ -ieq $mysql_bin }))) {
        $new_segments += $mysql_bin
    }

    if ($new_segments.Count -gt 0) {
        if (-not (Test-IsAdministrator)) {
            Write-Host "  [WARN] Run PowerShell as Administrator to add XAMPP tools to System PATH." -ForegroundColor Yellow
        } else {
            $updated_path = $current_path.TrimEnd(";") + ";" + ($new_segments -join ";")

            [Environment]::SetEnvironmentVariable("Path", $updated_path, [EnvironmentVariableTarget]::Machine)
            Refresh-SessionPath
            Write-Host "  Added XAMPP tools to System PATH ($($new_segments -join ', '))." -ForegroundColor Green
        }
    } else {
        Write-Host "  [OK] XAMPP PHP, WP-CLI & MySQL tools are already in System PATH." -ForegroundColor DarkGray
    }

    return $wp_cli_bat
}

function Update-PhpIniFile {
    param(
        [string]$IniPath
    )

    if (-not (Test-Path -Path $IniPath)) {
        Write-Host "  [WARN] PHP config not found at $IniPath. Skipping PHP tuning." -ForegroundColor Yellow
        return
    }

    $orig_content    = Get-Content -Path $IniPath -Raw
    $updated_content = $orig_content

    $settings_map = [ordered]@{
        "max_execution_time"  = "300"
        "max_input_vars"      = "5000"
        "memory_limit"        = "512M"
        "post_max_size"       = "50M"
        "upload_max_filesize" = "50M"
    }

    foreach ($key in $settings_map.Keys) {
        $val     = $settings_map[$key]
        $pattern = "(?m)^\s*;?\s*$([regex]::Escape($key))\s*=.*$"

        if ($updated_content -match $pattern) {
            $updated_content = [regex]::Replace($updated_content, $pattern, "$key = $val")
        } else {
            $updated_content += "`r`n$key = $val"
        }
    }

    foreach ($ext in @("gd", "mbstring", "curl", "zip")) {
        $ext_pattern = "(?m)^\s*;\s*extension\s*=\s*(?:php_)?$([regex]::Escape($ext))(?:\.dll)?"

        if ($updated_content -match $ext_pattern) {
            $updated_content = [regex]::Replace($updated_content, $ext_pattern, "extension=$ext")
        }
    }

    if ($updated_content -eq $orig_content) {
        Write-Host "  [OK] PHP config already tuned ($IniPath)." -ForegroundColor DarkGray
        return
    }

    $backup_path = "$IniPath.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"

    Copy-Item -Path $IniPath -Destination $backup_path -Force
    Write-Utf8NoBom -FilePath $IniPath -Content $updated_content
    Write-Host "  Updated tagDiv PHP limits & extensions in: $IniPath (backup: $backup_path)" -ForegroundColor Green
}

function Get-WpLoginSlug {
    param(
        [string]$WpCmd,
        [string]$WpRootPath
    )

    $detected_slug = "wp-admin"

    if ($WpCmd -and (Test-Path -Path $WpRootPath)) {
        $php_code = '$p = (array)get_option(''active_plugins'', array()); $s = ''''; if (in_array(''all-in-one-wp-security-and-firewall/wp-security.php'', $p, true)) { $a = get_option(''aio_wp_security_configs''); if (is_array($a) && !empty($a[''aiowps_enable_rename_login_page'']) && !empty($a[''aiowps_login_page_slug''])) { $s = $a[''aiowps_login_page_slug'']; } } if ($s === '''' && in_array(''wps-hide-login/wps-hide-login.php'', $p, true)) { $s = (string)get_option(''whl_page'', ''''); } echo ($s !== '''') ? ltrim($s, ''/'') : ''wp-admin'';'
        $slug_res = Invoke-NativeClean -FilePath $WpCmd -Arguments @("eval", $php_code, "--path=$WpRootPath")

        if (($slug_res.ExitCode -eq 0) -and (-not [string]::IsNullOrWhiteSpace($slug_res.Output))) {
            $detected_slug = $slug_res.Output.Trim().Trim("/")
        }
    }

    return $detected_slug
}

function Test-WpLoginUrl {
    param(
        [string]$LoginUrl,
        [string]$EnvName
    )

    Write-Host "`n  Verifying WordPress admin login page at $LoginUrl ..." -ForegroundColor Cyan

    try {
        $resp = Invoke-WebRequest -Uri $LoginUrl -UseBasicParsing -MaximumRedirection 5 -TimeoutSec 15
    } catch {
        $web_resp = $_.Exception.Response

        if ($web_resp) {
            $status_code = [int]$web_resp.StatusCode

            throw "WordPress admin login page was not detected at '$LoginUrl' (HTTP $status_code). Check the login slug (e.g. 'artmgr' or 'wp-admin') and re-run."
        }

        $srv_hint = if ($EnvName -eq "XAMPP") { "Ensure Apache is running in XAMPP" } else { "Ensure your site is started in Local" }

        throw "Could not reach '$LoginUrl'. $srv_hint, verify the Site URL/port, and re-run. Details: $($_.Exception.Message)"
    }

    $html_body   = [string]$resp.Content
    $is_wp_login = ($html_body -match 'id=["'']loginform["'']') -or ($html_body -match 'name=["'']log["'']') -or ($html_body -match 'id=["'']user_login["'']') -or ($html_body -match 'id=["'']wp-submit["'']')

    if (-not $is_wp_login) {
        throw "The URL '$LoginUrl' responded (HTTP $($resp.StatusCode)), but a WordPress login form was not detected. Verify the exact admin login slug and re-run."
    }

    Write-Host "  [OK] Verified WordPress admin login page at $LoginUrl." -ForegroundColor Green
}

function Invoke-Deployment1WordPress {
    param(
        [string]$IdeToolsRoot,
        [PSCustomObject]$AiConfig
    )

    Write-Host "`n=== Deployment 1: WordPress & Websites ===" -ForegroundColor Cyan

    $ai_provider = $AiConfig.Provider
    $ai_base_url = $AiConfig.BaseUrl
    $ai_model    = $AiConfig.Model
    $ai_api_key  = $AiConfig.ApiKey
    $ai_ctx      = $AiConfig.ContextWindow
    $ai_max_out  = $AiConfig.MaxTokens

    Write-Host "`nSelect your local WordPress environment:" -ForegroundColor Cyan
    Write-Host "  1) Local (by WP Engine)"
    Write-Host "  2) XAMPP [Default]"

    $env_choice = Read-ConfirmedValue -PromptLabel "Select your local WordPress environment (1 or 2)" -DefaultValue "2"

    $wp_root_path  = ""
    $wp_cli_bat    = ""
    $xampp_path    = ""
    $php_ini_path  = ""
    $detected_url  = "http://localhost"
    $detected_port = "80"

    if ($env_choice -eq "1") {
        $env_name          = "Local"
        $default_sites_dir = Join-Path $env:USERPROFILE "Local Sites"
        $site_folder       = Read-ConfirmedValue -PromptLabel "Enter full path to your Local site folder" -DefaultValue "$default_sites_dir\your-site-name"

        $wp_root_path = Join-Path $site_folder "app\public"
        $php_ini_path = Join-Path $site_folder "conf\php\php.ini.hbs"

        $local_sites_json = Join-Path $env:APPDATA "Local\sites.json"

        if (Test-Path -Path $local_sites_json) {
            $sites_data = Get-Content -Path $local_sites_json -Raw | ConvertFrom-Json

            foreach ($prop in $sites_data.PSObject.Properties) {
                $site_obj = $prop.Value

                if ($site_obj.path -and ($site_obj.path -ieq $site_folder -or $site_folder -like "*$($site_obj.name)*")) {
                    if ($site_obj.domain) {
                        $detected_url = "http://$($site_obj.domain)"
                    }

                    break
                }
            }
        }
    } elseif ($env_choice -eq "2") {
        $env_name     = "XAMPP"
        $xampp_path   = Read-ConfirmedValue -PromptLabel "Confirm XAMPP installation directory" -DefaultValue "C:\Development\WordPress\xampp"
        $wp_root_path = Read-ConfirmedValue -PromptLabel "Confirm WordPress site folder" -DefaultValue "$xampp_path\htdocs\wordpress"
        $php_ini_path = Join-Path $xampp_path "php\php.ini"
        $httpd_conf   = Join-Path $xampp_path "apache\conf\httpd.conf"

        if (Test-Path -Path $httpd_conf) {
            $httpd_text = Get-Content -Path $httpd_conf -Raw

            if ($httpd_text -match "(?m)^\s*Listen\s+(?:[\d\.:]+:)?(\d+)") {
                $detected_port = $Matches[1]
            }

            $site_subfolder = Split-Path -Path $wp_root_path -Leaf
            $detected_url   = if ($detected_port -eq "80") { "http://localhost/$site_subfolder" } else { "http://localhost:$detected_port/$site_subfolder" }
        }
    } else {
        throw "Invalid selection '$env_choice'. Enter 1 or 2."
    }

    $confirmed_url = Read-ConfirmedValue -PromptLabel "Confirm Local Dev WordPress Site URL" -DefaultValue $detected_url
    $live_ref_url  = Read-ConfirmedValue -PromptLabel "Optional Live Reference URL for read-only regression checks (enter 'none' to skip)" -DefaultValue "none"

    if ($live_ref_url -ieq "none") {
        $live_ref_url = ""
    } else {
        $live_ref_url = $live_ref_url.TrimEnd("/")
    }

    $probe_wp_cmd = if (($env_name -eq "XAMPP") -and (Test-Path -Path (Join-Path $xampp_path "wp-cli\wp.bat"))) {
        Join-Path $xampp_path "wp-cli\wp.bat"
    } elseif (Get-Command "wp" -ErrorAction SilentlyContinue) {
        "wp"
    } else {
        $null
    }

    $detected_slug       = Get-WpLoginSlug -WpCmd $probe_wp_cmd -WpRootPath $wp_root_path
    $confirmed_slug      = (Read-ConfirmedValue -PromptLabel "Confirm WordPress Admin/Login slug (e.g. wp-admin or artmgr)" -DefaultValue $detected_slug).Trim("/")
    $confirmed_login_url = "$($confirmed_url.TrimEnd('/'))/$confirmed_slug"

    Test-WpLoginUrl -LoginUrl $confirmed_login_url -EnvName $env_name

    Write-Host "`n[D1 1/7] Checking WP-CLI & System PATH..." -ForegroundColor Cyan

    if ($env_name -eq "XAMPP") {
        $wp_cli_bat = Install-XamppWpCli -XamppPath $xampp_path
    } else {
        Write-Host "  [OK] Local detected (WP-CLI bundled via Local's Site Shell)." -ForegroundColor DarkGray
    }

    Write-Host "`n[D1 2/7] Checking PHP configuration for tagDiv Newspaper..." -ForegroundColor Cyan
    Update-PhpIniFile -IniPath $php_ini_path

    Write-Host "`n[D1 3/7] Checking WP_ENVIRONMENT_TYPE, AIOS Bypass, OpenSSL & Novamira Plugin..." -ForegroundColor Cyan

    if ($env_name -eq "XAMPP") {
        if ([string]::IsNullOrWhiteSpace($env:OPENSSL_CONF) -or (-not (Test-Path -Path $env:OPENSSL_CONF))) {
            $openssl_cnf = Get-ChildItem -Path $xampp_path -Filter "openssl.cnf" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName

            if ($openssl_cnf) {
                $env:OPENSSL_CONF = $openssl_cnf
                [Environment]::SetEnvironmentVariable("OPENSSL_CONF", $openssl_cnf, [EnvironmentVariableTarget]::User)
                Write-Host "  Set OPENSSL_CONF to: $openssl_cnf" -ForegroundColor Green
            }
        } else {
            Write-Host "  [OK] OPENSSL_CONF already set ($env:OPENSSL_CONF)." -ForegroundColor DarkGray
        }
    }

    $wp_cmd = if ((-not [string]::IsNullOrWhiteSpace($wp_cli_bat)) -and (Test-Path -Path $wp_cli_bat)) {
        $wp_cli_bat
    } elseif (Get-Command "wp" -ErrorAction SilentlyContinue) {
        "wp"
    } else {
        $null
    }

    $plugins_dir = Join-Path $wp_root_path "wp-content\plugins"

    if (-not (Test-Path -Path $plugins_dir)) {
        throw "WordPress plugins folder not found at '$plugins_dir'."
    }

    $env_type_changed = $false

    if ($wp_cmd) {
        $db_check = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("option", "get", "siteurl", "--path=$wp_root_path")

        if ($db_check.ExitCode -ne 0) {
            throw "Cannot connect to WordPress database. Ensure MySQL is running and re-run. Details: $($db_check.Output)"
        }

        $env_check = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("config", "get", "WP_ENVIRONMENT_TYPE", "--path=$wp_root_path")

        if (($env_check.ExitCode -ne 0) -or ($env_check.Output -ine "local")) {
            $set_env = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("config", "set", "WP_ENVIRONMENT_TYPE", "local", "--path=$wp_root_path")

            if ($set_env.ExitCode -ne 0) {
                throw "Failed to set WP_ENVIRONMENT_TYPE: $($set_env.Output)"
            }

            $env_type_changed = $true
            Write-Host "  WP_ENVIRONMENT_TYPE set to 'local'." -ForegroundColor Green
        } else {
            Write-Host "  [OK] WP_ENVIRONMENT_TYPE is already 'local'." -ForegroundColor DarkGray
        }

        $aios_active = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "is-active", "all-in-one-wp-security-and-firewall", "--path=$wp_root_path")

        if ($aios_active.ExitCode -eq 0) {
            $fw_check = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("config", "get", "AIOS_NO_FIREWALL", "--path=$wp_root_path")

            if (($fw_check.ExitCode -ne 0) -or ($fw_check.Output -notmatch "^(1|true)$")) {
                $set_fw = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("config", "set", "AIOS_NO_FIREWALL", "true", "--raw", "--path=$wp_root_path")

                if ($set_fw.ExitCode -ne 0) {
                    throw "Failed to set AIOS_NO_FIREWALL: $($set_fw.Output)"
                }

                Write-Host "  Set AIOS_NO_FIREWALL = true in wp-config.php (local dev only)." -ForegroundColor Green
            } else {
                Write-Host "  [OK] AIOS_NO_FIREWALL is already enabled." -ForegroundColor DarkGray
            }

            if (Test-Path -Path (Join-Path $wp_root_path "aios-bootstrap.php")) {
                Write-Host "  [WARN] Found aios-bootstrap.php. If OAuth returns HTTP 403, allowlist 127.0.0.1 and ::1 in AIOS." -ForegroundColor Yellow
            }
        }
    }

    $plugin_dir = Join-Path $plugins_dir "novamira"

    if (-not (Test-Path -Path $plugin_dir)) {
        $rel_info  = Invoke-RestMethod -Uri "https://api.github.com/repos/use-novamira/novamira/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
        $zip_asset = $rel_info.assets | Where-Object { $_.name -match "^novamira-.*\.zip$" } | Select-Object -First 1

        if (-not $zip_asset) {
            throw "Could not locate Novamira release ZIP on GitHub."
        }

        $temp_zip = Join-Path $env:TEMP $zip_asset.name

        try {
            Invoke-FastDownload -Uri $zip_asset.browser_download_url -OutFile $temp_zip

            if ($wp_cmd) {
                $inst_res = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "install", $temp_zip, "--force", "--activate", "--path=$wp_root_path")

                if ($inst_res.ExitCode -ne 0) {
                    throw "WP-CLI failed to install Novamira: $($inst_res.Output)"
                }

                Write-Host "  Novamira plugin installed and activated." -ForegroundColor Green
            } else {
                Expand-ZipSafe -ZipPath $temp_zip -DestinationPath $plugins_dir
            }
        } finally {
            Remove-Item -Path $temp_zip -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "  [OK] Novamira plugin already installed." -ForegroundColor DarkGray

        if ($wp_cmd) {
            $active_check = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "is-active", "novamira", "--path=$wp_root_path")

            if ($active_check.ExitCode -ne 0) {
                Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "activate", "novamira", "--path=$wp_root_path") | Out-Null
            } elseif ($env_type_changed) {
                Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "deactivate", "novamira", "--path=$wp_root_path") | Out-Null
                Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "activate", "novamira", "--path=$wp_root_path") | Out-Null
            }
        }
    }

    if ($wp_cmd) {
        $key_res = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("novamira", "oauth-keys", "generate", "--path=$wp_root_path")

        if (($key_res.ExitCode -eq 0) -or ($key_res.Output -match "already exist")) {
            Write-Host "  [OK] Novamira OAuth signing keys ready." -ForegroundColor DarkGray
        }
    }

    Write-Host "`n[D1 4/7] Checking Node.js LTS, Integrated Browser MCP & Novamira CLI..." -ForegroundColor Cyan
    Ensure-NodeJsInstalled
    Install-IntegratedBrowserMcp -IdeToolsRoot $IdeToolsRoot

    if (Get-Command "novamira" -ErrorAction SilentlyContinue) {
        Write-Host "  [OK] Novamira CLI already installed." -ForegroundColor DarkGray
    } else {
        $env:NOVAMIRA_AGENT = "cline"
        $installer_script   = Invoke-RestMethod -Uri "https://raw.githubusercontent.com/use-novamira/novamira-cli/main/install.ps1"

        Invoke-Expression $installer_script
        Refresh-SessionPath
        Write-Host "  Novamira CLI installed." -ForegroundColor Green
    }

    Write-Host "`n[D1 5/7] Syncing Browser MCP Profile, Tasks/, .clineignore, .clinerules & Preview..." -ForegroundColor Cyan
    Update-ClineMcpConfig -AiProvider $ai_provider -McpProfile "WebBrowser"

    $tasks_dir      = Join-Path $wp_root_path "Tasks"
    $tasks_htaccess = Join-Path $tasks_dir ".htaccess"

    if (-not (Test-Path -Path $tasks_dir)) {
        New-Item -ItemType Directory -Path $tasks_dir -Force | Out-Null
    }

    Write-Utf8NoBom -FilePath $tasks_htaccess -Content "Require all denied`r`n"
    Write-Host "  Secured Tasks directory: $tasks_dir (.htaccess: Require all denied)" -ForegroundColor Green

    $ignore_path = Join-Path $wp_root_path ".clineignore"
    $ignore_text = @"
# Managed by AI_Dev_Setup.ps1 (Deployment 1) - keeps core, uploads, caches & minified assets out of context
wp-admin/
wp-includes/
wp-content/uploads/
wp-content/cache/
wp-content/backups*/
wp-content/upgrade/
wp-content/ai1wm-backups/
**/*.min.js
**/*.min.css
**/*.map
**/*.sql
**/*.zip
**/*.log
"@

    Write-Utf8NoBom -FilePath $ignore_path -Content $ignore_text
    Write-Host "  Updated WordPress .clineignore: $ignore_path" -ForegroundColor Green

    $live_section = ""

    if (-not [string]::IsNullOrWhiteSpace($live_ref_url)) {
        $live_section = @"

## Live vs. Dev Regression Testing (Read-Only Live Baseline)
- **Live Reference Site (READ-ONLY):** $live_ref_url
- **Local Dev Site (EDITABLE):** $confirmed_url
- When designing, implementing, or testing enhancements, you may inspect the Live Reference Site via ``integrated-browser`` (``browser_navigate``, ``browser_eval``, ``browser_screenshot``) or ``fetch_web_content`` to verify baseline layout, classes, and computed CSS.
- **STRICT SAFETY:** NEVER log into the Live site, submit forms on Live, or run ``novamira`` / ``wp`` CLI commands against Live. All mutations happen strictly in Local Dev.
- When checking for regressions, compare targeted DOM selectors and computed styles between Live and Dev - never dump full-page HTML from both sites.
"@
    }

    $rules_path = Join-Path $wp_root_path ".clinerules"
    $rules_text = @"
# Deployment 1: Local WordPress & Website Rules (Managed by AI_Dev_Setup.ps1)
- This workspace is a local WordPress Dev site running at $confirmed_url ($env_name).
- Use the ``novamira`` CLI (``--json``) for WordPress database, post, plugin, and theme inspection and management.
- Use the ``integrated-browser`` MCP server (``browser_navigate``, ``browser_eval``) to inspect live rendered pages, DOM structure, and CSS directly inside VSCodium's browser tab.
- Make all theme customizations in the active child theme only; never edit WordPress core or parent theme files directly.
- Never push the ``novamira`` plugin, ``Tasks/``, ``WP_ENVIRONMENT_TYPE='local'``, or ``AIOS_NO_FIREWALL`` in ``wp-config.php`` to live production hosting.

## Token & Context Discipline
- **Targeted DOM queries:** Never dump ``document.documentElement.outerHTML`` or ``document.body.innerHTML``; query only the specific selector needed (e.g., ``document.querySelector('header').outerHTML``).
- **Filtered CLI output:** Always constrain ``wp`` and ``novamira`` output with ``--fields=...``, ``--limit=20``, or ``head -n 50``.
- **Minimal edits:** Prefer targeted diffs (``replace_in_file``) over rewriting entire PHP or CSS files.

## Task Documentation & Logging (Mandatory)
- Every enhancement, bug fix, or investigation MUST be logged under ``Tasks/<Meaningful Task Name>/``.
- Inside that folder, create or append to ``YYYY-MM-DD - <Meaningful Task Name>.md`` using today's date.
- Log structure: 1) Goal / Symptom, 2) Root Cause / Findings, 3) Changes Made (exact paths), 4) Verification (Dev + Live regression check if applicable).
- **Token Discipline:** Only read or write files inside the *current* task's subfolder. Do not scan unrelated historical folders under ``Tasks/``.
$live_section
"@

    Write-Utf8NoBom -FilePath $rules_path -Content $rules_text
    Write-Host "  Updated WordPress .clinerules: $rules_path" -ForegroundColor Green

    $vscode_dir = Join-Path $wp_root_path ".vscode"

    if (-not (Test-Path -Path $vscode_dir)) {
        New-Item -ItemType Directory -Path $vscode_dir -Force | Out-Null
    }

    $tasks_obj = [PSCustomObject]@{
        version = "2.0.0"
        tasks   = @(
            [PSCustomObject]@{
                label        = "Open WordPress Preview"
                type         = "shell"
                command      = "echo `${input:openWpPreview}"
                presentation = [PSCustomObject]@{ reveal = "never"; panel = "dedicated"; close = $true }
                runOptions   = [PSCustomObject]@{ runOn = "folderOpen" }
            }
        )
        inputs  = @(
            [PSCustomObject]@{ id = "openWpPreview"; type = "command"; command = "simpleBrowser.show"; args = $confirmed_url }
        )
    }

    Write-Utf8NoBom -FilePath (Join-Path $vscode_dir "tasks.json") -Content ($tasks_obj | ConvertTo-Json -Depth 10)

    $ws_settings_path = Join-Path $vscode_dir "settings.json"
    $ws_settings      = if (Test-Path -Path $ws_settings_path) { Get-Content -Path $ws_settings_path -Raw | ConvertFrom-Json } else { [PSCustomObject]@{} }

    $ws_settings | Add-Member -NotePropertyName "task.allowAutomaticTasks" -NotePropertyValue "on" -Force
    $ws_settings | Add-Member -NotePropertyName "workbench.editor.limit.enabled" -NotePropertyValue $true -Force
    $ws_settings | Add-Member -NotePropertyName "workbench.editor.limit.value" -NotePropertyValue 5 -Force
    $ws_settings | Add-Member -NotePropertyName "workbench.editor.limit.perEditorGroup" -NotePropertyValue $true -Force

    if (-not $ws_settings.'workbench.editor.autoLockGroups') {
        $ws_settings | Add-Member -NotePropertyName "workbench.editor.autoLockGroups" -NotePropertyValue ([PSCustomObject]@{}) -Force
    }

    $ws_settings.'workbench.editor.autoLockGroups' | Add-Member -NotePropertyName "mainThreadWebview-simpleBrowser.view" -NotePropertyValue $true -Force
    $ws_settings.'workbench.editor.autoLockGroups' | Add-Member -NotePropertyName "workbench.editor.browser" -NotePropertyValue $true -Force
    Write-Utf8NoBom -FilePath $ws_settings_path -Content ($ws_settings | ConvertTo-Json -Depth 10)

    Write-Host "`n[D1 6/7] Checking Novamira OAuth Authorization..." -ForegroundColor Cyan

    if (Get-Command "novamira" -ErrorAction SilentlyContinue) {
        $auth_check     = Invoke-NativeClean -FilePath "cmd.exe" -Arguments @("/c", "novamira doctor --json 2>&1")
        $already_authed = $false

        try {
            $auth_json = $auth_check.Output | ConvertFrom-Json

            if ($auth_json.ok -eq $true -and $auth_json.data.status -eq "pass") {
                $already_authed = $true
            }
        } catch {
            $already_authed = $false
        }

        if ($already_authed) {
            Write-Host "  [OK] Novamira is already authorised." -ForegroundColor DarkGray
        } else {
            Write-Host "  Opening WordPress Admin login page: $confirmed_login_url" -ForegroundColor Cyan
            Start-Process -FilePath $confirmed_login_url | Out-Null
            Read-Host "  Sign into WordPress Admin in your browser, then press Enter to launch Novamira OAuth" | Out-Null

            & cmd.exe /c "novamira auth login `"$confirmed_url`" 2>&1"
        }
    }

    Write-Host "`n[D1 7/7] Verifying Deployment 1 (WordPress & Websites)..." -ForegroundColor Cyan

    $failures = 0

    if ($wp_cmd) {
        $db_res = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("option", "get", "siteurl", "--path=$wp_root_path")
        $failures += Write-CheckResult -Passed ($db_res.ExitCode -eq 0) -Name "WP-CLI & Database" -Detail $db_res.Output

        $plug_res = Invoke-NativeClean -FilePath $wp_cmd -Arguments @("plugin", "is-active", "novamira", "--path=$wp_root_path")
        $failures += Write-CheckResult -Passed ($plug_res.ExitCode -eq 0) -Name "Novamira WP Plugin" -Detail $(if ($plug_res.ExitCode -eq 0) { "Active" } else { "Inactive" })
    }

    $ign_ok = (Test-Path -Path $ignore_path) -and (Test-Path -Path $rules_path)
    $failures += Write-CheckResult -Passed $ign_ok -Name "Workspace Rules" -Detail $(if ($ign_ok) { ".clineignore & .clinerules ready$(if ($live_ref_url) { " (Live baseline: $live_ref_url)" })" } else { "Missing .clineignore or .clinerules" })

    $tasks_ok = (Test-Path -Path $tasks_dir) -and (Test-Path -Path $tasks_htaccess)
    $failures += Write-CheckResult -Passed $tasks_ok -Name "Task Logging Folder" -Detail $(if ($tasks_ok) { "$tasks_dir (HTTP blocked via .htaccess)" } else { "Missing Tasks folder or .htaccess" })

    if ($ai_provider -eq "dell-xeon-ollama") {
        $sx_ok = $false

        try {
            $sx_resp = Invoke-RestMethod -Uri "http://192.168.0.16:8081/search?q=test&format=json" -Method Get -TimeoutSec 10
            $sx_ok   = $sx_resp -and ($sx_resp.PSObject.Properties.Name -contains "results")
        } catch {
            $sx_ok = $false
        }

        $failures += Write-CheckResult -Passed $sx_ok -Name "DELL-Xeon SearXNG API" -Detail $(if ($sx_ok) { "Responding at http://192.168.0.16:8081" } else { "Unreachable or JSON disabled" })
    }

    $doc_ok     = $false
    $doc_detail = "novamira CLI not found"

    if (Get-Command "novamira" -ErrorAction SilentlyContinue) {
        $doc_res = Invoke-NativeClean -FilePath "cmd.exe" -Arguments @("/c", "novamira doctor --json 2>&1")

        try {
            $doc_json = $doc_res.Output | ConvertFrom-Json

            if ($doc_json.ok -eq $true -and $doc_json.data.status -eq "pass") {
                $doc_ok     = $true
                $doc_detail = "All $($doc_json.data.checks.Count) checks passed"
            } else {
                $failed_ids = @($doc_json.data.checks | Where-Object { $_.status -ne "pass" } | ForEach-Object { $_.id })

                if (($failed_ids.Count -eq 1) -and ($failed_ids[0] -eq "storage.permissions")) {
                    $fix_res    = Invoke-NativeClean -FilePath "cmd.exe" -Arguments @("/c", "novamira doctor --fix --json 2>&1")
                    $fix_json   = $fix_res.Output | ConvertFrom-Json
                    $doc_ok     = ($fix_json.ok -eq $true -and $fix_json.data.status -eq "pass")
                    $doc_detail = if ($doc_ok) { "Repaired storage.permissions; all checks passed" } else { "storage.permissions repair failed" }
                } else {
                    $doc_detail = "Failed check(s): $($failed_ids -join ', ')"
                }
            }
        } catch {
            $doc_detail = "Doctor output invalid; run 'novamira auth login $confirmed_url'"
        }
    }

    $failures += Write-CheckResult -Passed $doc_ok -Name "Novamira Doctor" -Detail $doc_detail

    if ($failures -gt 0) {
        throw "Deployment 1 finished with $failures failed verification check(s)."
    }

    Write-Host "`n  [OK] Deployment 1 verified ($confirmed_url | Login: $confirmed_login_url)." -ForegroundColor Green
}

# ==============================================================================
# DEPLOYMENT 2: REMOTE DIAGNOSTICS & REPAIR (SSH + POWERSHELL / BASH)
# ==============================================================================

function Invoke-Deployment2SysAdmin {
    param(
        [string]$IdeToolsRoot,
        [PSCustomObject]$AiConfig
    )

    Write-Host "`n=== Deployment 2: Remote Diagnostics & Repair (SSH + PowerShell/Bash) ===" -ForegroundColor Cyan

    $default_ops_root = Join-Path $IdeToolsRoot "SysAdmin"

    $ops_root = Read-ConfirmedValue -PromptLabel "SysAdmin workspace folder" -DefaultValue $default_ops_root

    $tasks_dir   = Join-Path $ops_root "Tasks"
    $bin_dir     = Join-Path $ops_root "bin"
    $ssh_dir     = Join-Path $env:USERPROFILE ".ssh"
    $ops_key     = Join-Path $ssh_dir "id_ed25519_ops"
    $ops_pub_key = "$ops_key.pub"
    $ssh_config  = Join-Path $ssh_dir "config"

    Write-Host "`n[D2 1/5] Preparing SysAdmin workspace & OpenSSH ed25519 key..." -ForegroundColor Cyan

    foreach ($dir in @($ops_root, $tasks_dir, $bin_dir, $ssh_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
    }

    Ensure-SysAdminSubfolderTemplates -SysAdminRoot $ops_root

    $ssh_exe    = Get-Command "ssh.exe" -ErrorAction SilentlyContinue
    $keygen_exe = Get-Command "ssh-keygen.exe" -ErrorAction SilentlyContinue

    if (-not $ssh_exe) {
        throw "Windows OpenSSH Client (ssh.exe) was not found. Enable OpenSSH Client in Windows Optional Features and re-run."
    }

    if (-not (Test-Path -Path $ops_key)) {
        if (-not $keygen_exe) {
            throw "ssh-keygen.exe not found; cannot generate $ops_key."
        }

        Write-Host "  Generating passwordless ed25519 ops key: $ops_key" -ForegroundColor Cyan

        $kg_args = "-t ed25519 -f `"$ops_key`" -N `"`" -C `"cline-sysadmin-$env:COMPUTERNAME`" -q"
        $kg_proc = Start-Process -FilePath $keygen_exe.Source -ArgumentList $kg_args -NoNewWindow -Wait -PassThru

        if (($kg_proc.ExitCode -ne 0) -or (-not (Test-Path -Path $ops_key))) {
            throw "ssh-keygen failed with exit code $($kg_proc.ExitCode)."
        }
    } else {
        Write-Host "  [OK] Ops SSH key already exists ($ops_key)." -ForegroundColor DarkGray
    }

    Write-Host "`n[D2 2/5] Ensuring fail-fast defaults in $ssh_config..." -ForegroundColor Cyan

    $ssh_marker = "# --- BEGIN CLINE SYSADMIN DEFAULTS ---"
    $ssh_block  = @"
$ssh_marker
Host *
  BatchMode yes
  ConnectTimeout 10
  ServerAliveInterval 15
  IdentityFile ~/.ssh/id_ed25519_ops

# Example LAN & USB targets (uncomment and customize):
# Host dell-xeon
#   HostName 192.168.0.16
#   User chris
#
# Host mac-mini
#   HostName 192.168.0.XX
#   User chris
#
# Host win-target-usb
#   HostName TARGET-HOSTNAME.local
#   User chris
# --- END CLINE SYSADMIN DEFAULTS ---
"@

    if (-not (Test-Path -Path $ssh_config)) {
        Write-Utf8NoBom -FilePath $ssh_config -Content ($ssh_block + "`r`n")
        Write-Host "  Created fail-fast SSH config: $ssh_config" -ForegroundColor Green
    } else {
        $existing_cfg = Get-Content -Path $ssh_config -Raw

        if ($existing_cfg -notmatch [regex]::Escape($ssh_marker)) {
            $appended_cfg = $existing_cfg.TrimEnd() + "`r`n`r`n" + $ssh_block + "`r`n"

            Write-Utf8NoBom -FilePath $ssh_config -Content $appended_cfg
            Write-Host "  Appended Cline SysAdmin fail-fast defaults to: $ssh_config" -ForegroundColor Green
        } else {
            Write-Host "  [OK] Cline SysAdmin block already present in $ssh_config." -ForegroundColor DarkGray
        }
    }

    Write-Host "`n[D2 3/5] Deploying inventory.md & Base64 PowerShell SSH helper (bin/win-ssh.sh)..." -ForegroundColor Cyan

    $inventory_path = Join-Path $ops_root "inventory.md"

    if (-not (Test-Path -Path $inventory_path)) {
        $inventory_text = @'
# Target Host Inventory (Cline SysAdmin)

Update this table with your SSH aliases from `%USERPROFILE%\.ssh\config`. Cline reads this file first so it never guesses OS syntax or shell paths.

| SSH Alias | OS | Shell | Connection (LAN / USB) | Risk Tier | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `dell-xeon` | Manjaro Linux | `bash` | LAN (`192.168.0.16`) | Lab | Docker `ai-stack` (Ollama, SearXNG), BTRFS RAID1 |
| `mac-mini` | macOS | `zsh` | LAN / USB4 (`.local`) | Workstation | Toggle Remote Login On/Off in System Settings |
| `win-laptop` | Windows 11 | `pwsh` | LAN / USB (`.local`) | Workstation | Toggle `Start-Service sshd` / `Stop-Service sshd` |
'@

        Write-Utf8NoBom -FilePath $inventory_path -Content $inventory_text
        Write-Host "  Created starter inventory: $inventory_path" -ForegroundColor Green
    } else {
        Write-Host "  [OK] Existing inventory.md preserved ($inventory_path)." -ForegroundColor DarkGray
    }

    $win_ssh_path  = Join-Path $bin_dir "win-ssh.sh"
    $win_ssh_lines = @(
        "#!/usr/bin/env bash",
        "# Safely execute multi-line PowerShell on Windows targets over SSH via UTF-16LE Base64.",
        "# Usage: ./bin/win-ssh.sh <ssh_alias> '<powershell_commands>'",
        "set -euo pipefail",
        "if [ `$# -lt 2 ]; then",
        "    echo 'Usage: ./bin/win-ssh.sh <ssh_alias> <powershell_script>' >&2",
        "    exit 1",
        "fi",
        "HOST_ALIAS=`"`$1`"",
        "PS_BODY=`"`$2`"",
        "ENCODED=`$(printf '%s' `"`$PS_BODY`" | iconv -t UTF-16LE | base64 -w 0)",
        "ssh `"`$HOST_ALIAS`" `"powershell -NoProfile -NonInteractive -EncodedCommand `$ENCODED`""
    )

    Write-Utf8NoBom -FilePath $win_ssh_path -Content (($win_ssh_lines -join "`n") + "`n")
    Write-Host "  Deployed UTF-16LE Base64 PowerShell wrapper: $win_ssh_path" -ForegroundColor Green

    Write-Host "`n[D2 4/5] Deploying Search-Only MCP Profile, .clineignore & SysAdmin .clinerules..." -ForegroundColor Cyan
    Update-ClineMcpConfig -AiProvider $AiConfig.Provider -McpProfile "SearchOnly"

    $ignore_path = Join-Path $ops_root ".clineignore"
    $ignore_text = @'
# Managed by AI_Dev_Setup.ps1 (Deployment 2)
**/*.log
**/*.evtx
**/*.dmp
**/*.zip
**/*.tar.gz
'@

    Write-Utf8NoBom -FilePath $ignore_path -Content $ignore_text

    $rules_path = Join-Path $ops_root ".clinerules"
    $rules_text = @'
# Deployment 2: Remote Diagnostics & Repair Rules (Dual-Mode: PuTTY/Plink + OpenSSH)

## Control Plane & Host Discovery
- **Temporary Client Machines (Zero-Key Mode):** Launch the OS pre-flight script (`MacOS\connect_macos_v2.ps1`, `Linux\connect_linux.ps1`, or `Windows\connect_windows.ps1`) from a non-elevated terminal to open a shared PuTTY session using `C:\Development\AI\AI Agents\AI Primer Agent\PuTTY\putty.exe` and `plink.exe`. Execute Unix commands with `plink.exe -ssh -share -batch -T -noagent` (single-quoted remote commands, `MSYS_NO_PATHCONV=1` in Git Bash) and Windows PowerShell via `Windows\win-plink.ps1` (UTF-16LE Base64). Do NOT edit `%USERPROFILE%\.ssh\config`, `inventory.md`, or install SSH keys on temporary client machines.
- **Managed / Repeatable Hosts (Key-Based OpenSSH):** Read `inventory.md` first to confirm the target's SSH alias, OS (`Linux`, `macOS`, `Windows`), shell, and risk tier before running any command. Connect using native OpenSSH (`ssh <alias> "<cmd>"`), and use `./bin/win-ssh.sh <alias> '<powershell>'` for Windows PowerShell.

## Strict Safety & Two-Phase Repair
- **Read-Only First:** Always start with non-mutating diagnostic commands. Summarize the root cause, proposed repair command, and rollback step BEFORE requesting approval for any mutating command (editing configs, restarting services, modifying registry/firewall rules).
- **Never Run Interactive Programs:** Never execute `top`, `htop`, `tail -f`, `less`, `vim`, `nano`, or bare `ssh`/`plink` without a terminating remote command. On macOS `zsh`, invoke `/usr/bin/log` (never bare `log`, which is a `zsh` builtin).
- **On-Demand Target Security:** Targets keep SSH stopped when idle. If connection fails, report that SSH is turned off and wait for the user to enable it. Offer to turn SSH / Remote Login (and Remote Login Full Disk Access on macOS) OFF when finished.

## Token & Context Discipline
- **Truncate at the Source:** Cap every remote command's output BEFORE it crosses SSH/Plink (e.g., `| tail -n 60`, `journalctl -n 50 --no-pager`, `Get-WinEvent -MaxEvents 25`, `Select-Object -First 30`). Never dump entire log files.

## Task Documentation & Logging (Mandatory)
- Every diagnostic or repair session MUST be logged under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Log structure: 1) Target & Symptom, 2) Diagnostic Findings, 3) Repair Commands & Rollback Plan, 4) Post-Fix Verification.
- Only read or write files inside the *current* task's subfolder. Do not scan unrelated historical folders under `Tasks/`.
'@

    Write-TemplateFileIfMissing -FilePath $rules_path -Content $rules_text -Label "SysAdmin .clinerules" | Out-Null

    Write-Host "`n[D2 5/5] Verifying Deployment 2 (Remote SSH & PuTTY/Plink SysAdmin)..." -ForegroundColor Cyan

    $failures = 0

    $key_ok = (Test-Path -Path $ops_key) -and (Test-Path -Path $ops_pub_key)
    $failures += Write-CheckResult -Passed $key_ok -Name "Ops SSH Key (ed25519)" -Detail $(if ($key_ok) { $ops_pub_key } else { "Missing $ops_key" })

    $cfg_ok = (Test-Path -Path $ssh_config) -and ((Get-Content -Path $ssh_config -Raw) -match "BatchMode yes")
    $failures += Write-CheckResult -Passed $cfg_ok -Name "OpenSSH Config" -Detail $(if ($cfg_ok) { "$ssh_config (BatchMode yes, ConnectTimeout 10)" } else { "Missing fail-fast settings" })

    $putty_dir = Join-Path $IdeToolsRoot "PuTTY"
    $putty_ok  = (Test-Path -Path (Join-Path $putty_dir "putty.exe")) -and (Test-Path -Path (Join-Path $putty_dir "plink.exe"))
    $failures += Write-CheckResult -Passed $putty_ok -Name "Portable PuTTY & Plink" -Detail $(if ($putty_ok) { "$putty_dir (putty.exe & plink.exe verified)" } else { "Missing putty.exe or plink.exe in $putty_dir" })

    $mac_preflight_ok = (Test-Path -Path (Join-Path $ops_root "MacOS\connect_macos_v2.ps1")) -or (Test-Path -Path (Join-Path $ops_root "MacOS\connect_macos.ps1"))
    $lin_preflight_ok = Test-Path -Path (Join-Path $ops_root "Linux\connect_linux.ps1")
    $win_preflight_ok = (Test-Path -Path (Join-Path $ops_root "Windows\connect_windows.ps1")) -and (Test-Path -Path (Join-Path $ops_root "Windows\win-plink.ps1"))
    $preflight_ok     = $mac_preflight_ok -and $lin_preflight_ok -and $win_preflight_ok
    $failures += Write-CheckResult -Passed $preflight_ok -Name "Zero-Key Pre-Flight Scripts" -Detail $(if ($preflight_ok) { "MacOS, Linux & Windows PuTTY/Plink scripts verified" } else { "Missing one or more connect_*.ps1 / win-plink.ps1 scripts under $ops_root" })

    $ws_ok = (Test-Path -Path $inventory_path) -and (Test-Path -Path $win_ssh_path) -and (Test-Path -Path $rules_path) -and (Test-Path -Path $tasks_dir)
    $failures += Write-CheckResult -Passed $ws_ok -Name "SysAdmin Workspace" -Detail $(if ($ws_ok) { "$ops_root (inventory.md, bin/win-ssh.sh, .clinerules, Tasks/, OS templates)" } else { "Missing SysAdmin files" })

    if ($failures -gt 0) {
        throw "Deployment 2 finished with $failures failed verification check(s)."
    }

    $pub_key_text = (Get-Content -Path $ops_pub_key -Raw).Trim()

    $codium_bat = Join-Path $IdeToolsRoot "launch_codium.bat"

    Write-Host "`n  [OK] Deployment 2 verified ($ops_root)." -ForegroundColor Green

    Write-Host "`n==============================================================================" -ForegroundColor Cyan
    Write-Host " NEXT STEPS: CONNECTING CLINE TO REMOTE TARGETS (WINDOWS / MACOS / LINUX)" -ForegroundColor Cyan
    Write-Host "==============================================================================" -ForegroundColor Cyan

    Write-Host "`n[STEP 1] Public Key File ($ops_pub_key):" -ForegroundColor Yellow
    Write-Host "  (Do NOT run this line as a command - it is embedded in the commands below.)" -ForegroundColor DarkGray
    Write-Host "  $pub_key_text" -ForegroundColor White

    Write-Host "`n[STEP 2] One-Time Target Setup & Instant On/Off Toggle:" -ForegroundColor Yellow

    Write-Host "`n  A) WINDOWS 11 TARGET (Run in Elevated PowerShell on the target):" -ForegroundColor Green
    Write-Host "     1. Enable built-in SSH (Manual startup) & set PowerShell as default shell:"
    Write-Host "        Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0"
    Write-Host "        Set-Service -Name sshd -StartupType Manual"
    Write-Host '        $sh = if (Test-Path "C:\Program Files\PowerShell\7\pwsh.exe") { "C:\Program Files\PowerShell\7\pwsh.exe" } else { "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" }'
    Write-Host '        New-ItemProperty -Path "HKLM:\SOFTWARE\OpenSSH" -Name DefaultShell -Value $sh -PropertyType String -Force'
    Write-Host "     2. Append key to administrators_authorized_keys & lock ACLs:"
    Write-Host "        New-Item -ItemType Directory -Path 'C:\ProgramData\ssh' -Force | Out-Null"
    Write-Host "        Add-Content -Path 'C:\ProgramData\ssh\administrators_authorized_keys' -Value '$pub_key_text' -Encoding Ascii"
    Write-Host '        icacls.exe "C:\ProgramData\ssh\administrators_authorized_keys" /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"'
    Write-Host "     3. Turn ON / OFF : Start-Service sshd   |   Stop-Service sshd"

    Write-Host "`n  B) MACOS TARGET (Enable Remote Login FIRST, then log in & install key):" -ForegroundColor Green
    Write-Host "     1. On the Mac: System Settings -> General -> Sharing -> turn 'Remote Login' ON."
    Write-Host "        Click (i) -> set 'Only these users' (your account) and enable 'Allow full disk access for remote users'."
    Write-Host "        If ping/SSH times out: System Settings -> Network -> Firewall -> Options -> turn 'Enable stealth mode' OFF"
    Write-Host "        and ensure 'Automatically allow built-in software to receive incoming connections' is ON."
    Write-Host "     2. Connect from Windows using PuTTY OR PowerShell 'ssh -o BatchMode=no <user>@<mac-ip>'"
    Write-Host "        (BatchMode=no allows the one-time password login), then run on the Mac:"
    Write-Host "        mkdir -p ~/.ssh && chmod 700 ~/.ssh"
    Write-Host "        echo '$pub_key_text' >> ~/.ssh/authorized_keys"
    Write-Host "        chmod 600 ~/.ssh/authorized_keys"
    Write-Host "     3. (Alternative one-liner from Windows PowerShell instead of PuTTY:)"
    Write-Host '        Get-Content "$env:USERPROFILE\.ssh\id_ed25519_ops.pub" | ssh -o BatchMode=no <user>@<mac-ip> "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"'
    Write-Host "     4. Turn ON / OFF : Flip the 'Remote Login' toggle in System Settings."

    Write-Host "`n  C) LINUX TARGET:" -ForegroundColor Green
    Write-Host "     1. Ensure SSH is running (sudo systemctl start ssh  or  sshd), then log in via PuTTY"
    Write-Host "        or 'ssh -o BatchMode=no <user>@<ip>' and run:"
    Write-Host "        mkdir -p ~/.ssh && chmod 700 ~/.ssh"
    Write-Host "        echo '$pub_key_text' >> ~/.ssh/authorized_keys"
    Write-Host "        chmod 600 ~/.ssh/authorized_keys"
    Write-Host "     2. Optional idle lock : sudo systemctl disable --now ssh   (use sshd on Arch/Manjaro)"
    Write-Host "     3. Turn ON / OFF      : sudo systemctl start ssh   |   sudo systemctl stop ssh"

    Write-Host "`n  D) OPTIONAL DIRECT USB LINK (Broken LAN / Air-Gapped Target):" -ForegroundColor Green
    Write-Host "     - Connect via USB4/Thunderbolt C-to-C cable, USB-Ethernet + patch cable, or OTG gadget."
    Write-Host "     - Target resolves via mDNS as TARGET-HOSTNAME.local; unplug cable for instant kill switch."

    Write-Host "`n[STEP 3] Register Target, Test & Launch Cline (On This Machine):" -ForegroundColor Yellow
    Write-Host "  1. Add a Host alias in : $ssh_config"
    Write-Host "  2. Update OS/shell in  : $inventory_path"
    Write-Host '  3. Test in Git Bash    : ssh <alias> "hostname"   (must return hostname with no password)'
    Write-Host "  4. Launch & open folder: $codium_bat -> Open Folder -> $ops_root"
    Write-Host "  5. Start a Cline task  : Keep terminal approval ON; Cline uses ./bin/win-ssh.sh for Windows PowerShell."
    Write-Host "==============================================================================`n" -ForegroundColor Cyan
}

# ==============================================================================
# DEPLOYMENT 3: EXCEL VBA PROJECTS
# ==============================================================================

function Install-VbaEditCli {
    param(
        [string]$IdeToolsRoot
    )

    $vba_tools_dir = Join-Path $IdeToolsRoot "VBA_Tools"
    $excel_vba_exe = Join-Path $vba_tools_dir "excel-vba.exe"

    if (-not (Test-Path -Path $vba_tools_dir)) {
        New-Item -ItemType Directory -Path $vba_tools_dir -Force | Out-Null
    }

    if (Test-Path -Path $excel_vba_exe) {
        Add-ToUserPath -DirectoryPath $vba_tools_dir | Out-Null
        Write-Host "  [OK] Standalone excel-vba.exe already present ($excel_vba_exe)." -ForegroundColor DarkGray
        return $excel_vba_exe
    }

    Write-Host "  Querying GitHub for latest markuskiller/vba-edit standalone Windows binary..." -ForegroundColor Cyan

    $downloaded_ok = $false

    try {
        $vba_rel   = Invoke-RestMethod -Uri "https://api.github.com/repos/markuskiller/vba-edit/releases/latest" -Headers @{ "User-Agent" = "PowerShell-AI-Dev-Setup" }
        $exe_asset = $vba_rel.assets | Where-Object { $_.name -match "^excel-vba.*\.exe$" } | Select-Object -First 1
        $zip_asset = $vba_rel.assets | Where-Object { $_.name -match "excel-vba.*\.zip$|vba-edit.*win.*\.zip$" } | Select-Object -First 1

        if ($exe_asset) {
            Write-Host "  Downloading $($exe_asset.name)..." -ForegroundColor Cyan
            Invoke-FastDownload -Uri $exe_asset.browser_download_url -OutFile $excel_vba_exe
            $downloaded_ok = Test-Path -Path $excel_vba_exe
        } elseif ($zip_asset) {
            $temp_zip = Join-Path $env:TEMP $zip_asset.name

            try {
                Write-Host "  Downloading $($zip_asset.name)..." -ForegroundColor Cyan
                Invoke-FastDownload -Uri $zip_asset.browser_download_url -OutFile $temp_zip
                Expand-ZipSafe -ZipPath $temp_zip -DestinationPath $vba_tools_dir

                $found_exe = Get-ChildItem -Path $vba_tools_dir -Filter "excel-vba.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1

                if ($found_exe -and ($found_exe.FullName -ine $excel_vba_exe)) {
                    Copy-Item -Path $found_exe.FullName -Destination $excel_vba_exe -Force
                }

                $downloaded_ok = Test-Path -Path $excel_vba_exe
            } finally {
                Remove-Item -Path $temp_zip -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        Write-Host "  [WARN] GitHub binary lookup failed ($($_.Exception.Message)); attempting Python fallback..." -ForegroundColor Yellow
    }

    if ($downloaded_ok) {
        Add-ToUserPath -DirectoryPath $vba_tools_dir | Out-Null
        Write-Host "  Installed standalone excel-vba.exe to $vba_tools_dir (added to User PATH)." -ForegroundColor Green
        return $excel_vba_exe
    }

    if (Get-Command "uv" -ErrorAction SilentlyContinue) {
        Invoke-NativeClean -FilePath "uv" -Arguments @("tool", "install", "vba-edit") | Out-Null
        Refresh-SessionPath
    } else {
        $local_py = Find-LocalPythonExe -IdeToolsRoot $IdeToolsRoot

        if ($local_py) {
            Invoke-NativeClean -FilePath $local_py -Arguments @("-m", "pip", "install", "--user", "-U", "vba-edit") | Out-Null
            Refresh-SessionPath
        }
    }

    $cmd_vba = Get-Command "excel-vba" -ErrorAction SilentlyContinue

    if ($cmd_vba) {
        return $cmd_vba.Source
    }

    Write-Host "  [WARN] excel-vba CLI could not be installed automatically; install manually or via 'uv tool install vba-edit'." -ForegroundColor Yellow
    return $null
}

function Invoke-Deployment3ExcelVba {
    param(
        [string]$IdeToolsRoot,
        [PSCustomObject]$AiConfig
    )

    Write-Host "`n=== Deployment 3: Excel VBA Projects ===" -ForegroundColor Cyan

    $vba_root = Read-ConfirmedValue -PromptLabel "Excel VBA project workspace folder" -DefaultValue "C:\Development\Excel_VBA\MyProject"

    $src_dir     = Join-Path $vba_root "src"
    $backups_dir = Join-Path $vba_root "Backups"
    $tasks_dir   = Join-Path $vba_root "Tasks"
    $scripts_dir = Join-Path $vba_root "scripts"

    Write-Host "`n[D3 1/5] Installing VBA syntax extension (serkonda7.vscode-vba) & vba-edit CLI..." -ForegroundColor Cyan
    Install-VSCodiumExtensionSafe -IdeToolsRoot $IdeToolsRoot -ExtensionId "serkonda7.vscode-vba"
    $excel_vba_bin = Install-VbaEditCli -IdeToolsRoot $IdeToolsRoot

    Write-Host "`n[D3 2/5] Scaffolding VBA project directories ($vba_root)..." -ForegroundColor Cyan

    foreach ($dir in @($vba_root, $src_dir, $backups_dir, $tasks_dir, $scripts_dir)) {
        if (-not (Test-Path -Path $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
    }

    Write-Host "`n[D3 3/5] Deploying vba-config.toml & safe backup helper..." -ForegroundColor Cyan

    $vba_toml_path = Join-Path $vba_root "vba-config.toml"

    if (-not (Test-Path -Path $vba_toml_path)) {
        $vba_toml = @'
[general]
vba_directory = "./src"
in_file_headers = true
skip_empty = true
with_references = true

[references]
refs_file = "vba-references.toml"
'@

        Write-Utf8NoBom -FilePath $vba_toml_path -Content $vba_toml
        Write-Host "  Created vba-config.toml: $vba_toml_path" -ForegroundColor Green
    } else {
        Write-Host "  [OK] Existing vba-config.toml preserved." -ForegroundColor DarkGray
    }

    $backup_ps1_path = Join-Path $scripts_dir "backup_workbook.ps1"
    $backup_ps1_text = @'
<#
.SYNOPSIS
    Creates a timestamped backup of an Excel macro workbook into Backups/ before VBA import.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$WorkbookPath
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -Path $WorkbookPath)) {
    throw "Workbook not found: $WorkbookPath"
}

$project_root = Split-Path -Path $PSScriptRoot -Parent
$backups_dir  = Join-Path $project_root "Backups"

if (-not (Test-Path -Path $backups_dir)) {
    New-Item -ItemType Directory -Path $backups_dir -Force | Out-Null
}

$base_name = [System.IO.Path]::GetFileNameWithoutExtension($WorkbookPath)
$extension = [System.IO.Path]::GetExtension($WorkbookPath)
$stamp     = Get-Date -Format "yyyy-MM-dd_HHmmss"
$dest_file = Join-Path $backups_dir "${base_name}_${stamp}${extension}"

Copy-Item -Path $WorkbookPath -Destination $dest_file -Force
Write-Host "[OK] Backed up workbook to: $dest_file" -ForegroundColor Green
'@

    Write-Utf8NoBom -FilePath $backup_ps1_path -Content $backup_ps1_text
    Write-Host "  Deployed backup helper: $backup_ps1_path" -ForegroundColor Green

    Write-Host "`n[D3 4/5] Deploying Search-Only MCP Profile, .clineignore & VBA .clinerules..." -ForegroundColor Cyan
    Update-ClineMcpConfig -AiProvider $AiConfig.Provider -McpProfile "SearchOnly"

    $ignore_path = Join-Path $vba_root ".clineignore"
    $ignore_text = @'
# Managed by AI_Dev_Setup.ps1 (Deployment 3) - blocks binary Office & UserForm files from context
Backups/
**/*.xlsm
**/*.xlsb
**/*.xlsx
**/*.xls
**/*.frx
**/*.zip
**/*.log
'@

    Write-Utf8NoBom -FilePath $ignore_path -Content $ignore_text

    $rules_path = Join-Path $vba_root ".clinerules"
    $rules_text = @'
# Deployment 3: Excel VBA Development Rules (Managed by AI_Dev_Setup.ps1)

## Workbook Sync & Backup Safety (Mandatory)
- NEVER read or edit binary `.xlsm`/`.xlsb` files directly; edit only exported plain-text `.bas`, `.cls`, and `.frm` modules under `src/`.
- Before importing modified modules back into an Excel workbook, ALWAYS run `powershell -ExecutionPolicy Bypass -File scripts/backup_workbook.ps1 -WorkbookPath "<workbook.xlsm>"` first.
- Use `excel-vba` (`vba-edit`) for workbook synchronization:
  - Verify Excel Trust Center setting: `excel-vba check`
  - Export modules + references: `excel-vba export -f "<workbook.xlsm>" --conf vba-config.toml`
  - Import modules + references: `excel-vba import -f "<workbook.xlsm>" --conf vba-config.toml`
  - Live sync session: `excel-vba edit -f "<workbook.xlsm>" --conf vba-config.toml`
- After every import, remind the user to open Excel's VBA Editor (`Alt+F11`) and run **Debug -> Compile VBAProject** to verify zero compile errors.

## Strict VBA Coding & 64-Bit Standards
- Always include `Option Explicit` at the top of every module.
- All Windows API declarations MUST be 64-bit Office compatible (`Declare PtrSafe ...`, `LongPtr` for handles/pointers).
- Enforce clean formatting:
  - Blank lines before and after multi-line control blocks (`If ... End If`, `Do ... Loop`, `For ... Next`, `Select Case ... End Select`, and `Case` sub-blocks).
  - Blank lines between variable assignment groups with dissimilar name prefixes.
  - Use `snake_case` for local procedure variables and `PascalCase` for module-level/public variables, constants, functions, and subs.
- Prefer targeted diffs (`replace_in_file`) over rewriting entire modules.

## Task Documentation & Logging (Mandatory)
- Every feature, refactor, or bug fix MUST be logged under `Tasks/<Meaningful Task Name>/YYYY-MM-DD - <Meaningful Task Name>.md`.
- Log structure: 1) Goal / Issue, 2) Findings / API References, 3) Modules & References Modified, 4) Backup File & Compile Verification.
- Only read or write files inside the *current* task's subfolder. Do not scan unrelated historical folders under `Tasks/`.
'@

    Write-Utf8NoBom -FilePath $rules_path -Content $rules_text
    Write-Host "  Updated VBA .clinerules & .clineignore in: $vba_root" -ForegroundColor Green

    Write-Host "`n[D3 5/5] Verifying Deployment 3 (Excel VBA Projects)..." -ForegroundColor Cyan

    $failures   = 0
    $codium_cli = Join-Path $IdeToolsRoot "VSCodium\bin\codium.cmd"
    $ext_list   = (Invoke-NativeClean -FilePath $codium_cli -Arguments @("--list-extensions")).Output -split "`r?`n"
    $vba_ext_ok = $ext_list -contains "serkonda7.vscode-vba"
    $failures += Write-CheckResult -Passed $vba_ext_ok -Name "VBA Syntax Extension" -Detail $(if ($vba_ext_ok) { "serkonda7.vscode-vba installed" } else { "Missing serkonda7.vscode-vba" })

    $cli_ok = (-not [string]::IsNullOrWhiteSpace($excel_vba_bin)) -and (Test-Path -Path $excel_vba_bin)
    $failures += Write-CheckResult -Passed $cli_ok -Name "vba-edit CLI (excel-vba)" -Detail $(if ($cli_ok) { $excel_vba_bin } else { "Not found (install manually or via uvx excel-vba)" })

    $ws_ok = (Test-Path -Path $src_dir) -and (Test-Path -Path $backups_dir) -and (Test-Path -Path $tasks_dir) -and (Test-Path -Path $backup_ps1_path) -and (Test-Path -Path $rules_path)
    $failures += Write-CheckResult -Passed $ws_ok -Name "VBA Workspace Scaffolding" -Detail $(if ($ws_ok) { "$vba_root (src/, Backups/, Tasks/, vba-config.toml, .clinerules)" } else { "Missing workspace files" })

    if ($failures -gt 0) {
        throw "Deployment 3 finished with $failures failed verification check(s)."
    }

    Write-Host "`n  [OK] Deployment 3 verified ($vba_root)." -ForegroundColor Green
    Write-Host "  One-time Excel prerequisite: File -> Options -> Trust Center -> Trust Center Settings -> Macro Settings -> Enable 'Trust access to the VBA project object model'." -ForegroundColor Yellow
}

# ==============================================================================
# MAIN MENU & DISPATCH
# ==============================================================================
try {
    Write-Host "`n=== Unified AI & Cline Development Setup (AI_Dev_Setup.ps1) ===" -ForegroundColor Cyan

    if ([string]::IsNullOrWhiteSpace($Mode)) {
        Write-Host "  1) Deployment 1 - WordPress & Websites (Core IDE + Local/XAMPP + Novamira + Browser MCP)"
        Write-Host "  2) Deployment 2 - Remote Diagnostics & Repair (Core IDE + SSH PowerShell/Bash SysAdmin)"
        Write-Host "  3) Deployment 3 - Excel VBA Projects (Core IDE + VBA Syntax + vba-edit CLI + Scaffolding)"
        Write-Host "  4) Core Only    - Portable IDE Suite + LLM & Web Search Sync Only"
        Write-Host "  5) Switch Model - Fast LLM Provider, Model, Token Limits, Global Rule & MCP Profile Sync"
        Write-Host "  6) WP-CLI Only  - Standalone XAMPP WP-CLI Install / Refresh"

        $menu_pick = Read-ConfirmedValue -PromptLabel "Select deployment or mode (1-6)" -DefaultValue "1"

        switch ($menu_pick) {
            "1" { $Mode = "Deployment1" }
            "2" { $Mode = "Deployment2" }
            "3" { $Mode = "Deployment3" }
            "4" { $Mode = "CoreOnly" }
            "5" { $Mode = "SwitchModel" }
            "6" { $Mode = "WpCli" }
            default { throw "Invalid selection '$menu_pick'. Enter 1-6." }
        }
    }

    if ($Mode -eq "WpCli") {
        $XamppPath = Read-ConfirmedValue -PromptLabel "Confirm XAMPP installation directory" -DefaultValue "C:\Development\WordPress\xampp"

        Install-XamppWpCli -XamppPath $XamppPath | Out-Null
        Write-Host "`n=== WP-CLI Setup Complete ===" -ForegroundColor Green
        exit 0
    }

    $IdeToolsRoot = Read-ConfirmedValue -PromptLabel "Portable IDE tools directory" -DefaultValue "C:\Development\AI\AI Agents\AI Primer Agent"
    $AiConfig     = Resolve-MandatoryAiConfig

    switch ($Mode) {
        "Deployment1" {
            Invoke-IdeSuiteWorkflow -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig -McpProfile "WebBrowser"
            Invoke-Deployment1WordPress -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig
        }

        "Deployment2" {
            Invoke-IdeSuiteWorkflow -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig -McpProfile "SearchOnly"
            Invoke-Deployment2SysAdmin -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig
        }

        "Deployment3" {
            Invoke-IdeSuiteWorkflow -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig -McpProfile "SearchOnly"
            Invoke-Deployment3ExcelVba -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig
        }

        "CoreOnly" {
            Invoke-IdeSuiteWorkflow -IdeToolsRoot $IdeToolsRoot -AiConfig $AiConfig -McpProfile "SearchOnly"
        }

        "SwitchModel" {
            Write-Host "`nSelect active MCP Profile for Cline:" -ForegroundColor Cyan
            Write-Host "  1) Deployment 1 (Web Browser + Web Search)"
            Write-Host "  2) Deployment 2 & 3 (Web Search Only - lowest token footprint)"

            $mcp_pick    = Read-ConfirmedValue -PromptLabel "Select MCP Profile (1 or 2)" -DefaultValue "1"
            $mcp_profile = if ($mcp_pick -eq "2") { "SearchOnly" } else { "WebBrowser" }

            Write-Host "`n=== Syncing AI Provider, Model, Git Bash, Rules & MCP Profile ($mcp_profile) ===" -ForegroundColor Cyan
            $ContinueDir = Join-Path $IdeToolsRoot "VSCodium\data\continue-data"

            Sync-VSCodiumUserSettings -IdeToolsRoot $IdeToolsRoot
            Sync-ContinueConfigYaml -ContinueDir $ContinueDir -AiProvider $AiConfig.Provider -BaseUrl $AiConfig.BaseUrl -ModelId $AiConfig.Model -ApiKey $AiConfig.ApiKey
            Sync-ClinePortableConfig -IdeToolsRoot $IdeToolsRoot -AiProvider $AiConfig.Provider -BaseUrl $AiConfig.BaseUrl -ModelId $AiConfig.Model -ApiKey $AiConfig.ApiKey -ContextWindow $AiConfig.ContextWindow -MaxTokens $AiConfig.MaxTokens
            Update-ClineMcpConfig -AiProvider $AiConfig.Provider -McpProfile $mcp_profile

            $sync_fail = 0
            $usr_check = Test-VSCodiumUserSettingsConfigured -IdeToolsRoot $IdeToolsRoot
            $sync_fail += Write-CheckResult -Passed $usr_check.Passed -Name "VSCodium Settings" -Detail $usr_check.Detail

            if ($AiConfig.Provider -ne "claude-cli") {
                $cline_check = Test-ClineV4ConfigSynced -AiProvider $AiConfig.Provider -ExpectedBaseUrl $AiConfig.BaseUrl -ExpectedModel $AiConfig.Model -ExpectedContext $AiConfig.ContextWindow -ExpectedMaxTokens $AiConfig.MaxTokens
                $sync_fail += Write-CheckResult -Passed $cline_check.Passed -Name "Cline v4 Config" -Detail $cline_check.Detail
            }

            if ($sync_fail -gt 0) {
                throw "Sync verification failed."
            }
        }
    }

    Write-Host "`n=== All Requested Tasks Complete ($Mode) ===" -ForegroundColor Green
    Write-Host "Launch VSCodium : $(Join-Path $IdeToolsRoot 'launch_codium.bat')" -ForegroundColor Yellow
    Write-Host "Active AI Model : $($AiConfig.Provider) | $($AiConfig.Model) ($($AiConfig.ContextWindow) ctx / $($AiConfig.MaxTokens) maxOut)" -ForegroundColor Yellow
    exit 0
} catch {
    Write-Host "`n[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}