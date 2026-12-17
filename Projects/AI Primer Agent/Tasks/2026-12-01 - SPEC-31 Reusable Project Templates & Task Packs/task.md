# Task: SPEC-31 Reusable Project Templates (Requirements, Specifications, Testing & Task Packs)

- **Date:** 2026-12-01
- **Project:** AI DevOps Agent (`C:\Development\IDE_Tools\Projects\AI DevOps Agent`)
- **Platform:** Python
- **Status:** Completed (Blue)

## 1. Goal
Review Requirements (`REQ-xxx`), Specifications (`SPEC-xx`), Testing (`TEST-xx`), and reusable Task Packs, and update `Projects\Templates\` + project seeding so future Projects across all 5 Platforms inherit reusable living documentation, governance standards, and executable Task/Test Packs automatically.

## 2. Changes Made
- Created shared `C:\Development\IDE_Tools\Projects\Templates\_Common\`:
  - `Specifications.md` (`SPEC-01`–`SPEC-05`), `Requirements_Guide.md` (ISO 29148/42010), `Testing.md` (`TEST-01`–`TEST-06`, non-destructive policy, auto-verification, ISO 29119/25010 gates), `task_packs.json` (`TP-COMMON-01`..`TP-COMMON-06`), and `task_template.md`.
- Upgraded all 5 Platform template folders (`Python`, `SysOps`, `WordPress & Websites`, `Excel VBA`, `C# - VB.NET`) under `C:\Development\IDE_Tools\Projects\Templates\` to ship all 6 reusable files:
  - Added `Specifications.md` (`SPEC-01`–`SPEC-06`) and `task_packs.json` (`TP-PY-*`, `TP-OPS-*`, `TP-WP-*`, `TP-VBA-*`, `TP-NET-*`).
  - Upgraded `Project.md` (`REQ-001`–`REQ-005`, `ADR-001`–`ADR-003`, links to `Specifications.md` / `Testing.md` / `task_packs.json`), `Testing.md` (`TEST-01`–`TEST-06`, non-destructive policy, auto-verification, ISO 29119 gates), and `.clinerules`.
- Upgraded `C:\Development\IDE_Tools\bin\hub_projects.py`, `hub_testing.py`, and `hub_backend.py`:
  - `create_project()` now non-destructively seeds all 6 files with placeholder substitution and merges `_Common\task_packs.json` + `<Platform>\task_packs.json` into `<Project>\task_packs.json`.
  - Added `load_reusable_task_packs()`, `create_task_from_pack()` (instantiates `task.md`, `task.json`, SQLite `tasks`, and planned `task_actions`), and `seed_project_test_packs_from_templates()` (materializes project-scoped SQLite `test_cases` & `test_packs`).
- Added `TEST-33` (`C:\Development\IDE_Tools\bin\test_dev_hub.py`) and updated `Specifications.md` (`SPEC-31`), `Testing.md` (`TEST-33`), and `Projects\AI DevOps Agent\Project.md` (`REQ-010`).

## 3. Verification Results
- `test_dev_hub.py --tier all --offline-only`: **33/33 PASS (0 failed, exit 0)**.
