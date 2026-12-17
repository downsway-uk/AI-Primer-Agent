# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** IT Services (PowerShell on Windows; Bash on macOS/Linux)
- **Remote Runner:** `SysAdmin\bin\sysadmin-run.ps1 -Target <alias> -Command "<cmd>"`
- **Verify / Test Command:** Read-only diagnostic checks & syntax verification

## Context Restoration Prompt

You are assisting with an **IT Services** diagnostics, administration, and repair project managed by **AI Primer Agent**.
Follow read-only-first diagnostics across all active targets and folders, summarize root cause, exact repair steps, and rollback commands before any mutating action, never expose credentials, and keep remote output truncated at the source.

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
- **Scope:** Target hosts, services, scheduled tasks, and network paths covered by this project.
- **Safety & Rollback:** Read-only diagnostics first; document exact repair & rollback commands prior to changes.
- **Verification:** Commands and expected outputs confirming healthy post-fix state.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given reachable target, When read-only baseline runs, Then health status is captured with rollback documented. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given temporary remote credentials or diagnostic logs, When disconnected or written, Then credentials purge via DPAPI and zero secrets appear in docs/logs. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given any configuration or script update, When applied, Then pre-change backup and rollback commands are documented. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated verification or Task Pack checks, When executed, Then destructive remote commands are mocked via ISTQB gTAA `mocked_stub` with zero host mutations. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a completed repair or script update, When verification gates run, Then 100% PASS (exit 0) is achieved and recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Use zero-key temporary DPAPI credentials (`ssh-dpapi`/`win-rm`) & sanitized `Logs/` | Zero keys on client hosts; zero secret leakage | {{DATE}} |
| `ADR-002` | Enforce read-only-first two-phase repair with explicit rollback commands & `mocked_stub` test replay | Eliminates accidental production mutations | {{DATE}} |
| `ADR-003` | Maintain reusable `Specifications.md`, `Testing.md`, and `task_packs.json` alongside `Project.md` | Standardized IT Services governance and portable context restoration | {{DATE}} |
