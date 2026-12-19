# {{PROJECT_NAME}} — Living Specifications (C / C++)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Zero plaintext secrets in code, Markdown, SQLite, or logs.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Relational FK integrity, audit columns, and strict `Completed` (`Blue`) roll-up.
- **SPEC-05 — Automated Verification:** Clean build + non-destructive unit/sanitizer tests (`ctest`) before release.

## 2. C / C++ Platform Specifications
### SPEC-06 — Modern C / C++ Memory Safety & Build Contract
- Enforce RAII ownership (`std::unique_ptr` / `std::shared_ptr`), bounds-checked access, and `-Wall -Wextra` / `/W4`.
- Every edit MUST build cleanly and pass unit tests before handoff.
