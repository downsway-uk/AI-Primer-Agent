# {{PROJECT_NAME}} — Living Specifications (Python)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; maintain `Project.md` (`REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Zero plaintext usernames, passwords, tokens, or API keys in code, Markdown, SQLite, or `Logs\errors.jsonl`; store secrets in Windows DPAPI / OS vault or `.clineignore`-excluded `.env`.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Enforce `PRAGMA foreign_keys = ON`, automatic `updated_by`/`updated_from`/`updated_at` audit stamps on every table, `lookup_values` reference dropdowns, and strict bottom-up `Completed` (`Blue`) roll-up.
- **SPEC-04 — UI/UX & Reliability Standards (GUI/CLI):** Pure greyscale (`R == G == B`) monochrome surfaces, bold BRAG reserved strictly for status text/dots, `#ffffff` editable vs `#e4e4e4` read-only fields, in-place inline editors, disabled unavailable buttons, and antivirus-safe clean error handling.
- **SPEC-05 — Automated Verification & Non-Destructive ISO 29119 Gates:** 3-tier test pyramid (`Unit` `<2s`, `Integration` temp sandbox, `System`), automatic action verification (`Passed`/Green, `Needs Checking`/Amber, `Failed`/Red), destructive steps via `mocked_stub`, 100% PASS gate before release.

## 2. Python Platform Specifications
### SPEC-06 — Python Runtime, Packaging & Quality Contract
- **Runtime:** Target Python 3.x (portable or venv); prefer standard library where practical and document any third-party packages in `requirements.txt` / `pyproject.toml`.
- **Modularity & Compatibility:** Keep modules concise, type-annotated where helpful, PEP 8 clean, and safe under Windows/POSIX path handling (`pathlib.Path`).
- **Verification Gate:** Every edit MUST compile cleanly via `python -m py_compile` and pass `python -m unittest` / `pytest` in isolated temporary directories (`tempfile.TemporaryDirectory()`).
