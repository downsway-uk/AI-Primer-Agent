# {{PROJECT_NAME}} — Excel VBA Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** Excel VBA | **Created:** {{DATE}}

## 1. Pre-Import Backup & Static Checks (Tier 1 — Unit)
- Confirm a timestamped copy of the target workbook exists in `Backups/`.
- Verify every `.bas`/`.cls` file under `src/` includes `Option Explicit` and `PtrSafe` on any `Declare` statements.

## 2. Export / Import & VBA Compile (Tier 2 — Integration)
- Run `excel-vba import` into an isolated backup copy of the workbook (never mutating master blindly).
- Open VBA Editor (`Alt+F11`) -> **Debug -> Compile VBAProject** and confirm zero compile errors.

## 3. Spec-to-Test Traceability Matrix

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | Backup confirmed + `Option Explicit` & 64-bit `PtrSafe` across `src/` | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | `excel-vba` round-trip into test copy & `Debug -> Compile VBAProject` (0 errors) | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene: zero hardcoded passwords/keys in VBA modules, docs, or logs | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Audit trail: `hub.db` `updated_*` columns populated & bottom-up `Completed`/`Blue` roll-up enforced | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & isolated sample-workbook execution (master workbook untouched) | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | End-to-end macro regression pass (`ScreenUpdating`/`Calculation` restored) & ISO 29119-3 report | Pending |

## 4. Release Gates (ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010)
- **Minor Release Gate:** Timestamped backup confirmed + `Option Explicit` / `PtrSafe` + clean VBAProject compile.
- **Major Release Gate:** Full sample dataset macro regression pass; Completion Report archived in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
