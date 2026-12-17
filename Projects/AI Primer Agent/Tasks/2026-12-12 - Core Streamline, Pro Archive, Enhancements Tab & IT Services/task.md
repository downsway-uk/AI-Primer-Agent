# Task: Core Streamline, Pro Code Archive, Enhancements Tab & IT Services (SSH/WinRM/RDP)

- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools`)
- **Project Type:** Python
- **Date:** 2026-12-12
- **Spec / Test:** `SPEC-45` / `TEST-01`–`TEST-15` (15/15 PASS) + 65-test silent Regression Pack (`63P/1NS/1NA/0F`)

## 1. Goal / Symptom
1. Conduct a thorough code review and archive all unused Pro functionality (modules, hidden tabs, unused DB tables, legacy files) into an Archive folder for future reference.
2. Add an **`Enhancements`** tab with a list layout, easy Application Area & UI Element dropdowns, automatic `Date Created` & `Date Closed`, `Error Report` / `Enhancement Request` type, `High`/`Medium`/`Low` priority, `Closed` status toggle, and an **`Export for Cline`** workflow that enables Cline to ingest outstanding items for fixing/implementation and update the regression test packs.
3. Rename **`SysOps`** -> **`IT Services`** and confirm/complete embedded core IT Services functionality (logs, diagnosing/fixing system & WordPress/app errors, configuring/installing software/services on localhost and remote machines over SSH, WinRM, and RDP).

## 2. Findings / Root Cause
- 14 Python modules in `bin\` + ~2,200 lines inside `bin\dev_hub.py` + 4 tables in `Data\hub.db` (`users`, `task_actions`, `tests`, `test_runs`) belonged exclusively to the hidden Pro tabs (`Projects, Tasks & Testing` and `System Administration`).
- Core IT Services for localhost, SSH, WinRM, and WordPress were already embedded, while **RDP (`:3389`)** had two small gaps (`rdp` missing from `TARGET_PROTOCOLS` / Workspace dropdowns and RDP diagnostic workflow missing from `cross-os-target-admin\SKILL.md` + `connect_rdp.ps1`).

## 3. Changes Made
- **Archived to `C:\Development\IDE_Tools\Archive\Pro_Edition_Deprecated\`** (with `README_ARCHIVE.md` + `Data\hub_v3_backup.db` + pre-cleanup snapshots): 14 Pro modules (`hub_db_schema_v2.py`, `hub_auth.py`, `hub_user_mgmt_ui.py`, `hub_db_admin*.py`, `hub_projects_ui.py`, `hub_test_admin_ui.py`, `hub_testing.py`, `hub_inline_panels.py`, `hub_targets_ui.py`, `hub_project_bundle.py`, `hub_db_actions.py`, `hub_portable_llm_ui.py`), `SysOps\sysops_hub.py`, `SysOps\launch_sysops.bat`, and 5 legacy root files.
- **`C:\Development\IDE_Tools\bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_db_targets.py`:** Slimmed to 6 clean Core tables (`projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements`), added `rdp` protocol, auto-migrated `SysOps` -> `IT Services`, and added `enhancements` CRUD + `export_enhancements_for_cline()`.
- **`C:\Development\IDE_Tools\bin\hub_enhancements_ui.py` & `bin\dev_hub.py`:** Built the new **`Enhancements`** tab (Tab 2 alongside `Console (Cline)`) and stripped ~2,200 lines of unused Pro tabs/widgets from `dev_hub.py`.
- **`C:\Development\IDE_Tools\SysOps\Windows\connect_rdp.ps1`, `Skills\cross-os-target-admin\SKILL.md`, `Cline\skills\cross-os-target-admin\SKILL.md`, `Projects\Templates\IT Services\` & `bin\hub_*.py`:** Renamed `'SysOps'` -> `'IT Services'` (with `normalize_project_type()` backward compatibility) and completed RDP `:3389` + SSH + WinRM + WordPress IT Services support.
- **`C:\Development\IDE_Tools\bin\test_dev_hub.py`, `bin\hub_regression_runner.py`, `build_exe.ps1`, `build_full_bundle.ps1`:** Updated Core test suite, 65-test silent regression pack, and paired release build scripts.

## 4. Verification Results
- `Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** including **65-test silent Regression Pack (`62P/2NS/1NA/0F`)** and CLI `--smoke-test` (`SMOKE_OK tabs=2`).
- **Follow-up Updates (`Enhancements` Parent Context & `Project Setup` Recoverable Soft-Delete):**
  - Attached Error Reports & Enhancement Requests to cascading parent **Project**, **Workspace**, and optional **Task** dropdowns (`bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_enhancements_ui.py`), surfaced in Treeview and Cline export queue.
  - Upgraded `Project Setup` Treeview aesthetics (`ProjectSetup.Treeview`, `rowheight=26`, hierarchy icons, bold branches, `#dbeafe` selection, dual scrollbars), enabled **`Remove`** for every branch & leaf (`project`, `workspace`, `task`, `service`, `folder`) with `"Do you really want to remove ...?"` confirmation warning, implemented recoverable soft-delete (`is_deleted=1, deleted_at` + persisted hidden leaves), and added **`Show Hidden (N)`** + **`Restore`** (`bin\hub_console_setup_ui.py`, `bin\dev_hub.py`, `bin\hub_db.py`, `bin\hub_db_targets.py`).
- Paired release build (`build_exe.ps1`) and live `.exe` launch + graceful close verified cleanly.
