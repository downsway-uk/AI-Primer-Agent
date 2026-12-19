# Reusable Requirements & Architecture Guide (ISO/IEC/IEEE 29148 & 42010)

## 1. Writing Reusable Requirements (`REQ-xxx`)
Use testable **Given / When / Then** acceptance criteria in `Project.md` and link every requirement to a numbered Specification (`SPEC-xx`) and automated Test (`TEST-xx`):

| REQ ID | Category | Acceptance Criteria (Given / When / Then) | Linked Spec / Test |
| :--- | :--- | :--- | :--- |
| `REQ-001` | Core Workflow | Given a clean configured environment, When the primary workflow executes, Then expected output is produced with zero errors. | `SPEC-01`, `SPEC-06` / `TEST-01`, `TEST-02` |
| `REQ-002` | Secret Hygiene | Given any config, log, task, or database write, When sensitive values appear, Then secrets are redacted and excluded by `.clineignore`. | `SPEC-02` / `TEST-03` |
| `REQ-003` | Data & Audit | Given any relational DB write or status update, When persisted, Then `updated_by`/`updated_from`/`updated_at` auto-populate and bottom-up `Completed` (`Blue`) rules hold. | `SPEC-03` / `TEST-04` |
| `REQ-004` | Non-Destructive Tests | Given automated regression or smoke test execution, When tests run, Then destructive steps are stubbed/sandboxed and zero production/workspace mutations occur. | `SPEC-05` / `TEST-05` |
| `REQ-005` | Release Quality Gate | Given a candidate release, When the 3-tier test suite runs, Then 100% PASS (exit 0) is achieved and archived in `Testing.md` + SQLite `test_runs`. | `SPEC-05` / `TEST-06` |

## 2. Writing Architecture Decision Records (`ADR-xxx`)
Record significant technical trade-offs in `Project.md` so future tasks never accidentally undo deliberate architectural choices:
- **ADR ID:** `ADR-001`, `ADR-002`, ...
- **Decision:** Clear one-line statement of the chosen approach.
- **Rationale:** Why this choice beats alternatives (portability, security, AV safety, testability).
- **Date:** ISO date (`YYYY-MM-DD`).
