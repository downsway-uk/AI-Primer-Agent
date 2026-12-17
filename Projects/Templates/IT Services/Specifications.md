# {{PROJECT_NAME}} — Living Specifications (IT Services)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; maintain `Project.md` (`REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Zero plaintext usernames, passwords, SSH keys, or tokens in code, Markdown, SQLite, or `Logs\errors.jsonl`; use ephemeral per-user Windows DPAPI credentials purged on Disconnect.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Enforce FK integrity, automatic `updated_by`/`updated_from`/`updated_at` audit columns, `lookup_values` reference tables, and strict bottom-up `Completed` (`Blue`) roll-up.
- **SPEC-04 — UI/UX & Operational Clarity:** Clear status-only BRAG indicators (`Blue`/`Green`/`Amber`/`Red`), truncated remote outputs at the source, and actionable diagnostics.
- **SPEC-05 — Automated Verification & Non-Destructive ISO 29119 Gates:** Read-only baseline first, ISTQB gTAA `mocked_stub` for destructive remote commands in automated tests, automatic verification (`Passed`/`Needs Checking`/`Failed`), 100% PASS gate.

## 2. IT Services Platform Specifications
### SPEC-06 — Remote Administration, Two-Phase Repair & Rollback Contract
- **Zero-Key Temporary Clients:** Connect via `SysAdmin\bin\sysadmin-run.ps1 -Target <alias>` (`ssh-dpapi` on macOS/Linux, `win-rm` on Windows); never modify `~/.ssh/authorized_keys` or `~/.ssh/config` on temporary client machines.
- **Two-Phase Repair:** Always run read-only diagnostics first and present root cause, exact repair command, and exact rollback command before any mutating change.
- **PowerShell 5.1 & Bash Hygiene:** Keep `.ps1` scripts strictly ASCII-safe, validated with `[System.Management.Automation.Language.Parser]::ParseFile(...)`; validate `.sh` scripts with `bash -n`.
