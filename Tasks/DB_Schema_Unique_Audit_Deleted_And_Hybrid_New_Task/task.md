# Task: DB Schema Integrity (`workspaces.title`, `UNIQUE` Keys, Audit Provenance, `status='Deleted'`), `Show/Hide Removed` & Unified Hybrid `'New Task'` Form

## 1. Goal / Symptom
1. Rename `workspaces.name` to `workspaces.title`, enforce SQLite `UNIQUE` keys on `projects.title`, `workspaces.title`, and `(tasks.project_id, tasks.title)`, keep `(updated_by, updated_from, updated_at)` as the final 3 columns on every table, and record `host | program | module:calling_function` in `updated_from` for diagnostics/profiling.
2. Rename Project Explorer `Show/Hide Hidden` to `Show/Hide Removed` and make `Delete Forever` mark `status = 'Deleted'` in SQLite (never shown in UI even when `Show Removed` is ON).
3. Unify Cline UI `'New Task'` and Project Explorer `'Task Details'` into a spacious, context-driven Hybrid `'New Task'` form that shows only relevant fields for `(Project Type, Task Type)` and lets the user verify/specify per-task Skills and Tools.
4. Cleanly rebuild live `Data\hub.db` under the new strict schema.

## 2. Changes Made
- `bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_db_targets.py`, `bin\hub_capabilities.py`:
  - Renamed `workspaces.name` -> `workspaces.title`, added `workspaces.status`, added case-insensitive `UNIQUE` constraints on `projects.title`, `workspaces.title`, and `(tasks.project_id, tasks.title)`, added `_ensure_schema_conformance()` enforcing trailing `(updated_by, updated_from, updated_at)` on all 6 tables, and added `ensure_unique_title_in_con()` for safe archived-deleted/sync collision handling.
  - Added `_resolve_audit_program_and_caller()` in `get_audit_context()` so `updated_from` records `<HOST> (<IP>) | <program> | <module>:<calling_function>`.
  - Changed `hard_delete_entity()` to mark records & cascaded children `status = 'Deleted', is_deleted = 1, deleted_at = <iso>`, blocked `restore_deleted_entity()` on `Deleted` rows, and excluded `status = 'Deleted'` from all UI queries.
- `bin\hub_playbook_ui.py`, `bin\hub_console_setup_ui.py`, `bin\dev_hub.py`:
  - Renamed `Show Hidden` / `Hide Hidden` -> `Show Removed` / `Hide Removed` and guarded tree rendering against `status == 'Deleted'`.
  - Built reusable `resolve_task_skills_and_tools()` and `TaskCapabilitiesSelector` panel; upgraded both `InlinePlaybookPanel` (Cline UI `'New Task'`) and Project Explorer `'Task Details'` into a spacious, context-driven Hybrid Task Form (2-column template fields, collapsible Brief Preview, `Application Area`/`UI Element` shown only for `Issue`/`Error Report`/`Enhancement Request`, `Task Mode` shown only for `Task`, and persisted/deployed per-task `selected_skills` & `selected_tools`).
- `Data\hub.db`: Backed up to `Data\hub.db.bak_20261231_114219` and rebuilt cleanly under the new schema with 5 active on-disk projects, 1 canonical `localhost` workspace, 3 configured LLMs, and 9 settings.
- `bin\test_dev_hub.py` & `bin\regression_cases.json`: Added full assertions in `TEST-03` & `TEST-12` plus permanent regression cases `reg_fix_db_schema_unique_audit_and_deleted_status` and `reg_fix_hybrid_new_task_and_show_removed` (**27/27** golden+learned cases).

## 3. Verification Results
- `Scripts\build_exe.ps1`: **15/15 Core Suite PASSED (0 failed)** (`TEST-02`: 27/27 PASS; `TEST-03` & `TEST-12` PASS; `TEST-14`: 68-test Regression Pack `0F`), rebuilt `AI_Primer_Agent.exe` (`17.02 MB`) + `AI_Primer_Agent.lnk`, both frozen smoke tests PASS.
- `Scripts\sync_to_github.ps1`: Synced cleanly to `C:\Development\GitHub\AI-Primer-Agent` with clean secret & size audit.
