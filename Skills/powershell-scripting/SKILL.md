---
name: powershell-scripting
description: Default Windows host/target scripting skill for writing clean, compact, succinct PowerShell 5.1 and PowerShell 7 (pwsh) scripts, modules, remoting commands, and Pester tests with strict AST syntax validation.
license: MIT
---

# PowerShell Scripting (Default Windows Host & Target Skill)

Use **PowerShell** (`powershell.exe` 5.1 or `pwsh` 7+) as the default scripting tool for all **Windows** hosts and targets.

## 1. Coding Standards (Clean, Compact & Succinct)
- Keep every script **clean, compact, and succinct** — prefer built-in cmdlets, pipeline composition, and small single-purpose functions over verbose boilerplate.
- **ASCII-Safe for PS 5.1 Compatibility:** Avoid smart quotes, em-dashes, and non-ASCII symbols in `.ps1`/`.psm1` files; save files as **UTF-8 without BOM**.
- **Explicit Parameters & Strict Error Handling:** Use `[CmdletBinding()]`, typed `param(...)` blocks, `$ErrorActionPreference = 'Stop'`, and focused `try`/`catch`/`finally` blocks.
- **Safe Native Executable Quoting:** Never splat empty string arguments (`""`) to native binaries in Windows PowerShell 5.1; use `Start-Process` with a single explicit `-ArgumentList` string or properly quoted arguments.
- **Paths & Destructive Operations:** Always pass `-LiteralPath` when paths may contain brackets/spaces, support `-WhatIf` / `ShouldProcess` for mutating tools, and truncate large diagnostic outputs (`Select-Object -First 40`).

## 2. Common Windows Operations (Read-Only First)
- **System & Services:** `Get-CimInstance Win32_OperatingSystem`, `Get-Service`, `Get-Process`, `Get-ScheduledTask`.
- **Event & App Logs:** `Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2,3} -MaxEvents 40`, `Get-Content -LiteralPath <log> -Tail 80`.
- **Networking & Firewall:** `Get-NetIPConfiguration`, `Get-NetTCPConnection -State Listen`, `Resolve-DnsName`, `Get-NetFirewallProfile`.
- **Remoting (Zero-Key DPAPI):** Use `SysAdmin\bin\sysadmin-run.ps1 -Target <alias> -Command "<ps>"` or `SysAdmin\Windows\connect_winrm.ps1` / `win-rm.ps1`; never store plaintext credentials in scripts or logs.

## 3. Mandatory Verification Gate
- **AST Syntax Check (Required after every `.ps1`/`.psm1` edit):**
  ```powershell
  $tokens = $null; $errs = $null
  [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errs) | Out-Null
  if ($errs.Count -gt 0) { $errs | Format-Table Extent, Message; exit 1 }
  ```
- **Testing & Linting:** Run `Invoke-Pester` (when Pester tests exist) and `Invoke-ScriptAnalyzer` (when installed) before declaring completion.
