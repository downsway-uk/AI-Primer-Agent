# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** PowerShell 5.1 / PowerShell 7 (`pwsh`)
- **Key Scripts / Modules:** *(update as scripts are added)*
- **Verify Command:** `[System.Management.Automation.Language.Parser]::ParseFile(...)` + Pester

## Context Restoration Prompt

You are assisting with a **PowerShell** automation, administration, or module development project managed by **AI Primer Agent**.
Write **clean, compact, and succinct** PowerShell 5.1 / PowerShell 7 (`pwsh`) code with explicit typed parameters, strict error handling, ASCII-safe UTF-8 (no BOM) files, zero hardcoded credentials, and AST syntax validation (`Parser::ParseFile`) + Pester verification before finishing.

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
- **Runtime & Compatibility:** Windows PowerShell 5.1 and/or PowerShell 7 (`pwsh`), required modules, and execution policy.
- **Functional Requirements:** Script entry points, parameters, pipeline behavior, idempotency, `-WhatIf` safety, and error handling.
- **Verification:** AST `Parser::ParseFile` check, `Pester` tests, and `PSScriptAnalyzer` checks.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given any `.ps1`/`.psm1` edit, When `Parser::ParseFile` runs, Then 0 parse errors occur and script remains clean, compact, and ASCII-safe. | `SPEC-01`, `SPEC-06` / `TEST-01` |
| `REQ-002` | Given credentials or API tokens, When scripts execute or log, Then secrets come from DPAPI/vault/env and zero plaintext secrets appear on disk. | `SPEC-02` / `TEST-02` |
| `REQ-003` | Given mutating automation, When run with `-WhatIf` or mocked stubs, Then intended actions report cleanly with zero unintended host mutations. | `SPEC-05`, `SPEC-06` / `TEST-03` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Enforce ASCII-safe UTF-8 (no BOM) & PS 5.1/7 compatibility | Prevents encoding/parser failures across Windows hosts | {{DATE}} |
| `ADR-002` | Enforce clean, compact, succinct functions with `Parser::ParseFile` + Pester gates | High maintainability and deterministic verification | {{DATE}} |
