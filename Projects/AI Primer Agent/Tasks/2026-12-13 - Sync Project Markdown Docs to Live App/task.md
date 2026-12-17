# Task: Sync Project Markdown Docs to Live Application

## 1. Goal / Symptom
Align all living project Markdown documents (`*.md`) across `C:\Development\IDE_Tools` with the current live **Ai Agent Assistant** codebase as the single source of truth. Previous docs still contained drift from earlier 2-tab / 3-tab / 5-tab Pro/Lite iterations (`Thonny\python.exe` root path instead of `Software\Thonny\python.exe`, `Project Setup`, separate `Enhancements` tab, `SPEC-01–SPEC-45` instead of `SPEC-01–SPEC-47`, misplaced `SPEC-46`/`SPEC-47` bullets, old `TEST-01`–`TEST-40` table, 22 vs 23 skills, and retired PuTTY/Plink/VSCodium/`sysops_hub.py` references).

## 2. Findings / Root Cause
- Audited the live codebase (`bin\dev_hub.py`, `bin\hub_console_setup_ui.py`, `bin\hub_enhancements_ui.py`, `bin\hub_db_v3.py`, `bin\hub_paths.py`, `bin\test_dev_hub.py`, `bin\hub_regression_runner.py`, `Data\hub.db`, `Skills\`, and `SysOps\`).
- Confirmed the live application is a single-edition, single-window **tabless** Core UI (`app.nb is None`), with `Project Explorer` + inline `Errors and Enhancements`, 6-table SQLite 3.7+ schema v4, all 10 bundled 3rd-party tools under `Software\` (with `LocalLLM\` at root), 23 Agent Skills (including universal `cross-os-target-admin`), 15-test Core gate (`TEST-01`–`TEST-15`) + 65-test silent Regression Pack, and `SPEC-01`–`SPEC-47`.

## 3. Changes Made
- `C:\Development\IDE_Tools\README.md` — Updated to single-window tabless Core UI, `Project Explorer` + inline `Errors and Enhancements`, `Active Project` + 30s zero-flicker polling, `Software\Thonny\python.exe`, `Software\` vs `LocalLLM\`, `SPEC-01`–`SPEC-47`, Gemini sanitizer/thought_signature/sticky routing, `Ctrl+C`/`Ctrl+V`, and dual-mirrored `cline_*.log`.
- `C:\Development\IDE_Tools\Project.md` — Removed legacy "two-edition" and 2-tab/`Project Setup` drift; updated `Context Restoration Prompt` and `Specifications` (`SPEC-01`–`SPEC-47`).
- `C:\Development\IDE_Tools\Projects\Ai Agent Assistant\Project.md` — Updated `HUB:META`, `Context Restoration Prompt`, `Core Modules`, `Specifications` (`SPEC-01`–`SPEC-47`), added `REQ-020`/`REQ-021` & `ADR-013`/`ADR-014`, and synced `HUB:LLM` to live `Data\hub.db`.
- `C:\Development\IDE_Tools\Specifications.md` & `C:\Development\IDE_Tools\Projects\Ai Agent Assistant\Specifications.md` — Updated Title, Section 1 (`1.1 Runtime Requirements`, `1.2 Portable File Layout`), fixed misplaced `SPEC-46` vs `SPEC-47` ordering, updated Section 4 (`Key Data & Configuration Paths`), and synced both copies identically.
- `C:\Development\IDE_Tools\Testing.md` & `C:\Development\IDE_Tools\Projects\Ai Agent Assistant\Testing.md` — Updated Title, `Software\Thonny\python.exe` commands, Section 2 (`TEST-01`–`TEST-15` Core Gate + 65-test Silent Regression Pack summary), Section 4 Manual Visual Smoke Checklist, and synced both copies identically.
- `C:\Development\IDE_Tools\Skills\MANIFEST.md` — Updated skill count 22 -> 23 (adding `cross-os-target-admin`), renamed `SysOps` -> `IT Services (formerly SysOps)`, updated bundle reference to `Ai_Agent_Assistant_Setup.exe` and `<APP_ROOT>\Cline\skills\`.
- `C:\Development\IDE_Tools\SysOps\README.md`, `SysOps\Windows\README.md`, `SysOps\Wordpress\README.md` — Removed retired PuTTY/Plink, VSCodium, Open WebUI, 10-char alias truncation, and archived `sysops_hub.py`/`launch_sysops.bat`; documented Core `IT Services` WinRM, Native OpenSSH DPAPI, and RDP `:3389` (`connect_rdp.ps1`).
- `C:\Development\IDE_Tools\Projects\SysOps Remote Administration Suite\{Project.md, Specifications.md, Testing.md}` — Updated platform to `IT Services`, removed retired PuTTY/Plink v2 & VSCodium & personal host/username entries, added RDP `:3389`, and updated verification references to `Software\Thonny\python.exe` and `TEST-01`/`TEST-02`/`TEST-07`/`TEST-08`.
- `C:\Development\IDE_Tools\Projects\Templates\IT Services\Testing.md` — Replaced stale `Computers` tab reference with `Project Explorer` / `Active Project`.

## 4. Verification Results
- Confirmed SHA-256 parity between root and `Projects\Ai Agent Assistant\` copies of `Specifications.md` and `Testing.md`.
- Verified `bin\test_dev_hub.py` unit, integration (`TEST-05`–`TEST-10`), and system (`TEST-11`–`TEST-13`, `TEST-15`) tests pass with 0 failures.
