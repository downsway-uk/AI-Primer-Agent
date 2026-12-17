# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}` (keep code, `.venv\`, logs, and releases inside this folder)
- **Platform:** Python 3.x (prefer `.venv/` for build/dev tooling)
- **Key Entry Points:** *(update as modules are created)*
- **Verify / Test Command:** `python -m py_compile ...` + project test runner
- **Build Command:** *(optional — add if packaged)*

## Context Restoration Prompt

You are assisting with a **Python** software development and automation project managed by **AI Primer Agent**.
Follow clean Python 3 conventions, keep dependencies minimal and well-documented, maintain a repeatable 3-tier automated test suite (`unit`, `integration`, `system`), and validate all edits before handoff.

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
- **Runtime & Dependencies:** Python 3.x runtime, virtual environment / portable runtime, and required packages.
- **Functional Requirements:** CLI/GUI entry points, inputs, outputs, data stores, and error-handling rules.
- **Verification:** 3-tier automated test pyramid (`unit`, `integration`, `system`) and ISO 29119 release gates.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given clean Python environment, When primary workflow executes, Then expected output is produced with zero syntax/runtime errors. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given any config, log, task, or database write, When sensitive values appear, Then secrets are redacted and excluded by `.clineignore`. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given persistent project data or configs, When written, Then updates are atomic/validated and follow the project's chosen storage format. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated regression or Task Pack checks, When executed, Then destructive steps are sandboxed/stubbed and zero workspace mutations occur. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release, When the 3-tier test suite runs, Then 100% PASS (exit 0) is achieved and recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Keep credentials strictly in OS vault / ignored `.env` files; choose storage (flat files or DB) to fit the app | Zero plaintext secret exposure & right-sized persistence | {{DATE}} |
| `ADR-002` | Enforce non-destructive isolated sandboxes & ISTQB gTAA `mocked_stub` for destructive test steps | Repeatable automated verification with zero side effects | {{DATE}} |
| `ADR-003` | Maintain `Project.md` (`## Quick State`), `Specifications.md`, `Testing.md`, and `.clineignore`/`.gitignore`/`.ignore` | Fast low-token onboarding and clean codebase searches | {{DATE}} |
