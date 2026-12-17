# {{PROJECT_NAME}} — Reusable 3-Tier Testing Plan ({{PLATFORM}})

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Created:** {{DATE}}

---

## 1. Test Pyramid & Automatic Verification Rules
- **Tier 1 — Unit (`< 2s`):** Static syntax/compile checks, pure logic helpers, secret redaction, and schema/config validators.
- **Tier 2 — Integration:** Component round-trips in isolated temporary directories/databases, referential integrity, and non-destructive workflow checks.
- **Tier 3 — System / Release:** End-to-end launch, live/sandbox smoke verification, UI/layout compliance (where applicable), and regression replay.
- **Automatic Verification Classification:**
  - **`Passed` (`Green`)**: Exit code `0` / HTTP `2xx`, valid non-empty output, zero error/traceback signatures, linked read-only checks passed.
  - **`Needs Checking` (`Amber`)**: Plan-only output, warnings/partial output, or empty output requiring human confirmation.
  - **`Failed` (`Red`)**: Non-zero exit code, HTTP `4xx`/`5xx`, exception/traceback, timeout, or failed verification check.

## 2. Non-Destructive Embedded Test Pack Policy
- All automated tests MUST run **read-only** or inside **isolated temporary sandboxes** (`tempfile.TemporaryDirectory()`), asserting zero unintended mutations to live workspace files or production targets.
- Destructive operations (remote service restarts, deletes, live deploys) MUST be simulated via **ISTQB gTAA `mocked_stub`** during automated runs.

## 3. Spec-to-Test Traceability Matrix

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | Syntax/compile check & clean module/script load (exit 0, zero syntax errors) | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Core functional workflow in isolated temp workspace/fixtures | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene: `.clineignore` coverage, zero plaintext credentials in docs/logs/DB | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Data integrity: FK enforcement, audit columns (`updated_*`), bottom-up `Completed`/`Blue` roll-up | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & Console smoke checks (`pwd`/`ls`/read-only probes; zero file mutations) | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | Full end-to-end release gate & ISO 29119-3 Test Completion Report archived in SQLite `test_runs` | Pending |

## 4. ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010 Release Gates
- **Minor Release Gate:** 100% PASS on Unit + affected Integration tests, zero secret leaks, destructive actions stubbed safely.
- **Major Release Gate:** 100% PASS across full 3-tier suite (`TEST-01`..`N`), zero open Red defects, `Project.md` / `Specifications.md` / `Testing.md` updated, Completion Report archived in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
