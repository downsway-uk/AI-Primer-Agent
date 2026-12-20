# Task: Active Project Full Header, LLMs/Tasks Toggle & Per-Task Cline Sessions (`SPEC-55`)

- **Date:** 2026-12-19
- **Status:** Completed

## 1. Goal
1. Display full Project details (Name, Type, Root Folder, URL/Service, active Task) in the `Active Project` header bar and remove the duplicate `Project:` list row.
2. Add an `LLMs` / `Tasks` toggle (with optional `Show Closed` checkbox) to the panel below so users can switch between LLM Servers/Models and Project Tasks.
3. Store each Task's own Cline session history inside `<Task Folder>\cline_session\` so switching back to an existing Task automatically restores its own Cline session history.

## 2. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_db_v3.py` & `bin\hub_db.py`: Added additive `tasks.cline_session_id` column and `set_task_cline_session_id()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`: Added `TASK_CLINE_SESSION_DIRNAME`, `get_task_cline_session_info()`, `save_task_cline_session()`, `archive_task_cline_session()`, and `load_task_cline_session()` (with portable path rewriting into `Software\Cline\data\`).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Updated `Active Project` caption bar (full project details + `Show Closed` + `LLMs`/`Tasks` toggle + `Browse`), removed `Project:` list row, added `set_context_list_mode()`, `_render_context_tasks_strip()`, `_snapshot_active_task_cline_session()`, and `activate_task_in_cline()`, wired snapshot/archive hooks across turn completion, Task switching, `Send to Cline`, `New Cline Session`, project open/close, and app shutdown, and fixed `console_task_var` reset on project switch.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_github.py`, `bin\hub_projects.py`, `.gitignore`, `.clineignore`: Auto-excluded `**/cline_session/` from GitHub sync and code/Cline searches.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py` (`TEST-11`): Added end-to-end automated tests for full header details, `Project:` row removal, `LLMs`/`Tasks` toggle, `Show Closed` filtering, per-Task session save/hydrate/resume after deletion from Cline data, and GitHub exclusion.
- Living docs updated: `Specifications.md` (`SPEC-55`), `Project.md`, `README.md`, `Testing.md`, `.clinerules`, and mirrors under `Projects\AI Primer Agent\`.

## 3. Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)**; `TEST-14` 66-test silent Regression Pack: **53P/12NS/1NA/0F**.
