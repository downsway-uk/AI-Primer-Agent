# {{PROJECT_NAME}} — C# / VB.NET Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** C# / VB.NET | **Created:** {{DATE}}

## 1. Test Pyramid Commands
- **Tier 1 — Build & Unit:** `dotnet build --no-restore` & `dotnet test --filter Category=Unit`
- **Tier 2 — Integration:** `dotnet test --filter Category=Integration` (isolated fixtures/stubs)
- **Tier 3 — Full Solution Gate:** `dotnet test --verbosity normal`

## 2. Non-Destructive Embedded Test Policy & Automatic Verification
- Destructive external I/O must be stubbed via ISTQB gTAA `mocked_stub` / DI mocks during automated runs.
- Automatic action verification classifies outcomes (`Passed`/Green, `Needs Checking`/Amber, `Failed`/Red) and enforces strict bottom-up `Completed` (`Blue`) completion governance.

## 3. Spec-to-Test Traceability Matrix

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | Solution compile (`dotnet build`) & `Category=Unit` tests (0 errors/warnings) | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | `Category=Integration` data/service tests with isolated fixtures | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene: `appsettings*.json` clean, secrets in user-secrets/DPAPI, `.clineignore` verified | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Data integrity: FK constraints, audit columns (`updated_*`), bottom-up `Completed`/`Blue` roll-up | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & mocked external adapter replay | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | Full `dotnet test` solution gate & ISO 29119-3 Completion Report archived in SQLite `test_runs` | Pending |

## 4. Release Gates (ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010)
- **Minor Release Gate:** 100% pass on `dotnet build` + `Category=Unit` & affected `Category=Integration` tests.
- **Major Release Gate:** 100% pass on full solution suite (`dotnet test`), zero open Red defects, Completion Report stored in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
