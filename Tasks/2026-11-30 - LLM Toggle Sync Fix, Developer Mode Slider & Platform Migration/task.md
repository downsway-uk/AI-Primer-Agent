# Task: LLM Toggle Synchronization Fix, Developer Mode Slider Switch & Platform Field Migration

## 1. Goal / Symptom
1. Enabling a disabled LLM (e.g. LLM 1) from the Console tab flipped back to showing `"Disabled on LLMs tab"` ~1 second later on Console even though it remained Enabled on the LLMs tab.
2. Replace the `Developer Mode` checkbox on the Console tab with a pill slider switch with a bold `Developer Mode:` caption positioned immediately next to the read-only Platform text field.
3. Rename `Domain` / `Topic` to **`Platform`** across SQLite tables/views (`projects.platform`, `tasks.platform`, `v_project_mi.platform`), Python modules, templates, tests, and documentation (with automatic zero-data-loss SQLite migration for existing databases).

## 2. Findings / Root Cause
- `_probe_all_llm_slots()` was running the ~16-second `discover_active_llm_servers(..., scan_network=True)` inside the same background thread guarded by `_llm_probe_in_flight`. When the user toggled LLM 1 from Disabled -> Enabled while that startup probe was still in flight, `_probe_all_llm_slots()` returned early without probing the updated state, and moments later the stale startup probe posted `("llm_slots_probe", {1: ("gray", "Disabled on LLMs tab"), ...})` to the queue, overwriting LLM 1's status.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\dev_hub.py` — Decoupled slow LAN auto-discovery (`_scan_llm_servers_now(silent=True)`) from fast slot health probing (`_probe_all_llm_slots`), added monotonic generation counter (`_llm_probe_gen`) + `_llm_probe_pending` + live `enabled` guard in `llm_slots_probe`; added pure-Tkinter `ToggleSwitch` slider switch for bold **`Developer Mode:`** positioned next to read-only **`Platform:`** on Console `tbar`; migrated UI labels/dialogs/vars to `Platform`.
- `C:\Development\IDE_Tools\bin\hub_db.py` — Renamed `topic` column to `platform` in `projects`, `tasks`, `v_project_mi`, `get_project_test`, `LOCKED_PROJECT_FIELDS`, `LOCKED_TASK_FIELDS`, and CRUD helpers, and added automatic `_migrate_topic_to_platform()` (`ALTER TABLE ... RENAME COLUMN topic TO platform`) inside `init_db()`.
- `C:\Development\IDE_Tools\bin\hub_projects.py`, `bin\hub_backend.py`, `bin\hub_installer.py`, `bin\hub_test_admin_ui.py` — Renamed `TOPICS`/`TOPIC_TEMPLATE_DIRS`/`items_for_topic` to `PLATFORMS`/`PLATFORM_TEMPLATE_DIRS`/`items_for_platform` while preserving backward-compatible parsing of legacy `**Topic:**` / `"topic"` files on disk.
- `C:\Development\IDE_Tools\Projects\Templates\*\*`, `Projects\AI DevOps Agent\*`, `Projects\SysOps Remote Administration Suite\*`, `Specifications.md`, `bin\test_dev_hub.py` — Updated docs/templates/tests to `Platform`, added slider switch & top-bar ordering checks (`TEST-11`), stale probe race-condition regression test + legacy DB `topic` -> `platform` migration test (`TEST-25`).

## 4. Verification Results
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all --offline-only` -> **25/25 PASS (0 failed)**
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all` -> **25/25 PASS (0 failed)**
