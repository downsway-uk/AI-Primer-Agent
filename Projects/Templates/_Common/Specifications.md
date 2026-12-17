# {{PROJECT_NAME}} — Living Specifications ({{PLATFORM}})

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

> Reusable living specification contract aligned with **ISO/IEC/IEEE 29148** (Requirements), **ISO/IEC/IEEE 42010** (Architecture), **ISO/IEC/IEEE 29119** (Testing), and **ISO/IEC 25010** (Quality Gates).

---

## 1. Core Cross-Project Specifications (Reusable Baseline)

### SPEC-01 — Project Scope, Clean Compact Code & Living Docs-as-Code
- **Workspace Root:** `{{PROJECT_DIR}}` (`Platform: {{PLATFORM}}`).
- **Coding Style (Mandatory):** All coding must be **clean, compact, and succinct** — prefer clear, idiomatic, minimal code with zero dead code or unnecessary boilerplate. Use **PowerShell** as the default scripting skill/tool for Windows hosts/targets and **Bash scripting** for non-Windows hosts/targets.
- Maintain `Project.md` (`Context Restoration Prompt`, `REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, and `.clineignore` continuously as requirements evolve.
- Preserve Hub-managed fenced `<!-- HUB:*:START/END -->` blocks in `Project.md` and keep all file scaffolding non-destructive.

### SPEC-02 — Security, Privacy & Secret Hygiene (Mandatory)
- **Zero Plaintext Secrets:** Never store usernames, passwords, API keys, tokens, connection strings, or private keys in source code, Markdown (`Project.md`, `Specifications.md`, `Testing.md`), `task_packs.json`, SQLite tables, or `Tasks\`/`Logs\` files.
- Use OS-native vaults (e.g., Windows DPAPI) or `.clineignore`-excluded local environment files for all secrets.
- Every logged error, command, payload, and response persisted to SQLite or `Logs\errors.jsonl` MUST be pre-redacted for secrets and personal usernames.

### SPEC-03 — Data Integrity, Audit Columns & Bottom-Up Completion Governance
- **Referential Integrity:** Enforce `PRAGMA foreign_keys = ON` (or equivalent DB FK constraints) on every write.
- **Universal Audit Trail:** Every database table records automatic read-only `updated_by` (OS user), `updated_from` (workstation hostname/IP), and `updated_at` (ISO-8601 timestamp).
- **Centralized Reference Data:** Drive status, BRAG, verification, and type dropdowns from a normalized `lookup_values` table rather than hard-coded free text.
- **Strict Bottom-Up Completion (`Completed` = BRAG `Blue`):** No parent `Task` or `Project` may be flagged `Completed` (`Blue`) while any child action, task, or sub-project remains open or failed; completion rolls up bottom-up once all children are `Completed` or `Cancelled` (with >=1 `Completed`).

### SPEC-04 — UI/UX & Error-Handling Standards (Applicable to GUI/Web Projects)
- Use high-contrast monochrome/neutral greyscale surfaces (`R == G == B`) with **BRAG colors reserved strictly for status text and status indicators** (`Blue`=Completed, `Green`=Passed/Ready, `Amber`=Needs Checking/Warning, `Red`=Failed/Error).
- Clearly distinguish **Editable** fields (`#ffffff`) from **Read-Only** fields (`#e4e4e4`, e.g., primary keys, populated foreign keys, test-locked fields, and audit columns), preferring in-place inline forms over modal popups.
- Disable unavailable buttons with explanatory tooltips; fail cleanly with actionable remediation messages alongside installed security/AV software.

### SPEC-05 — Automated Verification, Non-Destructive Testing & ISO 29119 Release Gates
- Maintain a repeatable 3-tier test pyramid (**Unit** `<2s`, **Integration** isolated temp sandbox, **System/E2E**) mapped 1:1 to `SPEC-xx` and `REQ-xxx` in `Testing.md`.
- **Non-Destructive Embedded Test Policy:** Automated regression and Console smoke checks MUST run read-only or inside isolated temporary sandboxes (and mock destructive actions via ISTQB gTAA `mocked_stub`), asserting zero unintended filesystem mutations.
- **Automatic Action Verification:** Every executed task action is classified as **`Passed` (`Green`)**, **`Needs Checking` (`Amber`)**, or **`Failed` (`Red`)** before completion roll-up.
- **Pre-Release Gate:** Achieve **100% PASS (exit 0)** across all required tiers before offering a build/release and record results in `Testing.md` and SQLite `test_runs`.
