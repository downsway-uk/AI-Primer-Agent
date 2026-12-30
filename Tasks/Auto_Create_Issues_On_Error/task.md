# Task: Auto-Create Issues on Errors / Failed Tasks with SysAdmin Aggregation

## 1. Goal
Automatically create a new `Issue` under the parent Project's `Tasks\` folder (using the Task template) whenever an error or failed task is detected, log the event to `Logs\cline_*.log`, clearly identify the triggering Project and Task, and make all issues across all projects visible to System Administrators when they run `AI_Primer_Agent.exe` from its install folder.

## 2. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`:
  - Added `record_auto_issue()` & `_render_auto_issue_md()` creating Task-template `task.md` + `task.json` + `Logs\` under `<ParentProject>\Tasks\YYYY-MM-DD - Issue - <Slug>\` with explicit Triggering Project & Triggering Task context, secret redaction, active DB persistence (`item_type="Issue"`), mirroring to `<EXE_ROOT>\Data\hub.db`, and `[EVENT]` logging (`action="auto_issue_created"`) into project, issue, and install-root `Logs\cline_*.log`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added deduplicated, re-entrancy-safe `_auto_record_issue()` and `report_callback_exception()`.
  - Hooked error & failed-task detection across `_pro_verify_task_cb` (`status == "Failed"`), `chat_err`, `simple_chat_done`, `auto_route_exchange`, `portable_llm_startup`, and `local_llm_toggle_done`.
  - Updated Project Explorer loader (`_open_console_setup_panel`) to aggregate all `Issue` records across every project in `Data\hub.db` when running `AI_Primer_Agent.exe` from its install folder.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py`:
  - Added `"Issue"` to `WORK_ITEM_TYPES` with red `!` badge icon, `Issue:` prefix, `Issue Details` header, and default `High` priority.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added full automated verification in `TEST-11` and updated living docs.

## 3. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen smoke tests) and `Scripts\sync_to_github.ps1`.
