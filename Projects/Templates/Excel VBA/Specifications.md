# {{PROJECT_NAME}} — Living Specifications (Excel VBA)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; maintain `Project.md` (`REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Never hardcode database passwords, API keys, or credentials inside `.bas`/`.cls`/`.frm` modules, worksheets, Markdown, or `Logs\errors.jsonl`.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Protect source workbooks via timestamped `Backups/` before imports; track tasks/actions with audit stamps and strict bottom-up `Completed` (`Blue`) roll-up.
- **SPEC-04 — UI/UX & Error-Handling Standards:** Always restore Excel state (`ScreenUpdating = True`, `Calculation = xlCalculationAutomatic`, `EnableEvents = True`) in structured `On Error GoTo` cleanup blocks.
- **SPEC-05 — Automated Verification & Non-Destructive ISO 29119 Gates:** Static `Option Explicit` / `PtrSafe` checks, isolated test-copy import & `Compile VBAProject`, sample-dataset execution verification (`Passed`/`Needs Checking`/`Failed`).

## 2. Excel VBA Platform Specifications
### SPEC-06 — Workbook Structure, `excel-vba` Round-Trip & 64-bit Compatibility
- **Source Modules:** Exported `.bas`/`.cls`/`.frm` source modules live under `src/` with `vba-config.toml` preserved intact.
- **64-bit Office Compliance:** Every Win32 `Declare` statement MUST use `PtrSafe` and `LongPtr` handles; every module MUST begin with `Option Explicit`.
- **Backup Policy:** Always verify a timestamped backup copy in `Backups/` exists before modifying or importing into a workbook.
