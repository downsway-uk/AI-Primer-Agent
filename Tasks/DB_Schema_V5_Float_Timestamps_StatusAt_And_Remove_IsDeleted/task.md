# DB Schema v5: Float `*_at` Timestamps, `status_at` Tracking & Removal of `is_deleted` / `deleted_at`

## 1. Goal
Implement three SQLite schema and lifecycle enhancements across all 6 Core DB tables:
1. Store all `*_at` datetime fields as sortable `REAL` (`float` Unix epoch seconds).
2. Add `status_at REAL` immediately after `status` on every status-bearing table (`projects`, `workspaces`, `tasks`, `enhancements`) and auto-populate/auto-update it whenever `status` is inserted or updated (preserving it on non-status edits).
3. Remove `is_deleted` and `deleted_at` from all tables; track removal/deletion via `status` (`'Removed'` / `'Deleted'`) with auto-updated `status_at`, ensuring `status = 'Deleted'` records are never shown in the UI.

## 2. Changes Made
- **`bin/models.py`:** Updated `AuditStamp.updated_at` and record `updated_at` fields to `float`; added `status_at: float` immediately after `status` on `ProjectRecord`, `WorkspaceRecord`, and `TaskRecord`; removed `is_deleted`; added `ItemStatus.REMOVED`.
- **`bin/storage.py`:**
  - Bumped `SCHEMA_VERSION` / `SCHEMA_V3_VERSION` to `"5"`.
  - Added `now_ts()`, `to_epoch_ts()`, `format_ts()`, and `_resolve_status_at()`.
  - Updated all 6 table DDLs (`projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements`): removed `is_deleted` and `deleted_at`; placed `status_at REAL NOT NULL DEFAULT 0.0` immediately after `status`; converted `status_at`, `updated_at`, `created_at` to `REAL NOT NULL DEFAULT 0.0` and nullable `closed_at`, `verified_at` to `REAL`.
  - Updated `_ensure_schema_conformance()` and `_normalize_table_timestamps()` for automatic lossless v4→v5 migration (promoting legacy `is_deleted = 1` rows to `status = 'Deleted'` + float `status_at` and converting all ISO `*_at` text timestamps to `REAL` float).
  - Updated `HubRepository` and all CRUD/lifecycle functions (`upsert_project`, `update_project_fields`, `upsert_task`, `update_task_fields`, `upsert_target_on_con`, `upsert_enhancement`, `close_enhancement`, `reopen_enhancement`, `soft_delete_entity`, `restore_deleted_entity`, `hard_delete_entity`, `list_deleted_entities`, `query_projects_and_tasks`, `list_targets`, `list_enhancements`, `export_enhancements_for_cline`).
- **`bin/app.py`, `bin/ui_views.py`, `bin/mcp.py`:** Replaced remaining `is_deleted` checks with status checks (`deleted`/`removed`) and formatted float timestamps via `format_ts()` for display.
- **`tests/test_storage.py`, `tests/test_dev_hub.py`, `tests/regression_cases.json`:** Added full schema v5 assertions (REAL `*_at` types, `status_at` position & auto-update/preserve behavior, absence of `is_deleted`/`deleted_at`, and lossless legacy v4→v5 migration).
- **Live `Data/hub.db`:** Migrated cleanly to schema v5 with all rows preserved.

## 3. Verification Results
- `ruff check`, `mypy`, `pytest` (`19/19`), `tests/test_dev_hub.py --offline-only` (`15/15`, including 27/27 golden+learned regression cases and 68-test Regression Pack `0F`), `Scripts/build_exe.ps1` (`AI_Primer_Agent.exe` + `SMOKE_OK` + `SETUP_SMOKE_OK`), and `Scripts/sync_to_github.ps1` all passed 100%.
