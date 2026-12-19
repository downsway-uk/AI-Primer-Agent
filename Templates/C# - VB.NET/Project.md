# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** C# / VB.NET (.NET SDK)
- **Solution / Projects:** *(update with `.sln` / `.csproj` paths)*
- **Verify Command:** `dotnet build` && `dotnet test`

## Context Restoration Prompt

You are assisting with a **C# / VB.NET (.NET)** application project managed by **AI Primer Agent**.
Follow the solution/project structure, target the configured .NET SDK cleanly, keep build and test steps repeatable via `dotnet` CLI, and validate compilation and unit/integration tests after every change.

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
- **Target Framework:** .NET SDK / runtime version, solution (`.sln`) and project (`.csproj` / `.vbproj`) layout.
- **Functional Requirements:** Features, public interfaces, data contracts, and error handling.
- **Verification:** `dotnet build` and `dotnet test` acceptance criteria.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given clean restore, When `dotnet build` & `dotnet test` run, Then all unit and integration suites pass with zero errors/new warnings. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given solution config & logs, When audited, Then secrets stay in `dotnet user-secrets`/DPAPI/env vars and zero credentials appear in repo files. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given persistent application state or config, When updated, Then writes follow the project's chosen storage contract cleanly. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated integration or Task Pack checks, When executed, Then isolated fixtures/stubs prevent live side effects. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release, When the full 3-tier `dotnet test` suite runs, Then 100% PASS (exit 0) is achieved and recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Separate domain logic from UI/infrastructure adapters for deterministic testing | Supports ISTQB gTAA stubbing & fast unit suites | {{DATE}} |
| `ADR-002` | Keep secrets in `dotnet user-secrets` / Windows DPAPI and exclude sensitive globs via `.clineignore` | Zero plaintext connection strings or keys in source control | {{DATE}} |
| `ADR-003` | Maintain reusable `Specifications.md`, `Testing.md`, and `task_packs.json` alongside `Project.md` | Standardized .NET quality gates and portable context restoration | {{DATE}} |
