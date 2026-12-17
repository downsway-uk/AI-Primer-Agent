# {{PROJECT_NAME}} — Living Specifications (C# / VB.NET)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; maintain `Project.md` (`REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Use `dotnet user-secrets`, Windows DPAPI, or environment variables; never commit connection strings, passwords, certificates, or API keys in source, `appsettings*.json`, Markdown, or logs.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Enforce DB foreign keys, automatic audit stamps (`updated_by`/`updated_from`/`updated_at`), lookup tables, and strict bottom-up `Completed` (`Blue`) completion governance.
- **SPEC-04 — UI/UX & Error-Handling Standards:** Keep domain logic cleanly decoupled from UI/infrastructure adapters; surface clear actionable errors and enforce consistent monochrome/BRAG status semantics.
- **SPEC-05 — Automated Verification & Non-Destructive ISO 29119 Gates:** Repeatable `dotnet build` & categorized `dotnet test` (`Unit`, `Integration`, full solution), isolated fixtures/stubs for destructive actions, 100% PASS pre-release gate.

## 2. C# / VB.NET Platform Specifications
### SPEC-06 — .NET Solution Layout, Build & Test Contract
- **Target Framework:** Document target .NET SDK/TFM (e.g., `net9.0`), solution (`.sln`), and project (`.csproj` / `.vbproj`) boundaries.
- **Code Quality:** Maintain nullable reference safety, clean dependency injection, and zero new compiler warnings on `dotnet build`.
- **Verification Gate:** Every change MUST pass `dotnet build --no-restore` and `dotnet test` with zero failures.
