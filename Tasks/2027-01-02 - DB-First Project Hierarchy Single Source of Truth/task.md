# Task: DB-First Project Hierarchy Single Source of Truth

- **Date:** 2027-01-02
- **Status:** Completed
- **Spec:** `SPEC-70`

## 1. Goal / Observation
Items displayed in the Project Explorer `Project Hierarchy` tree (notably Workspace `Connection:` entries and Project/Task `Folder:` entries) were previously synthesized in memory or persisted only in JSON/Markdown sidecars (`metadata_json["connections"]`, `Project.md`, `task.json`) rather than as real relational rows in `Data\hub.db`.

## 2. Root Cause
- `ensure_default_localhost_workspace()` seeded `localhost` (`target_type='computer'`) without its starter local shell `connection` row.
- `SharedConsoleSetupForm` synthesized default connections in memory and wrote duplicate `metadata_json["connections"]` on save; `soft_delete_entity()` / `restore_deleted_entity()` / `hard_delete_entity()` did not handle `entity_type='connection'`.
- Project extra folders and Task attached folders were not persisted as `workspaces(target_type='folder')` rows.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\models.py`: Added `"connection"` to `EntityKind`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\storage.py`:
  - Added `_default_local_shell_connection()` and `_migrate_legacy_metadata_connections()`, and updated `ensure_default_localhost_workspace()` to seed the starter local shell `connection` row under `localhost` (only when `localhost` has zero connection rows across all statuses) and promote/strip legacy `metadata_json["connections"]`.
  - Added `"connection"` support to `soft_delete_entity()`, `restore_deleted_entity()`, and `hard_delete_entity()`.
  - Added `project_id` parameter passthrough to `upsert_child_service()` and `upsert_child_folder()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\ui_views.py`:
  - Added `on_persist_connection` callback to `SharedConsoleSetupForm` so added and auto-detected Connections persist immediately to SQLite, and trusted explicit DB connection lists without re-synthesizing ghost entries.
  - Removed inline `Remove` buttons on Workspace `Connections:` and `Services:` lists (`_render_connections_list`, `_render_services_list`), removed `_remove_connection` / `_remove_service`, and restricted the Project Hierarchy `Remove` button strictly to `Closed` or `Completed` Tasks/Issues (`_can_remove_selected_node()`).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`:
  - Updated `_build_pro_setup_initial_state()` to resolve project-scoped workspaces first, read Connections strictly from `workspaces(target_type='connection')`, filter child services by project scope, and load/sync Project & Task folders from `workspaces(target_type='folder')`.
  - Updated `_pro_verify_workspace_cb()`, `_pro_verify_project_cb()`, `_pro_verify_task_cb()`, `_on_setup_persist_connection()`, `_on_setup_soft_delete()`, `_on_setup_restore_deleted()`, and `_on_setup_permanent_delete()` to keep `Data\hub.db` as the single source of truth with zero `metadata_json["connections"]` duplication.
- `C:\Development\AI\AI Agents\AI Primer Agent\Tests\test_storage.py`, `Tests\test_dev_hub.py`, `Specifications.md` (`SPEC-70`), `Project.md`, `Testing.md`, `README.md`.

## 4. Verification Results
- `Scripts\build_exe.ps1`: `ruff`, `mypy`, `pytest` (19/19 passed), `tests\test_dev_hub.py --offline-only` (**15/15 PASSED, 0 failed**, including 68-test silent Regression Pack), rebuilt `AI_Primer_Agent.exe` (`22.1 MB`), and passed both frozen smoke tests (`SMOKE_OK` and `SETUP_SMOKE_OK`).
- Verified live `Data\hub.db` `workspaces` now contains the seeded `Local Shell (PowerShell)` `connection` row (`parent_workspace_id=1`).
- Synced clean GitHub folder `C:\Development\GitHub\AI-Primer-Agent` via `Scripts\sync_to_github.ps1`.
