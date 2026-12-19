# {{PROJECT_NAME}} — Living Specifications (PHP)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}`; preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Zero plaintext secrets in code, Markdown, SQLite, or logs; protect `.env`.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Relational FK integrity, audit columns, and strict `Completed` (`Blue`) roll-up.
- **SPEC-05 — Automated Verification:** 3-tier non-destructive verification (`php -l`, unit/integration tests, live Xdebug `:9003`).

## 2. PHP Platform Specifications
### SPEC-06 — Modern PHP 8.x Runtime & Quality Contract
- Enforce `declare(strict_types=1);`, parameterized PDO queries, CSRF/XSS output escaping, and clean Composer manifests.
- Every modified `.php` file MUST pass `php -l` with exit code 0 before handoff.
