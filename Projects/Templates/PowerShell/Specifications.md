# {{PROJECT_NAME}} — Living Specifications (PowerShell)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope, Clean Compact Code & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; all coding must be **clean, compact, and succinct**. Maintain `Project.md`, `Specifications.md`, `Testing.md`, `task_packs.json`, `.clinerules`, and `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Zero plaintext usernames, passwords, API keys, or tokens in scripts, Markdown, SQLite, or `Logs\errors.jsonl`; use Windows DPAPI (`Export-Clixml` / `hub_vault`) or `.clineignore`-excluded env files.
- **SPEC-03 — Data Integrity & Auditability:** Record structured logs and verify all pre-/post-conditions cleanly.
- **SPEC-04 — Operational Clarity:** Concise output, clear error messages, and safe `-WhatIf` / rollback documentation.
- **SPEC-05 — Automated Verification & Non-Destructive Gates:** Validate syntax via AST `Parser::ParseFile`, mock destructive operations in automated tests, and achieve 100% PASS before handoff.

## 2. PowerShell Platform Specifications
### SPEC-06 — PowerShell 5.1 / 7 Engineering Contract
- **ASCII-Safe UTF-8 (No BOM):** Keep `.ps1`/`.psm1` files strictly ASCII-safe for Windows PowerShell 5.1 compatibility unless explicitly targeting `pwsh` 7+ only.
- **Cmdlet & Quoting Discipline:** Use `[CmdletBinding()]`, typed `param(...)`, `-LiteralPath`, `$ErrorActionPreference = 'Stop'`, and safe native executable argument quoting (never splat empty `""` strings to native exes in PS 5.1).
- **Syntax & Pester Gate:** Every `.ps1`/`.psm1` edit MUST pass `[System.Management.Automation.Language.Parser]::ParseFile(...)` with 0 errors and pass project Pester tests.
