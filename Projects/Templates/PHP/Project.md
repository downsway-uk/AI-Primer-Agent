# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** PHP 8.x
- **Key Entry Points:** *(update as routes/modules are added)*
- **Verify Command:** `php -l` + PHPUnit / Xdebug `:9003`

## Context Restoration Prompt

You are assisting with a **PHP** application development project managed by **AI Primer Agent**.
Follow modern PHP 8.x standards (`declare(strict_types=1);`), prepared PDO queries, strict escaping, Composer hygiene, and Xdebug/PHPUnit verification.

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
- **Runtime & Stack:** PHP 8.x (XAMPP / Apache / PHP-FPM), Composer dependencies, and database driver.
- **Verification:** `php -l`, PHPUnit / Xdebug `:9003` verification, and OWASP security hygiene.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given PHP 8.x environment, When primary script/endpoint executes, Then zero syntax/runtime errors occur. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given any config/log/DB write, When sensitive values appear, Then secrets are redacted and excluded by `.clineignore`. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Given persistent application data, When written, Then queries are parameterized and schema/config rules hold. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated tests, When executed, Then destructive steps use isolated sandboxes or `mocked_stub`. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release, When 3-tier tests run, Then 100% PASS is recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Keep secrets in ignored `.env` / OS vault; enforce `declare(strict_types=1);` | Zero plaintext secrets & type safety | {{DATE}} |
| `ADR-002` | Isolate destructive test steps behind `mocked_stub` | Safe repeatable regression replay | {{DATE}} |
| `ADR-003` | Maintain living `Specifications.md`, `Testing.md`, `task_packs.json` | Portable AI context restoration | {{DATE}} |
