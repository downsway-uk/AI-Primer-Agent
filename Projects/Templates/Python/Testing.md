# {{PROJECT_NAME}} — Python 3-Tier Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** Python | **Created:** {{DATE}}

## 1. Test Pyramid Commands
- **Tier 1 — Unit (`< 2s`):** `python -m py_compile` + `python -m unittest discover -s tests/unit` (or `pytest -m unit`)
- **Tier 2 — Integration:** `python -m unittest discover -s tests/integration` (isolated temp DB/dirs)
- **Tier 3 — System / End-to-End:** Full workflow, UI/layout compliance (where applicable), & regression replay

## 2. Non-Destructive Embedded Test Policy & Automatic Verification
- All automated tests MUST run read-only or inside isolated temporary sandboxes (`tempfile.TemporaryDirectory()`) with destructive steps stubbed via ISTQB gTAA `mocked_stub`.
- Automatic action verification classifies runs as **`Passed` (`Green`)**, **`Needs Checking` (`Amber`)**, or **`Failed` (`Red`)**; parent Tasks/Projects cannot reach `Completed` (`Blue`) until all child actions/tasks are `Completed` or `Cancelled`.

## 3. Spec-to-Test Traceability Matrix

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | Syntax compile (`py_compile`) & clean module imports (exit 0) | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Core business logic & storage round-trips in isolated temp dir | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene: `.clineignore` globs & zero plaintext credentials in docs/logs/DB | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Data integrity: FK enforcement, audit columns (`updated_*`), bottom-up `Completed`/`Blue` roll-up | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & Console smoke checks (`pwd`/`ls`; zero file mutations) | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | End-to-end CLI/GUI workflow, regression replay & ISO 29119-3 Completion Report | Pending |

## 4. Release Gates (ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010)
- **Minor Release Gate:** 100% pass on Unit + affected Integration packs (zero credential leaks; destructive steps stubbed via ISTQB gTAA).
- **Major Release Gate:** 100% pass on full Project Release/Regression pack (`TEST-01`..`N`), zero open Red defects, Completion Report archived in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
