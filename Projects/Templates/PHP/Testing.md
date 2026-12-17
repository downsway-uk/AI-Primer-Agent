# {{PROJECT_NAME}} — PHP 3-Tier Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** PHP | **Created:** {{DATE}}

## 1. Test Pyramid Commands
- **Tier 1 — Unit (`< 2s`):** `php -l <modified.php>` + PHPUnit unit suite
- **Tier 2 — Integration:** Isolated local XAMPP / SQLite integration checks & Xdebug `:9003` verification
- **Tier 3 — System:** End-to-end HTTP smoke checks & ISO 29119-3 Completion Report

## 2. Spec-to-Test Traceability Matrix
| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | `php -l` syntax & strict typing check | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Core PHP endpoints & PDO round-trip in sandbox | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene & `.clineignore` verification | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | FK integrity, audit columns & bottom-up completion | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & Xdebug `:9003` smoke check | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | End-to-end HTTP smoke & ISO 29119-3 report | Pending |

## 3. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
