---
name: sysadmin-it-discovery
description: Read-only IT asset, OS, hardware, network, service, port, and firewall discovery across local and remote Windows (WinRM/PowerShell 5.1), Linux, and macOS (Zero-Key OpenSSH DPAPI) hosts. Use when auditing machines, mapping infrastructure, checking connectivity, inspecting installed software, or gathering baseline host facts before diagnosis or deployment.
license: MIT
compatibility: Windows 10/11 host with PowerShell 5.1+, native OpenSSH (ssh.exe), and WinRM; targets Windows, Linux, and macOS.
metadata:
  author: Ai Agent Assistant
  version: "1.0.0"
  domain: sysadmin
---

# SysAdmin IT Discovery (Read-Only First)

Perform structured, non-destructive IT discovery across local and remote hosts using Ai Agent Assistant's Zero-Key remote architecture (native Windows `ssh.exe` + DPAPI for Linux/macOS; WinRM / PowerShell Remoting for Windows).

## Safety Guardrails
- **Read-only first:** Never modify services, firewall rules, registry keys, packages, or config files during discovery.
- **Zero plaintext secrets:** Never print, echo, log, or write passwords, API keys, DPAPI blobs, `.env` contents, or private keys (`~/.ssh/id_*`).
- **Temporary client hygiene:** Do not alter `%USERPROFILE%\.ssh\config`, `inventory.md`, or target `~/.ssh/authorized_keys` on ad-hoc client machines.
- **Truncate at source:** Pipe large outputs through `Select-Object -First 50` (PowerShell) or `head -n 50` (POSIX) to preserve LLM context.
- **Require approval:** Never auto-approve remote `ssh`, `win-rm.ps1`, or `ssh-dpapi.ps1` commands.

## Discovery Checklist

### 1. Reachability & Transport Pre-Flight
- **Windows target (WinRM):** Verify TCP `5985`/`5986` (`Test-NetConnection -ComputerName <host> -Port 5985`) and confirm elevated Administrator context.
- **Linux / macOS target (OpenSSH):** Verify TCP `22` (`Test-NetConnection -ComputerName <host> -Port 22`).
- **macOS Tahoe+ Note:** If ping or SSH times out, check **System Settings -> General -> Sharing -> Remote Login (ON)** and **System Settings -> Network -> Firewall -> Options -> Enable stealth mode (OFF)** + **Automatically allow built-in software to receive incoming connections (ON)**.

### 2. Core Host Inventory Commands
- **Windows (PowerShell 5.1 ASCII-safe):**
  - OS & Uptime: `Get-CimInstance Win32_OperatingSystem | Select-Object CSName, Caption, Version, OSArchitecture, LastBootUpTime`
  - CPU / RAM / Disks: `Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model, NumberOfLogicalProcessors, TotalPhysicalMemory`; `Get-PSDrive -PSProvider FileSystem | Select-Object Name, Used, Free`
  - Network & Listening Ports: `Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -notlike '169.*' | Select-Object InterfaceAlias, IPAddress, PrefixLength`; `Get-NetTCPConnection -State Listen | Select-Object -First 40 LocalAddress, LocalPort, OwningProcess`
  - Key Services: `Get-Service | Where-Object Status -eq 'Running' | Select-Object -First 40 Name, DisplayName`
- **Linux (POSIX / systemd):**
  - OS & Uptime: `uname -a && cat /etc/os-release | head -n 10 && uptime`
  - Hardware & Disks: `nproc && free -h && df -hT | head -n 30`
  - Network & Ports: `ip -brief addr && ss -tulnp | head -n 40`
  - Services: `systemctl list-units --type=service --state=running --no-pager | head -n 40`
- **macOS:**
  - OS & Hardware: `sw_vers && uname -m && sysctl -n machdep.cpu.brand_string hw.memsize && uptime`
  - Disks & Network: `df -h | head -n 20 && ifconfig | grep -E '^[a-z]|inet '`
  - Listening Ports & Firewall: `lsof -nP -iTCP -sTCP:LISTEN | head -n 40`; `/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate --getstealthmode`

## Output Format
Summarize findings in a concise Markdown table:
1. **Host Profile** (Hostname, OS/Version, CPU/RAM/Disk headroom)
2. **Network & Listening Services** (IPs, open ports, active daemons)
3. **Anomalies / Risks** (low disk, stopped critical services, firewall/port blocks)
4. **Recommended Next Step** (hand off to `sysadmin-incident-diagnosis` or deployment planning)
