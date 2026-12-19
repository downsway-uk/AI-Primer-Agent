# Project: {{PROJECT_NAME}}

<!-- HUB:META:START -->
- **Project Name:** {{PROJECT_NAME}}
- **Platform:** {{PLATFORM}}
- **Project Folder:** `{{PROJECT_DIR}}`
- **Web Server:** {{WEB_SERVER}}
- **Database:** {{DATABASE}}
- **Last Updated:** {{DATE}}
<!-- HUB:META:END -->

## Quick State
- **Project Root:** `{{PROJECT_DIR}}`
- **Platform:** WordPress & Websites (Web Server={{WEB_SERVER}}, Database={{DATABASE}})
- **Active Theme / Custom Plugin Paths:** *(update as customized)*
- **Verify Command:** `php -l` on touched PHP files + rendered DOM/console check

## Context Restoration Prompt

You are assisting with a **WordPress & Websites** development and maintenance project managed by **AI Primer Agent**.
Respect the configured stack (Web Server={{WEB_SERVER}}, Database={{DATABASE}}), isolate local development tooling/flags from live production hosting, verify WordPress/PHP/plugin APIs before editing, and protect `wp-config.php` and database credentials.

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
- **Site & Stack:** Web Server={{WEB_SERVER}}, Database={{DATABASE}}, PHP version, WordPress core, active child theme, and key plugins.
- **Functional Requirements:** Templates, custom plugins, CSS/JS behavior, SEO, caching, and security rules.
- **Deployment Guardrails:** Keep local dev flags/tools out of production; verify backups prior to live updates.

### Requirements Backlog (ISO/IEC/IEEE 29148)
| REQ ID | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- |
| `REQ-001` | Given local WP stack ({{WEB_SERVER}}/{{DATABASE}}), When theme/plugin updates load, Then `php -l` passes and pages render HTTP 200 with zero PHP/console errors. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Given a deployment bundle or log output, When audited, Then zero `wp-config.php` secrets, `WP_ENVIRONMENT_TYPE='local'`, or `Tasks/` artifacts are included. | `SPEC-02`, `SPEC-06` / `TEST-03` |
| `REQ-003` | Given theme/plugin/config changes, When saved, Then customizations live in child themes or dedicated plugins with rollback documented. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Given automated verification or Task Pack checks, When executed, Then checks run read-only/sandboxed with zero live-site mutations. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Given a candidate release/deploy, When all 3 test tiers run, Then 100% PASS is achieved and recorded in `Testing.md`. | `SPEC-05` / `TEST-06` |

### Architecture Decision Records (ISO/IEC/IEEE 42010)
| ADR ID | Decision | Rationale | Date |
| :--- | :--- | :--- | :--- |
| `ADR-001` | Isolate local dev tooling from live deploy bundles via `.clineignore` | Prevents leaking local flags or `wp-config.php` secrets | {{DATE}} |
| `ADR-002` | Place all customizations in child themes or dedicated plugins (never edit core/parent files) | Safe updates and clean rollback | {{DATE}} |
| `ADR-003` | Maintain reusable `Specifications.md`, `Testing.md`, and `task_packs.json` alongside `Project.md` | Consistent pre-deploy verification and portable AI context | {{DATE}} |
