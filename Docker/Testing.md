# Testing & Verification Plan — AI Primer Agent: Docker Web Edition (Draft Option 1)

**Entry Point:** [`README.md`](README.md) | **Project Contract:** [`Project.md`](Project.md) | **Specifications:** [`Specifications.md`](Specifications.md)

> **Draft Status:** Planned pre-release verification gates (`TEST-D01` – `TEST-D08`) to be implemented alongside the Docker Web Edition when work begins.

---

## Planned Automated Test Matrix (`TEST-D01` – `TEST-D08`)

| Test ID | Covers Spec(s) | Verification Scope (Automated Assertions) | Environment |
| :--- | :--- | :--- | :--- |
| **TEST-D01** | `SPEC-D01`, `SPEC-D06` | `docker build` succeeds cleanly with `.dockerignore` verified (zero `vault.dpapi`, `hub.db`, `Software/`, `LocalLLM/`, or `*.exe` inside image layers); container runs as non-root `appuser` and passes `HEALTHCHECK`. | Docker Engine / Buildx |
| **TEST-D02** | `SPEC-D01` | Core 6-table SQLite schema (`hub_db.py`), Playbooks, Skills (`cross-os-target-admin`, `github-repo-ops`), and `hub_auto_router.py` unit suite pass **100%** inside the Linux container Python runtime. | Container (`--offline-only`) |
| **TEST-D03** | `SPEC-D03` | POSIX encrypted vault (`hub_vault.py`) encrypts/decrypts API keys using a mounted key file (`0600`), stores zero plaintext secrets on disk, and passes full secret-redaction checks. | Isolated temp `/data` |
| **TEST-D04** | `SPEC-D02` | Web API & WebSocket PTY test: launches isolated PTY process, verifies bidirectional I/O, terminal resize (`TIOCSWINSZ`), `Plan`/`Act` sync with `global-settings.json`, and clean PTY termination with zero zombie processes. | Container headless |
| **TEST-D05** | `SPEC-D02` | `Project Explorer` Web API & UI workflow: verifies optional `Application Description`, creating Task / Error Report / Enhancement Request under parent nodes, Close/Reopen timestamps, and **`Send to Cline`** (exports `.md` + `.json`, switches to `Plan` mode, injects prompt into PTY). | Isolated temp `/workspace` |
| **TEST-D06** | `SPEC-D04` | Auto-Router connectivity from inside Docker: mock upstream failover (`4xx`/`5xx`/timeout), Gemini `thought_signature` round-tripping, synthetic-fixture privacy pass-through, and tool-secret redaction before Cloud. | Container loopback mocks |
| **TEST-D07** | `SPEC-D05` | Git & GitHub CLI (`gh`) inside container: `git --version`, `gh --version`, `sync_workspace_to_github_folder` across bind-mounted `/workspace` -> `/github`, and `scan_for_secrets_and_large_files` blocking real tokens & >50 MB files. | Isolated temp mounts |
| **TEST-D08** | `SPEC-D07`, `SPEC-D08` | Security & coexistence gate: default `docker-compose.yml` binds strictly to `127.0.0.1:8765`, non-loopback LAN profile requires auth token, and existing Windows `bin/test_dev_hub.py --offline-only` remains **15/15 PASS**. | Host + Container |
