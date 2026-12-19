# {{PROJECT_NAME}} — WordPress & Websites Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** WordPress & Websites | **Created:** {{DATE}}

## 1. Tier 1 — Static & Syntax Checks (Unit)
- Run `php -l <file.php>` across every modified theme/plugin PHP file.
- Verify JS/CSS syntax and confirm zero hardcoded secrets or local-only debug flags.

## 2. Tier 2 — Local Stack, WP-CLI & Non-Destructive Checks (Integration)
- Confirm local Web Server ({{WEB_SERVER}}) and Database ({{DATABASE}}) are running.
- Run `wp core verify-checksums` / `wp plugin status` / `wp cache flush` as applicable; keep automated checks read-only/sandboxed and classify runs (`Passed`/Green, `Needs Checking`/Amber, `Failed`/Red).

## 3. Spec-to-Test Traceability Matrix

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | `php -l` on all modified PHP files (zero syntax errors) | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Local stack ({{WEB_SERVER}}/{{DATABASE}}) desktop & mobile load (HTTP 200, zero PHP/console errors) | Pending |
| **TEST-03** | `SPEC-02`, `SPEC-06` / `REQ-002` | `unit` | Production deploy safety: zero `WP_ENVIRONMENT_TYPE='local'`, `Tasks/`, or `wp-config.php` secrets in deploy diff | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Audit trail: `hub.db` `updated_*` columns populated & bottom-up `Completed`/`Blue` roll-up enforced | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & read-only WP-CLI checks (zero live mutations) | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | Pre-deploy release gate + backup verified & ISO 29119-3 Completion Report archived | Pending |

## 4. Release Gates (ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010)
- **Minor Release Gate:** 100% `php -l` pass + responsive page verification on local stack.
- **Major Release Gate:** Full WP-CLI + deploy safety diff pass + backup confirmed; Completion Report archived in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
