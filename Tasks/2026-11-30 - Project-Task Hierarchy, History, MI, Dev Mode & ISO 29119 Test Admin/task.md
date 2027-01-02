# Task: Project-Task Hierarchy, History, MI, Dev Mode & ISO 29119 Test Admin

- **Topic:** Python
- **Updated:** 2026-11-30T12:00:00

## 1. Goal
Implement Project->Task Console selectors + `New Task` button, parent-child Project hierarchy, Task property inheritance/override + test-link immutability locking, automatic ancestor schedule roll-up + warnings, SQLite history tables & High-Level MI views, Project/Task `Logs\` automatic sanitized error logging, Console `Developer Mode` + `Test Admin` tab, and lean ISO/IEC/IEEE 29148 / 42010 / 29119 / ISTQB gTAA / ISO 25010 Docs-as-Code alignment.

## 2. Changes Made
- `C:\Development\IDE_Tools\bin\hub_db.py`: Non-destructive schema migration (`parent_project_id`, `config_json`, `is_test_locked`, `warnings_json`, `inherit_parent_config`, `config_override_json`), `project_history`/`task_history`, `dev_recordings`, `test_cases`, `test_packs`, `test_pack_items`, `test_runs`, `test_run_results`, SQL views (`v_project_mi`, `v_entity_history`, `v_test_quality_mi`), cycle-checked parent linking, immutability lock enforcement, automatic ancestor target-date roll-up + warnings, and fixed `upsert_task` not to overwrite custom Project titles.
- `C:\Development\IDE_Tools\bin\hub_logger.py` & `C:\Development\IDE_Tools\bin\hub_projects.py`: Auto-create `<Project>\Logs\` and `<Task>\Logs\` and automatically mirror sanitized error events to both `<Task>\Logs\errors.jsonl` and `<Project>\Logs\errors.jsonl`.
- `C:\Development\IDE_Tools\bin\hub_testing.py`: 4-layer ISTQB gTAA + ISO/IEC/IEEE 29119-2/-3/-5 engine (draft from Developer Mode recordings, expected/dummy stub seeding for destructive steps, on-demand Project/Task/Form/Control pack runner, Markdown Test Completion Reports).
- `C:\Development\IDE_Tools\bin\hub_test_admin_ui.py` & `C:\Development\IDE_Tools\bin\dev_hub.py` & `C:\Development\IDE_Tools\bin\hub_backend.py`: Console `Project:`/`Task:` dropdowns, `New Task` button, `Developer Mode` toggle, renamed `Projects & Tasks` tab with hierarchy/inheritance/lock/History/High-Level MI dialogs, and Developer-Mode-only `Test Admin` tab.
- `C:\Development\IDE_Tools\Projects\Templates\<Topic>\{Project.md,Testing.md}` & `Projects\AI DevOps Agent\{Specifications.md,Testing.md}`: Lean ISO/IEC/IEEE 29148, 42010, 29119-3/-6 & ISO 25010 Docs-as-Code templates and living contracts.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`: Added `TEST-21` and `TEST-22` (22 tests total).

## 3. Verification Results
- `bin\test_dev_hub.py --tier all`: **22/22 PASS (0 failed)**
- `bin\test_dev_hub.py --tier all --offline-only`: **22/22 PASS (`TEST-06` skipped cleanly, 0 failed)**
