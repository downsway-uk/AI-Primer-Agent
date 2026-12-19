# {{PROJECT_NAME}} — PowerShell Verification & Testing Plan

**Project:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** PowerShell | **Created:** {{DATE}}

## 1. Script Syntax & Static Analysis (Tier 1 — Unit)
- Validate all `.ps1` / `.psm1` / `.psd1` files with `[System.Management.Automation.Language.Parser]::ParseFile(...)` (0 parse errors).
- Run `Invoke-ScriptAnalyzer` (if installed) to catch quoting, unused variable, or secret-handling issues.
- Verify zero hardcoded credentials, tokens, or API keys in scripts, Markdown, or `Logs\`.

## 2. Spec-to-Test Traceability Matrix (Tier 1–3)

| Test ID | Spec / Req | Tier | Scope & Expected Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **TEST-01** | `SPEC-01`, `SPEC-06` / `REQ-001` | `unit` | `Parser::ParseFile` across all `.ps1`/`.psm1` files (0 errors, ASCII-safe) | Pending |
| **TEST-02** | `SPEC-02` / `REQ-002` | `unit` | Secret hygiene & `.clineignore` verification (0 plaintext secrets) | Pending |
| **TEST-03** | `SPEC-05`, `SPEC-06` / `REQ-003` | `integration` | `Invoke-Pester` / `-WhatIf` dry-run verification with zero host mutations | Pending |

## 3. Release Gate
- Confirm 100% PASS on AST syntax check + Pester/dry-run verification before completion.

## 4. Latest Verification Run
- **Date:** {{DATE}}
- **Status:** Not Started
