# Task: Projects Templates, SQLite Testing Records & AI DevOps Agent Project

## 1. Goal / Symptom
Create `C:\Development\IDE_Tools\Projects\` with disk-backed Topic templates under `Projects\Templates\<Topic>\` (default `.clineignore`, `.clinerules`, `Project.md`, `Testing.md` per Topic), automatically seed those files and paired SQLite `projects` + `project_tests` records on every new Project, create the canonical **`Projects\AI DevOps Agent\`** project folder (rebranding "Hub" -> **AI DevOps Agent**), and bring all Specifications and Testing documentation fully up to date.

## 2. Changes Made
- `C:\Development\IDE_Tools\Projects\Templates\` *(created)*: Added tailored `.clineignore`, `.clinerules`, `Project.md`, and `Testing.md` templates for `SysOps`, `WordPress & Websites`, `Python`, `Excel VBA`, and `C# - VB.NET`.
- `C:\Development\IDE_Tools\bin\hub_projects.py`: Added `PROJECTS_ROOT`, `TEMPLATES_ROOT`, `TOPIC_TEMPLATE_DIRS`, `get_topic_template_dir()`, and disk-template seeding with placeholder substitution in `create_project()`.
- `C:\Development\IDE_Tools\bin\hub_db.py`: Added `project_tests` table, `upsert_project_test()`, `get_project_test()`, `record_project_test_run()`, and automatic `project_tests` seeding on `upsert_project()` / `sync_project_from_disk()`.
- `C:\Development\IDE_Tools\bin\hub_backend.py`: Exported template paths and `project_tests` helpers.
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Updated window title to **AI DevOps Agent**, defaulted `New Project` folder browse to `C:\Development\IDE_Tools\Projects\`, synced `Projects\AI DevOps Agent` on startup, and recorded `System Admin` test runs into SQLite `project_tests`.
- `C:\Development\IDE_Tools\Projects\AI DevOps Agent\` *(created)*: Populated up-to-date `.clineignore`, `.clinerules`, `Project.md`, `Specifications.md` (`SPEC-01`–`SPEC-19`), `Testing.md` (`TEST-01`–`TEST-20`), and `Tasks\`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`: Added `TEST-20` verifying all 5 Topic templates, placeholder seeding, SQLite `project_tests` creation/recording, and the `Projects\AI DevOps Agent\` project folder.

## 3. Verification Results
- All 3 tiers (`unit`, `integration`, `system`) + `--tier all` + `--offline-only`: **20/20 PASS (0 failed, exit 0)**.
