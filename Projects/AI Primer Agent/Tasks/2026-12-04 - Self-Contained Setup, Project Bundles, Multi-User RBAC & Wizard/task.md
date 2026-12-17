# Task: Self-Contained Setup, Project Bundles, Multi-User RBAC & 3-Step Wizard

- **Date:** 2026-12-04
- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools\Projects\Ai Agent Assistant`)
- **Platform:** Python
- **Status:** Completed

## 1. Goal
1. Rename `Ai_Agent_Assistant_Suite.exe` -> `Ai_Agent_Assistant_Setup.exe` and make every extracted setup folder 100% self-contained (`<InstallDir>\Data\hub.db` empty of projects/tasks, populated lookups/cloud catalog, auto-detected `localhost (127.0.0.1)` OS).
2. Export all Project artifacts into checksummed `.hub_project_bundle.json`, verify integrity on reload, and detect Moved vs. Copied projects without accidental overwrites or duplicates.
3. Add standards-aligned Multi-User RBAC (`users`, `user_groups`, `project_access`, `task_access`), default `Multi-User: OFF` slider switch, seeded `Administrator` account, inline Login panel, and `System Administration -> User Management` sub-tab.
4. Provide a user-friendly 3-step inline `Project & Target Setup Wizard` for regular users while retaining record-level DB/Target forms for System Administrators.

## 2. Changes Made
- `bin\hub_paths.py`, `bin\hub_vault.py`, `bin\hub_db.py`, `bin\hub_db_targets.py`: Self-contained `Data\hub.db` / `Data\vault.dpapi`, `project_uuid`, `detect_host_os_label()`, auto-seeded `localhost (127.0.0.1)` target, and active Multi-User audit stamping.
- `bin\hub_auth.py`, `bin\hub_user_mgmt_ui.py`: SCIM 2.0 / NIST RBAC / OWASP `scrypt` authentication, lockout, last-Admin protection, inline Login panel & `User Management` sub-tab.
- `bin\hub_project_bundle.py`: Atomic secret-free `.hub_project_bundle.json` export with SHA-256 integrity verification, tamper rejection, and Move-vs-Copy import (`merge`/`move`/`copy`).
- `bin\hub_project_wizard_ui.py`: 3-step inline `InlineProjectTargetWizard` (Project Basics -> Platform-Adaptive Target Details -> Folders & Review).
- `bin\hub_backend.py`, `bin\dev_hub.py`, `build_exe.ps1`, `build_full_bundle.ps1`: Full wiring, `Ai_Agent_Assistant_Setup.exe` packaging with verified empty `Data\hub.db`, `Projects\Templates\`, and `Cline\hub_web_search.py`.
- `bin\hub_regression_runner.py`, `bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`, `.clinerules`: Added `REG-CORE-06`, `REG-PROJ-06` (61-test silent pack), `SPEC-39`, and `TEST-39`.

## 3. Verification Results
- Verified below via full 3-tier suite (`TEST-01`–`TEST-39`), PowerShell 5.1 AST/ASCII checks, and fresh paired `Releases\` build (`Ai_Agent_Assistant.exe` + `Ai_Agent_Assistant_Setup.exe`).
