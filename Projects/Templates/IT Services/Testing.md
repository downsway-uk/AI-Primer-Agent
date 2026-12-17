# {{PROJECT_NAME}} — IT Services Verification & Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** IT Services | **Created:** {{DATE}}

## 1. Pre-Change Baseline & Non-Destructive Policy
- Verify target connectivity and privilege level via Ai Agent Assistant (`Project Explorer` -> Workspace `Verify / Save` & `Active Project` status LEDs).
- Capture current service/process/network state read-only and document rollback before any mutating change.
- Automated tests MUST stub destructive remote actions via ISTQB gTAA `mocked_stub` and classify outcomes (`Passed`/Green, `Needs Checking`/Amber, `Failed`/Red).

## 2. Script & Syntax Verification (Tier 1 — Unit)
- Validate PowerShell scripts with `[System.Management.Automation.Language.Parser]::ParseFile(...)` (strict ASCII-safe).
- Validate Bash scripts with `bash -n <script.sh>`.
- Confirm zero hardcoded usernames, passwords, SSH keys, or API keys in project/task files or `Logs\errors.jsonl`.

## 3. Spec-to-Test Traceability Matrix (Tier 1–3)

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | PowerShell `ParseFile` / `bash -n` syntax checks (exit 0) | Pending |
| **TEST-02** | `SPEC-01`, `SPEC-06` / `REQ-001` | `integration` | Read-only host baseline & service health probe (truncated output, zero auth prompts) | Pending |
| **TEST-03** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene: `.clineignore` coverage & DPAPI ephemeral credentials purged on Disconnect | Pending |
| **TEST-04** | `SPEC-03` / `REQ-003` | `integration` | Audit trail: `hub.db` `updated_*` columns populated & bottom-up `Completed`/`Blue` roll-up enforced | Pending |
| **TEST-05** | `SPEC-05` / `REQ-004` | `integration` | Non-destructive Task Pack replay (`mocked_stub` for remote writes; zero host mutations) | Pending |
| **TEST-06** | `SPEC-05` / `REQ-005` | `system` | Post-fix verification, rollback readiness & ISO 29119-3 Completion Report in SQLite `test_runs` | Pending |

## 4. Release Gates (ISO/IEC/IEEE 29119-3/-6 & ISO/IEC 25010)
- **Minor Change Gate:** 100% pass on syntax checks + read-only health probe; destructive steps verified via stub/mock first.
- **Major Change Gate:** Full pre/post verification pass + rollback readiness verified; Completion Report stored in SQLite `test_runs`.

## 5. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
