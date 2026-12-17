# IT Services & Remote Administration Scripts (`C:\Development\AI\AI Agents\AI Primer Agent\SysAdmin`)

Cross-OS remote diagnostics, administration, and repair backbone embedded into **AI Primer Agent**'s Core **`IT Services`** Project Type (supporting **localhost**, **Windows**, **Linux**, **macOS**, and **WordPress**).

> **Note:** The legacy standalone `sysadmin_hub.py` GUI and `launch_sysadmin.bat` launcher are archived under `Archive\Pro_Edition_Deprecated\SysAdmin\`. PuTTY/Plink and VSCodium are **retired**. Launch **AI Primer Agent** (`..\AI_Primer_Agent.exe` or `..\AI_Primer_Agent.bat`) for the integrated GUI.

## Quick Start (PowerShell CLI Helpers)
- **Interactive PowerShell Connector:** `.\sysadmin_connect.ps1`
- **List open targets:** `.\sysadmin_connect.ps1 -List`
- **Disconnect all & purge temporary DPAPI credentials:** `.\sysadmin_connect.ps1 -DisconnectAll`

## Supported OS Types & Protocols
| OS Type | Default Protocol | Additional Protocols |
| :--- | :--- | :--- |
| **localhost** | `local` (direct local PowerShell / Bash) | — |
| **Windows** | `WinRM` (`Windows\connect_winrm.ps1`, `Windows\win-rm.ps1`, ports `5985`/`5986`, Kerberos SSO or DPAPI) | `OpenSSH (Native DPAPI)`, **`RDP :3389`** (`Windows\connect_rdp.ps1` / `mstsc.exe`) |
| **Linux** | `OpenSSH (Native DPAPI)` (`Linux\connect_linux_ssh.ps1`, built-in `ssh.exe` + `SSH_ASKPASS`) | `OpenSSH (Key-Based)` (`id_ed25519_ops`) |
| **macOS** | `OpenSSH (Native DPAPI)` (`MacOS\connect_macos_ssh.ps1`, built-in `ssh.exe` + `SSH_ASKPASS`) | `OpenSSH (Key-Based)` (`id_ed25519_ops`) |

## Unified Command Dispatcher (`bin\sysadmin-run.ps1`)
Each connected target receives a clean, **untruncated** collision-safe alias derived from its hostname (e.g., `srvdc01`, `pi-plex-media-server`, `mac-mini`):

```powershell
# List active targets (zero credentials exposed)
& 'C:\Development\AI\AI Agents\AI Primer Agent\SysAdmin\bin\sysadmin-run.ps1' -List

# Run PowerShell or Windows CLI on a Windows target
& 'C:\Development\AI\AI Agents\AI Primer Agent\SysAdmin\bin\sysadmin-run.ps1' -Target srvdc01 -Command 'Get-NetAdapter'
& 'C:\Development\AI\AI Agents\AI Primer Agent\SysAdmin\bin\sysadmin-run.ps1' -Target srvdc01 -Shell cmd -Command 'sc query w32time'

# Run Bash/Zsh diagnostics on Linux or macOS targets
& 'C:\Development\AI\AI Agents\AI Primer Agent\SysAdmin\bin\sysadmin-run.ps1' -Target deb42 -Command 'ip route && wg show'
```

## Security & Credential Isolation
- **Zero keys left on temporary client machines:** Temporary login passwords are encrypted locally with per-user **Windows DPAPI** under `%LOCALAPPDATA%\Temp\SysAdmin_SSH` and `%LOCALAPPDATA%\Temp\SysAdmin_WinRM` (outside `SysAdmin\`), never touch `%USERPROFILE%\.ssh\config` or target `~/.ssh/authorized_keys`, and are purged on `-Disconnect`.
- **1-Click Remote Command Approval & Cloud Guardrail:** `sysadmin-run.ps1` enforces interactive Approve/Deny confirmation (`SYSADMIN_GUI_APPROVAL=1`) and blocks credential-file dump commands whenever a Cloud LLM is active.
- **Universal Agent Skill:** Integrated automatically with `Skills\cross-os-target-admin\SKILL.md` across all **8 Project Types** in **AI Primer Agent**.

## Directory Layout
- `sysadmin_connect.ps1` — PowerShell interactive connector / list / disconnect runner.
- `bin/` — `sysadmin_backend.py`, `sysadmin_installer.py`, `sysadmin-run.ps1`, `ssh-dpapi.ps1`, `ssh-askpass.cmd`, `ssh-askpass.ps1`, `win-ssh.sh`, `launch_llm_silent.py`.
- `Windows/` — `connect_winrm.ps1`, `win-rm.ps1`, `connect_rdp.ps1` (`:3389`), `.clinerules`, `README.md`.
- `Linux/`, `MacOS/`, `Wordpress/` — OS/WordPress-specific connectors (`connect_linux_ssh.ps1`, `connect_macos_ssh.ps1`), `.clinerules`, and `README.md`.
- `Tasks/`, `Logs/`, `inventory.md` — Session task logs, sanitized logs, and managed SSH alias inventory.
