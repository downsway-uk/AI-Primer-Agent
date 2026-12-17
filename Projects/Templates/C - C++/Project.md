# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** C / C++ (CMake / MSVC / GCC / Clang)
- **Key Targets / Sources:** *(update as targets are added)*
- **Verify Command:** Build + `ctest`

## Context Restoration Prompt

You are assisting with a **C / C++** software project managed by **AI Primer Agent**.
Follow modern C++ RAII and memory-safety best practices, maintain reproducible CMake/compiler builds with warnings enabled, and verify all changes with automated tests before handoff.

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

Full specifications live in [`Specifications.md`](Specifications.md) (`SPEC-01`–`SPEC-06`), verified by [`Testing.md`](Testing.md) (`TEST-01`–`TEST-06`), with reusable Task Packs in [`task_packs.json`](task_packs.json).
- **Toolchain & Standard:** MSVC / GCC / Clang, C++17/20/23, CMake targets.
- **Verification:** Clean build, unit/sanitizer tests (`ctest`), and live `mcp-debugger` verification.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given clean C/C++ toolchain, When target builds & runs, Then zero compiler errors or crashes occur. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given any config/log/DB write, When sensitive values appear, Then secrets are redacted and excluded by `.clineignore`. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given persistent configs or build artifacts, When updated, Then writes are deterministic and clean builds reproduce reliably. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated tests, When executed, Then destructive steps use isolated sandboxes or `mocked_stub`. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release, When 3-tier tests run, Then 100% PASS is recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Enforce RAII, warnings-clean builds & ignored build output directories | Memory safety & clean repository searches | {{DATE}} |
| `ADR-002` | Isolate destructive test steps behind `mocked_stub` | Safe repeatable regression replay | {{DATE}} |
| `ADR-003` | Maintain living `Specifications.md`, `Testing.md`, `task_packs.json` | Portable AI context restoration | {{DATE}} |
