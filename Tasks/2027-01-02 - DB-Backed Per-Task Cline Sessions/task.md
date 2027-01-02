# Task: DB-Backed Per-Task Cline Sessions

- **Date:** 2027-01-02
- **Status:** Completed
- **Spec:** `SPEC-71`

## 1. Goal
Store each Task's Cline session directly inside SQLite (`Data\hub.db`) so switching between Tasks (or restarting the application) automatically saves the outgoing Task's session and restores the incoming Task's own Cline session into the Cline UI form.

## 2. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\storage.py`:
  - Added `cline_session_blob BLOB` right after `cline_session_id` on `tasks` (with automatic schema conformance migration keeping `(updated_by, updated_from, updated_at)` strictly last).
  - Added `_public_task_dict()` so task listings/JSON serializers expose `has_cline_session_blob: bool` without raw bytes.
  - Added `save_task_cline_session_blob()`, `load_task_cline_session_blob()`, and `clear_task_cline_session_blob()` (`zlib`-compressed JSON bundles).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\workspace.py`:
  - Exported DB blob helpers (`save_task_cline_session_blob_db`, `load_task_cline_session_blob_db`, `clear_task_cline_session_blob_db`).
  - Upgraded `save_task_cline_session()`, `load_task_cline_session()`, and `get_task_cline_session_info()` to use `tasks.cline_session_blob` as the primary store (with transparent legacy `<task_dir>\cline_session\` fallback + automatic DB backfill).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`:
  - Wired `_sync_cline_session()` to auto-snapshot active Task turns into SQLite (deduplicated by `stamp`).
  - Wired `_snapshot_active_task_cline_session()`, `activate_task_in_cline()`, `restore_cline_session_prefs()`, and `clear_console_history()` to save, hydrate, restore `_chat_turns` + `Verify Plan (LLM *)`, and clear `tasks.cline_session_blob`.
- `C:\Development\AI\AI Agents\AI Primer Agent\Tests\test_storage.py`, `Tests\test_dev_hub.py`, `Specifications.md` (`SPEC-71`), `Project.md`, `Testing.md`, `README.md`.

## 3. Verification Results
- `Scripts\build_exe.ps1`: `ruff`, `mypy`, `pytest` (20/20 passed), `tests\test_dev_hub.py --offline-only` (**15/15 PASSED, 0 failed** + 68-test silent Regression Pack), rebuilt `AI_Primer_Agent.exe`, and passed both frozen smoke tests (`SMOKE_OK` and `SETUP_SMOKE_OK`).
- Verified live `Data\hub.db` `tasks` table migrated cleanly with `cline_session_blob` directly after `cline_session_id` and trailing `AUDIT_TAIL_COLS` intact.
- Synced `C:\Development\GitHub\AI-Primer-Agent` via `Scripts\sync_to_github.ps1`.
