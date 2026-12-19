# {{PROJECT_NAME}} — C / C++ 3-Tier Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** C / C++ | **Created:** {{DATE}}

## 1. Test Pyramid Commands
- **Tier 1 — Unit (`< 5s`):** `cmake --build build` + `ctest --test-dir build --output-on-failure`
- **Tier 2 — Integration:** Sanitizer / isolated temp-dir I/O & `mcp-debugger` C++ verification
- **Tier 3 — System:** End-to-end binary smoke checks & ISO 29119-3 Completion Report

## 2. Spec-to-Test Traceability Matrix
| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | Clean compiler build with warnings enabled | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Core C/C++ unit/sanitizer suite (`ctest`) | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene & `.clineignore` verification | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | FK integrity, audit columns & bottom-up completion | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack & `mcp-debugger` check | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | End-to-end binary smoke & ISO 29119-3 report | Pending |

## 3. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
