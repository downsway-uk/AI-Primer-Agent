---
name: cross-os-target-admin
description: Core IT Services administration, system & application (e.g. WordPress) log review, configuration/networking/SSH/WinRM/RDP diagnostics, script/code debugging, and safe software/service deployment across localhost and remote Windows, macOS, and Linux machines.
license: MIT
---

# Core IT Services & Cross-OS Target Administration

Every project in **Ai Agent Assistant** embeds **IT Services** by default. Provided the user supplies appropriate login/administrator credentials, Cline can connect to **localhost** or remote **Windows**, **macOS**, and **Linux** machines over **PowerShell / WinRM**, **SSH**, or **RDP** to:
1. **Review system & application logs** (OS event logs, syslog/journalctl, WordPress `debug.log`, Apache/Nginx/IIS/PHP/MySQL logs).
2. **Diagnose and fix system & application errors** (including WordPress sites, plugins, themes, DB, PHP/Xdebug, networking, DNS, firewalls).
3. **Troubleshoot remote access services** (SSH `:22`, WinRM `:5985/:5986`, **RDP `:3389` / TermService / NLA**).
4. **Configure and install software & services safely** with backup + rollback verification.

## 1. Connecting (Localhost & Remote SSH / WinRM / RDP)
- **Localhost (Windows):** Run PowerShell (`powershell.exe` / `pwsh`) directly; check elevation when admin rights are needed.
- **Remote Windows (PowerShell / WinRM):** `SysAdmin\bin\sysadmin-run.ps1 -Target <alias> -Command "<ps>"` (or `SysAdmin\Windows\connect_winrm.ps1` / `win-rm.ps1` with Kerberos SSO or temporary DPAPI credentials; `-Disconnect` purges credentials).
- **Remote Windows (RDP `:3389`):** `SysAdmin\Windows\connect_rdp.ps1 -ComputerName <host> -Port 3389 [-TestOnly]` to test TCP `:3389` or launch `mstsc.exe`; diagnose RDP over WinRM (`TermService`, `fDenyTSConnections`, `UserAuthentication`, firewall rules, `TerminalServices-LocalSessionManager/Operational` event logs).
- **Remote macOS & Linux (Bash / OpenSSH):** `SysAdmin\bin\sysadmin-run.ps1 -Target <alias> -Command "<bash>"` (or `SysAdmin\MacOS\connect_macos_ssh.ps1` / `SysAdmin\Linux\connect_linux_ssh.ps1` with `SysAdmin\bin\ssh-dpapi.ps1` + `SSH_ASKPASS`; zero SSH keys left on temporary machines).
- Never print, log, or commit passwords, API keys, private keys, or DPAPI blobs. Never send remote secrets to Cloud LLMs.

## 2. Core IT Services Workflows (Read-Only First & Truncate Output)

### (a) System & Application Logs (OS + WordPress / Web / DB)
- **Windows:** `Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2,3} -MaxEvents 40 | Format-Table TimeCreated, ProviderName, Id, Message -Wrap`; RDP: `Get-WinEvent -LogName 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational' -MaxEvents 30`; App/WP: `Get-Content <logpath> -Tail 80` (`apache\logs\error.log`, `php\logs\php_error_log`, `mysql\data\*.err`, `wp-content\debug.log`).
- **Linux:** `journalctl -p err..emerg -n 60 --no-pager`; `tail -n 80 /var/log/syslog /var/log/nginx/error.log /var/log/apache2/error.log <site>/wp-content/debug.log 2>/dev/null`.
- **macOS:** `log show --last 30m --predicate 'messageType == 16 OR messageType == 17' --style compact | tail -n 80`; `tail -n 80 /var/log/system.log ~/Library/Logs/*/*.log 2>/dev/null`.

### (b) Networking, Services, SSH / WinRM / RDP & WordPress Diagnostics
- **Windows:** `Get-NetIPConfiguration`; `Get-NetTCPConnection -State Listen | Select-Object -First 40`; `Resolve-DnsName <host>`; `Get-NetFirewallProfile`; `Get-Service TermService, WinRM, sshd, Apache*, MySQL* -ErrorAction SilentlyContinue`; RDP registry: `Get-ItemProperty 'HKLM:\System\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections` & `WinStations\RDP-Tcp` (`PortNumber`, `UserAuthentication`).
- **Linux:** `ip -br addr; ip route; ss -tulpn | head -n 40; systemctl --failed --no-pager; ufw status 2>/dev/null || iptables -S | head -n 40`.
- **macOS:** `ifconfig | grep -E '^[a-z]|inet '; scutil --dns | head -n 40; lsof -iTCP -sTCP:LISTEN -nP | head -n 40; /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate --getstealthmode`.
- **WordPress / Web Apps:** Read-only WP-CLI triage (`wp core version`, `wp plugin list`, `wp theme list`, `wp db check`, `wp cron event list`), `php -l`, `apachectl configtest` / `nginx -t`, and live `xdebug` (`:9003`) / `chrome-devtools`. Never push local dev tooling to live hosting.

### (c) Script & Code Debugging
- Validate syntax first: PowerShell AST (`Parser::ParseFile`), Bash (`bash -n`), Python (`py_compile`), PHP (`php -l`), `.NET` (`dotnet build`). Use trace modes and MCP debuggers (`mcp-debugger`, `xdebug`, `chrome-devtools`).

### (d) Safe Software & Configuration Deployment
- **Two-Phase Safety Gate:** Present (1) root cause/state, (2) backup command, (3) exact change/install command, (4) rollback command before mutating any target.
- **Windows:** `winget install/upgrade --silent --accept-package-agreements --accept-source-agreements`, MSI (`msiexec /qn`), `Set-Service` / `Restart-Service`, firewall/config updates (never auto-reboot without approval).
- **macOS / Linux:** `brew` / `apt-get` / `dnf`, back up `/etc/...`, validate `nginx -t` / `apachectl configtest` / `sshd -t`, reload `systemctl`. Always verify post-change health and zero new log errors.

## 3. Authoritative Documentation First (`docs-hub` MCP)
Before proposing OS-specific commands, registry/GPO paths, protocol RFC behavior, CVE remediation priorities, or language/framework APIs, query the matching `docs-hub` tool (configured in `Data\mcp_docs_registry.json`) before falling back to generic `web-search`:
- **Windows / AD / GPO / PowerShell / Entra / Intune / Azure / .NET / Excel VBA:** `docs_ms_learn` (Microsoft Learn Streamable HTTP MCP)
- **Networking Protocols (DNS, BGP, OSPF, TLS, HTTP, IPsec, SMTP/SPF/DKIM/DMARC):** `docs_ietf_rfc`
- **macOS / Apple Frameworks & Security APIs:** `docs_apple`
- **Docker / Traefik / Nginx / Version-Specific Libraries:** `docs_context7`
- **CLI Usage & Flags (Linux / macOS / Windows):** `docs_tldr` (offline-cached) | **Linux SysAdmin Deep Reference:** `docs_linux_wiki` (ArchWiki)
- **Vulnerabilities (NIST NVD + CISA KEV + FIRST EPSS + CWE / ATT&CK):** `docs_cve_intel`
- **WordPress / Python / PHP / Web Standards:** `docs_wordpress`, `docs_python`, `docs_php`, `docs_mdn`


