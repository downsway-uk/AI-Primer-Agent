# IT Services - Windows Targets

Template workspace for remote diagnostics, administration, and repair of Windows 10/11 and Windows Server targets over **WinRM** (default), **RDP (`:3389`)**, or native **OpenSSH + PowerShell**.

## Connectors
- **WinRM (Default):** `connect_winrm.ps1` & `win-rm.ps1` (ports `5985`/`5986`, Kerberos SSO `-UseCurrentUser` or temporary per-user DPAPI credentials, `-Disconnect` purge).
- **RDP (`:3389`):** `connect_rdp.ps1` (TCP `:3389` probe, `TermService` / NLA diagnostics, and `mstsc.exe` launch).
- **OpenSSH (Optional):** Native `ssh.exe` + `..\bin\ssh-dpapi.ps1` (or `..\bin\win-ssh.sh` from Git Bash).

## Target Quick Reference (On Windows Target)
- Enable WinRM : `Enable-PSRemoting -Force` (elevated PowerShell)
- Turn SSH ON  : `Start-Service sshd` (elevated PowerShell)
- Turn SSH OFF : `Stop-Service sshd`
- Admin keys   : `C:\ProgramData\ssh\administrators_authorized_keys` (ACLs restricted to `SYSTEM` and `Administrators`)

## Running PowerShell Safely from Git Bash

    ../bin/win-ssh.sh <host_alias> 'Get-Service sshd | Select-Object Name, Status, StartType'