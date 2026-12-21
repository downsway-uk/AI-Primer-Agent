# Task: Split Tasks into One-Off & Scheduled Groups with Clean Statuses

## 1) Goal / Symptom
Split Tasks into two simple groups — **Scheduled** (Hourly, Daily, Weekly, Monthly, On Startup) and **One-Off** — replace the `Blocked` status with `Failed`, add `Scheduled` status, keep Task Management simple, and group Scheduled Tasks in a separate `Scheduled Tasks` sub-group in the Project Explorer tree view.

## 2) Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_db_v3.py`: Added additive `schedule_type`, `schedule_cadence`, and `schedule_time` columns to `tasks` DDL and automatic `ALTER TABLE` migration.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_db.py`: Updated `upsert_task()`, `update_task_fields()`, and `export_work_item_for_cline()` to persist & export `schedule_type`, `schedule_cadence`, `schedule_time`, and handle `Failed` / `Scheduled` statuses cleanly.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py`:
  - Updated `WORK_ITEM_STATUSES` to `("Open", "Scheduled", "In Progress", "Failed", "Completed", "Closed")` (auto-mapping legacy `Blocked` → `Failed`).
  - Added a compact `Task Mode` (`One-Off` | `Scheduled`) row in `Task Details` revealing `Cadence` (`Hourly`, `Daily`, `Weekly`, `Monthly`, `On Startup`) + optional `At` time only when `Scheduled` is selected, with smart `Open` ↔ `Scheduled` status sync.
  - Updated `_insert_tasks_under()` to keep One-Off tasks directly under their parent and group Scheduled tasks under a dedicated `Scheduled Tasks (N)` tree sub-group (selecting it and clicking `+ Task` pre-sets `Task Mode = Scheduled`).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Round-tripped schedule fields in `_build_pro_setup_initial_state()` / `_pro_verify_task_cb()`, badged scheduled tasks `[Scheduled · <Cadence>]` in `Active Project -> Tasks`, and colored `Failed` red.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`: Updated `TEST-13` to verify `Failed` (no `Blocked`), `Scheduled` status, `One-Off` vs. `Scheduled` UI toggle, `Scheduled Tasks` tree sub-group, and SQLite persistence.
- `C:\Development\AI\AI Agents\AI Primer Agent\Specifications.md` (`SPEC-60`), `Testing.md`, and `Projects\AI Primer Agent\` mirrors.

## 3) Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)**; `TEST-14` silent Regression Pack `56P/10NS/0NA/0F`.
- `Scripts\build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` with `SMOKE_OK` and `SETUP_SMOKE_OK`.
- `Scripts\sync_to_github.ps1`: Clean sync to `C:\Development\GitHub\AI-Primer-Agent` (`Audit PASS`, 0 secrets, 0 files >50 MB).
