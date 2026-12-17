# {{PROJECT_NAME}} — Living Specifications (WordPress & Websites)

**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Task Packs:** [`task_packs.json`](task_packs.json) | **Platform:** {{PLATFORM}} | **Last Updated:** {{DATE}}

---

## 1. Reusable Cross-Project Specifications
- **SPEC-01 — Scope & Docs-as-Code:** Workspace `{{PROJECT_DIR}}` (Web Server={{WEB_SERVER}}, Database={{DATABASE}}); maintain `Project.md` (`REQ-xxx`, `ADR-xxx`), `Specifications.md` (`SPEC-01`+), `Testing.md` (`TEST-01`+), `task_packs.json`, `.clinerules`, `.clineignore`. Preserve `<!-- HUB:*:START/END -->` markers.
- **SPEC-02 — Security & Secret Hygiene:** Never expose `wp-config.php`, DB credentials, salts, FTP/SSH passwords, or API keys in code, Markdown, SQLite, or `Logs\errors.jsonl`.
- **SPEC-03 — Data Integrity & Bottom-Up Completion:** Back up databases before schema/content migrations; track tasks/actions with automatic audit stamps and strict bottom-up `Completed` (`Blue`) roll-up.
- **SPEC-04 — UI/UX & Responsive Quality:** Verify desktop and mobile layouts, accessible contrast, zero browser console errors, and clean fallback error handling.
- **SPEC-05 — Automated Verification & Non-Destructive ISO 29119 Gates:** `php -l` syntax gate, local stack verification, deploy safety diff check, destructive live ops isolated/stubbed, 100% PASS gate before deploy.

## 2. WordPress & Websites Platform Specifications
### SPEC-06 — Stack, Child-Theme / Plugin & Local-vs-Live Deploy Guardrail
- **Configured Stack:** Web Server `{{WEB_SERVER}}`, Database `{{DATABASE}}`, PHP version, WordPress core, active child theme, and required plugins.
- **Non-Destructive Customization:** Never edit WordPress core or parent theme files directly; place customizations in a child theme or dedicated plugin.
- **Production Safety:** Never deploy local dev flags (`WP_ENVIRONMENT_TYPE='local'`, `AIOS_NO_FIREWALL`, local debug tooling, `Tasks/`, or local `wp-config.php`) to live hosting.
