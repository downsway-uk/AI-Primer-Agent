# Project: AI Primer Agent — Docker Web Edition (Option 1 Proposal)

<!-- HUB:META:START -->
- **Project Name:** AI Primer Agent — Docker Web Edition
- **Platform:** Python
- **Project Folder:** `C:\Development\AI\AI Agents\AI Primer Agent\Docker`
- **Status:** Draft Proposal (Planning Only — Implementation Deferred)
- **Last Updated:** 2026-12-14
<!-- HUB:META:END -->

## Context Restoration Prompt

High-level blueprint for containerizing **AI Primer Agent** into a cross-platform Linux Docker container (**Option 1: Docker Web Edition**) that reuses the parent project's core Python modules (`../bin/hub_auto_router.py`, `../bin/hub_db.py`, `../bin/hub_db_v3.py`, `../bin/hub_github.py`, `../bin/hub_playbooks.py`, `../bin/hub_projects.py`, `../bin/hub_skills.py`, `../bin/hub_web_search.py`, `../Skills/`, and `../Projects/Templates/`) while replacing the Windows-only Tkinter + `conhost.exe` UI with a lightweight **Browser Web UI + `xterm.js` PTY terminal**.

No runtime code, `Dockerfile`, or container build exists yet — this folder captures the agreed requirements, architectural decisions, specifications, and test gates so implementation can resume cleanly at a later date.

---

## High-Level Requirements (`REQ-001` – `REQ-008`)

- **REQ-001 — Maximum Core Backend Reuse:** Reuse the existing 6-table SQLite Core DB (`hub_db.py` / `hub_db_v3.py`), Auto-Router (`hub_auto_router.py`), GitHub manager (`hub_github.py`), Playbooks, Skills, and Web Search engine with zero duplicated business logic.
- **REQ-002 — Browser-Based Single-Window UI + Interactive Cline Terminal:** Provide feature parity with the desktop tabless UI (`Active Project` strip, 30s LLM health polling, `Web Search`, `Show Thinking`, `Plan`/`Act` toggle, `Project Explorer` with unified `Task / Error / Enhancement` details and `Send to Cline`) plus an interactive **`xterm.js`** WebSocket terminal attached to a real Linux PTY running `cline --tui`.
- **REQ-003 — Cross-Platform Secret Vault:** Extend `hub_vault.py` with a pluggable Linux encryption backend (authenticated symmetric encryption backed by a Docker Secret or mounted key file with `chmod 600`), maintaining 100% compatibility with Windows DPAPI on desktop builds and zero plaintext secrets on disk or in logs.
- **REQ-004 — External GPU & Multi-Tier LLM Connectivity:** Keep GPU-bound local inference outside the container by default, reaching host `LLM 1` via `host.docker.internal:8080`, LAN Ollama (`LLM 2`) via `192.168.0.16:11434`, and Cloud Gemini (`LLM 3`) via HTTPS with full Auto-Router failover and privacy guardrails.
- **REQ-005 — Safe Host Workspace & GitHub Bind Mounts:** Access host project folders and GitHub folders cleanly via explicit Docker volume mounts (`/workspace`, `/github`) and persistent state volumes (`/data` for `hub.db`, encrypted vault, and isolated Cline config/logs).
- **REQ-006 — Bundled Linux Tooling & Open-Standard Skills:** Include Python 3.12+, Node.js LTS, `cline` CLI, `git`, GitHub CLI (`gh`), OpenSSH client, and all bundled `Skills/` (including `cross-os-target-admin` and `github-repo-ops`), with optional companion services (PHP/Xdebug, MariaDB, WP-CLI) via Docker Compose profiles.
- **REQ-007 — Two-Profile Deployment (Local Desktop & LAN Server):** Support both `127.0.0.1`-bound local Docker Desktop operation and LAN-accessible server deployment (e.g., Dell-Xeon `192.168.0.16`) with optional authentication/reverse-proxy protection when exposed beyond localhost.
- **REQ-008 — Clean Coexistence With Windows Portable EXE:** Keep all Docker assets self-contained under `Docker/` without breaking `AI_Primer_Agent.exe`, `AI_Primer_Agent_Setup.exe`, or `bin/test_dev_hub.py`.

---

## Architectural Decision Records (`ADR-001` – `ADR-005`)

- **ADR-001 — Native Web UI + `xterm.js` PTY Over Tkinter/noVNC:** Replacing Win32 `conhost.exe` + Tkinter with a native web frontend and Linux `pty` + WebSocket delivers crisp text rendering, native browser copy/paste, reliable PTY transcript logging, and multi-device access without X11/VNC overhead.
- **ADR-002 — Keep Local GPU LLM Outside Container:** AMD Vulkan/ROCm passthrough on Windows Docker is fragile; connecting over loopback (`host.docker.internal`) or LAN keeps GPU inference fast and independent of container restarts.
- **ADR-003 — Pluggable Vault Abstraction:** Abstract `hub_vault.py` behind a small `VaultBackend` interface (`WindowsDpapiBackend` on `win32`, `LinuxEncryptedFileBackend` on POSIX) so callers remain OS-agnostic.
- **ADR-004 — Non-Root Container User & Strict Secret Isolation:** Run container processes as a non-root UID/GID with read-only secret mounts (`/run/secrets/`) and explicit `.dockerignore` exclusions so host DPAPI blobs or personal `.env` files are never baked into images.
- **ADR-005 — Windows-Only Feature Boundaries:** Excel VBA COM automation, local Windows RDP GUI (`mstsc.exe`), and GitHub Desktop GUI remain native Windows desktop features; in Docker, Git/GitHub operations use `git` + `gh` CLI directly, and WordPress/PHP uses Linux PHP/Xdebug/MariaDB containers instead of XAMPP.

---

## Phased Delivery Roadmap (When Resumed)

1. **Phase 1 — OS Portability Prep (`../bin/`):** Add POSIX vault backend in `hub_vault.py`, verify zero Windows-only imports in shared backend modules, and run backend tests in Linux Python.
2. **Phase 2 — PTY + Web API Host (`../bin/web_hub.py`):** Implement REST endpoints for Projects, Workspaces, Tasks/Errors/Enhancements, LLMs, Auto-Router status, GitHub sync/audit, and a WebSocket PTY bridge for `cline --tui`.
3. **Phase 3 — Lightweight Web Frontend (`Docker/web/`):** Build the single-window monochrome UI (`Active Project`, `Project Explorer`, dynamic Details forms, `xterm.js` terminal pane, and toolbar toggles).
4. **Phase 4 — Container Packaging & Compose Profiles (`Docker/Dockerfile`, `Docker/docker-compose.yml`):** Multi-stage slim image, `.dockerignore`, healthcheck, persistent volumes, optional WordPress/PHP-Xdebug profile, and automated smoke tests (`TEST-D01`–`TEST-D08`).

## Open Decisions to Confirm Before Implementation
1. **Primary Deployment Target:** Windows Docker Desktop vs. always-on Dell-Xeon (`192.168.0.16`) LAN server?
2. **Web Framework:** Lightweight ASGI (`FastAPI` + `uvicorn` inside container) vs. zero-dependency Python stdlib?
3. **LAN Auth:** Built-in token/passphrase login vs. reverse proxy (Caddy/Nginx + TLS)?

## Specifications & Testing
- [`Specifications.md`](Specifications.md) | [`Testing.md`](Testing.md)

