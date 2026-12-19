# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** Excel VBA (`src/` modules, `Backups/` snapshots, `vba-config.toml`)
- **Verify Command:** Backup workbook -> `excel-vba` import/export & compile check

## Context Restoration Prompt

You are assisting with an **Excel VBA** automation project managed by **AI Primer Agent**.
Use `excel-vba` (`vba-edit`) workflows cleanly, maintain workbook backups under `Backups/` before modifying macros, keep exported modules organized under `src/`, enforce `Option Explicit` and 64-bit `PtrSafe` declarations, and verify macro behavior cleanly.

<!-- HUB:FOLDERS:START -->
## Active Folders
1. **Project Folder:** `{{PROJECT_DIR}}`
<!-- HUB:FOLDERS:END -->

<!-- HUB:TARGETS:START -->
## Active Targets

| Slot | Alias | OS | Protocol | Host | Port | Working Folder |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| - | *(none)* | - | - | - | - | - |
<!-- HUB:TARGETS:END -->

## Specifications

Full reusable & project-specific specifications are maintained in [`Specifications.md`](Specifications.md) (`SPEC-01`–`SPEC-06`+), verified by [`Testing.md`](Testing.md) (`TEST-01`–`TEST-06`+), with starter reusable Task Packs in [`task_packs.json`](task_packs.json):
- **Workbook & Modules:** Target `.xlsm`/`.xlsb` workbook(s), exported modules in `src/`, `vba-config.toml`, and `Backups/` policy.
- **Functional Requirements:** Macro entry points, worksheet layouts, named ranges, formulas, and error handling.
- **Verification:** Backup confirmation, VBA compile check, and macro execution tests.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given backed-up workbook, When modules import and compile, Then macro produces expected outputs cleanly and restores Excel state. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given any VBA module, config, or log write, When audited, Then zero hardcoded passwords/keys appear and secrets stay excluded by `.clineignore`. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given workbook module exports/imports, When applied, Then `Backups/` snapshot exists and `vba-config.toml` remains intact. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated verification or Task Pack checks, When run, Then imports execute against an isolated backup copy without corrupting the master workbook. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release, When all 3 test tiers run, Then 100% PASS is achieved and recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Keep exported `.bas`/`.cls` modules under `src/` with `Option Explicit` & `PtrSafe` | Clean version control & 64-bit Excel compatibility | {{DATE}} |
| `ADR-002` | Require timestamped `Backups/` snapshot prior to any `excel-vba import` | Instant recovery from workbook corruption | {{DATE}} |
| `ADR-003` | Maintain reusable `Specifications.md`, `Testing.md`, and `task_packs.json` alongside `Project.md` | Repeatable VBA verification and portable AI context | {{DATE}} |
