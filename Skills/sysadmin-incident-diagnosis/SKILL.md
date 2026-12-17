---
name: sysadmin-incident-diagnosis
description: Structured IT and infrastructure incident diagnosis across Windows Event Logs, Linux systemd/journalctl, macOS unified logs, web servers (Apache/XAMPP, Nginx, IIS), databases (MySQL/MariaDB, SQLite), DNS, TLS, and remote transport failures. Use when troubleshooting outages, crashes, service failures, slow hosts, port conflicts, or authentication errors.
license: MIT
compatibility: Windows, Linux, and macOS local or remote hosts via WinRM or OpenSSH.
metadata:
  author: Ai Agent Assistant
  version: "1.0.0"
  domain: sysadmin
---

# SysAdmin Incident Diagnosis & Triage

Diagnose system, service, network, and application-host failures methodically using evidence first, then propose a verified fix with an explicit rollback plan before making any mutating change.

## Core Triage Workflow
1. **Stabilize & Scope:** Identify affected host(s), service(s), start time, recent changes, and blast radius.
2. **Collect Bounded Evidence (Read-Only):** Capture only the relevant time window and tail of logs to avoid flooding context.
3. **Correlate & Isolate Root Cause:** Separate primary failures (e.g., port conflict, disk full, expired cert, broken config syntax, OOM kill) from secondary symptoms.
4. **Propose Fix + Rollback:** Present exact commands, affected files/services, verification checks, and rollback steps before mutating state.
5. **Verify Post-Fix Health:** Re-run service status, syntax/config tests, and live endpoint probes before closing the incident.

## Platform Diagnostic Commands

### Windows (PowerShell 5.1)
- Recent Critical/Error Events: `Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddHours(-6)} -MaxEvents 40 | Format-Table TimeCreated, LogName, ProviderName, Id, Message -Wrap`
- Service Failure & Dependencies: `Get-CimInstance Win32_Service -Filter "Name='<svc>'" | Select-Object Name, State, StartMode, PathName, ExitCode`
- Port Conflict Check: `Get-NetTCPConnection -LocalPort <port> -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-Process -Id $_.OwningProcess -EA SilentlyContinue; [PSCustomObject]@{Port=$_.LocalPort; State=$_.State; PID=$_.OwningProcess; Process=$p.ProcessName} }`
- DNS & TLS: `Resolve-DnsName <host> -ErrorAction SilentlyContinue`; `Test-NetConnection <host> -Port <port>`

### Linux (systemd / POSIX)
- Failed Units & Journal: `systemctl --failed --no-pager` and `journalctl -u <unit> --since "2 hours ago" -p err --no-pager | tail -n 60`
- Kernel / OOM Kills: `dmesg -T | grep -iE 'oom|killed|error|segfault' | tail -n 30`
- Disk & Inodes: `df -h && df -i | head -n 25`
- Web / DB Config Checks: `nginx -t`, `apachectl configtest`, `mysqladmin ping`

### macOS
- Unified Log Errors: `log show --last 30m --predicate 'eventMessage CONTAINS[c] "error" OR messageType == 16' --style compact | tail -n 60`
- LaunchDaemons & Services: `launchctl list | grep -v '^-' | head -n 40`

### Local Portable XAMPP / Web Stack
- Apache config test: `<XAMPP>\apache\bin\httpd.exe -t`
- Apache / PHP / MySQL error logs: inspect last 60 lines of `<XAMPP>\apache\logs\error.log`, `<XAMPP>\php\logs\php_error_log`, and `<XAMPP>\mysql\data\mysql_error.log`.
- Check antivirus/TLS interference (e.g., Kaspersky) without asking the user to disable AV; prefer Windows Schannel `System32\curl.exe --ssl-no-revoke` or Node.js with `NODE_EXTRA_CA_CERTS`.

## Mandatory Incident Report Output
1. **Symptom & Scope**
2. **Confirmed Root Cause** (with exact log/command evidence)
3. **Proposed Remediation** (step-by-step commands)
4. **Rollback Plan** (exact undo steps)
5. **Post-Fix Verification** (commands & expected healthy output)
