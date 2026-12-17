# Task: 2026-12-03 - DB Normalization and 3-Tab UI Consolidation

## 1. Goal / Requirements
1. Store canonical `Targets` (computers, connections, URLs, folders, databases, services) with zero duplication of targets or child targets, attached to parent Projects and selectable by child Tasks, Task Actions, Tests, and Test Actions.
2. Allow optional Testing (`test_cases`, `test_actions`, `test_action_results`) to be embedded as child records under Projects, Tasks, and Task Actions.
3. Optimize the SQLite schema (3NF, FK indexes, hierarchy triggers, derived views, safe migration backup) to eliminate redundancy and update/insertion/deletion anomalies.
4. Consolidate the UI into **3 main tabs** (`Console`, `Projects & Tasks`, `System Admin`), integrating `Database Navigator` / `Records Viewer/Editor` and `Testing` into `Projects & Tasks` with Category and dropdown filters (`Status`, `BRAG`, `Schedule`, `Platform`, `Target`), embedding the interactive Cline window inside `Console`, adding an independent Hide/Show toggle for `Active Workspace`, and adding inline `Disable`/`Remove` Target buttons in `Active Workspace`.

## 2. Changes Made
- **Normalized Schema & Targets/Tests Data Layer:**
  - Created `C:\Development\IDE_Tools\bin\hub_db_schema_v2.py`
  - Created `C:\Development\IDE_Tools\bin\hub_db_targets.py`
  - Updated `C:\Development\IDE_Tools\bin\hub_db.py`, `C:\Development\IDE_Tools\bin\hub_db_admin.py`, `C:\Development\IDE_Tools\bin\hub_testing.py`, `C:\Development\IDE_Tools\bin\hub_backend.py`
- **Inline Target Picker & Reusable Admin/Testing Panels:**
  - Updated `C:\Development\IDE_Tools\bin\hub_db_admin_form.py`, `C:\Development\IDE_Tools\bin\hub_db_admin_ui.py`, `C:\Development\IDE_Tools\bin\hub_test_admin_ui.py`
- **3-Tab UI, Unified Projects & Tasks & Embedded Cline Console:**
  - Created `C:\Development\IDE_Tools\bin\hub_embedded_cline.py`
  - Created `C:\Development\IDE_Tools\bin\hub_projects_ui.py`
  - Updated `C:\Development\IDE_Tools\bin\dev_hub.py`
- **Verification & Living Contracts:**
  - Updated `C:\Development\IDE_Tools\bin\test_dev_hub.py` (added `TEST-34`, updated 3-tab assertions)
  - Updated `C:\Development\IDE_Tools\Specifications.md` (`SPEC-33`), `C:\Development\IDE_Tools\Testing.md`, `C:\Development\IDE_Tools\README.md`, `C:\Development\IDE_Tools\.clinerules`

## 3. Verification Results
- `py_compile` across all 19 Python modules: **PASS (0 errors)**
- `bin\test_dev_hub.py --tier all --offline-only`: **34/34 PASS (0 failed)** (`PRAGMA integrity_check = ok`, 0 FK violations)
