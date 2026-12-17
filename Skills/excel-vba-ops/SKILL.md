---
name: excel-vba-ops
description: Excel VBA workbook development, refactoring, debugging, and Win32 API automation using portable ExcelCLI (vba-edit), src/ module exports, mandatory workbook backups, and 64-bit PtrSafe compatibility. Use when creating, editing, debugging, or modernizing Excel .xlsm/.xlsb/.xlam VBA modules, UserForms, formulas, or Office COM automation.
license: MIT
compatibility: Windows 10/11 with Microsoft Excel and portable ExcelCLI (vba-edit).
metadata:
  author: Ai Agent Assistant
  version: "1.0.0"
  domain: excel-vba
---

# Excel VBA Operations & Automation

Develop, export, refactor, and test Excel VBA projects cleanly while protecting binary workbooks from corruption and keeping source code diffable under `src/`.

## Mandatory Safety Rules
1. **Backup First:** Before importing or modifying macros in any `.xlsm` / `.xlsb` / `.xlam` workbook, create a timestamped backup in `Backups/` (e.g., via `scripts/backup_workbook.ps1` or `Copy-Item`).
2. **Never Edit Binaries Directly:** Keep exported `.bas`, `.cls`, and `.frm` text modules under `src/` and sync through `vba-edit` (`ExcelCLI`), honoring `vba-config.toml` if present (never overwrite user-edited `vba-config.toml`).
3. **Protect Binary Artifacts:** Keep `.frx`, `Backups/`, and `~$*.xls*` lock files excluded in `.clineignore`.
4. **Verify Excel Lock State:** Confirm the target workbook is closed (or saved) and no orphaned `EXCEL.EXE` process holds an exclusive file lock before running sync/import commands.

## Coding Standards for Excel VBA
- Always put `Option Explicit` at the top of every module, class, and UserForm.
- Use **64-bit safe Win32 declarations** everywhere:
  ```vba
  #If VBA7 Then
      Private Declare PtrSafe Function GetTickCount64 Lib "kernel32" () As LongLong
  #Else
      Private Declare Function GetTickCount Lib "kernel32" () As Long
  #End If
  ```
- Use `Long` (never `Integer`) for row counters and Excel indices (`Rows.Count` exceeds `32,767`).
- Qualify every `Range`, `Cells`, and `Rows` reference with an explicit `Worksheet` object (`ws.Cells(r, c)`), never relying on `ActiveSheet` or `Select`/`Activate`.
- Use structured error handling with guaranteed state restoration (`ScreenUpdating`, `Calculation`, `EnableEvents`):
  ```vba
  On Error GoTo CleanFail
  Dim prevCalc As XlCalculation: prevCalc = Application.Calculation
  Application.ScreenUpdating = False
  Application.EnableEvents = False
  Application.Calculation = xlCalculationManual
  ' ... work ...
  CleanExit:
      Application.Calculation = prevCalc
      Application.EnableEvents = True
      Application.ScreenUpdating = True
      Exit Sub
  CleanFail:
      MsgBox "Error " & Err.Number & ": " & Err.Description, vbExclamation
      Resume CleanExit
  ```
- Read/write bulk ranges via Variant 2D arrays (`arr = ws.Range(...).Value2`) instead of cell-by-cell loops for 10x-100x faster execution.

## Workflow with `vba-edit` (`ExcelCLI`)
1. Back up the workbook into `Backups/`.
2. Export current VBA modules (`vba-edit excel export ...`) into `src/`.
3. Inspect and edit `.bas`/`.cls` files cleanly with clear diffs.
4. Import updated modules (`vba-edit excel import ...`) and verify compilation (`Debug -> Compile VBAProject`) and target macro behavior on a test copy before touching production data.
