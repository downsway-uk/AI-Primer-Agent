# Specifications — AI Primer Agent: Docker Web Edition (Draft Option 1)

**Entry Point:** [`README.md`](README.md) | **Project Contract:** [`Project.md`](Project.md) | **Test Plan:** [`Testing.md`](Testing.md)

> **Draft Status:** High-level target specifications (`SPEC-D01` – `SPEC-D08`) to guide future implementation. No code or Docker image has been built yet.

---

### SPEC-D01 — Shared Core Backend & Zero Business-Logic Duplication
- Container runtime imports the parent repository's existing Python modules (`bin/hub_auto_router.py`, `bin/hub_db.py`, `bin/hub_db_v3.py`, `bin/hub_db_targets.py`, `bin/hub_github.py`, `bin/hub_playbooks.py`, `bin/hub_projects.py`, `bin/hub_skills.py`, `bin/hub_template_engine.py`, `bin/hub_web_search.py`, `bin/hub_logger.py`).
- Uses the exact same **6-table SQLite 3.7+ Core schema** (`projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements`) persisted in `/data/hub.db` so databases remain portable between Windows Desktop and Docker Web editions.
- Desktop-only Tkinter modules (`dev_hub.py`, `hub_console_setup_ui.py`, `hub_embedded_cline.py`, `hub_enhancements_ui.py`, `hub_playbook_ui.py`, `hub_project_wizard_ui.py`) are not required inside the Linux container.

### SPEC-D02 — Web UI & `xterm.js` Interactive Cline PTY Terminal
- Single-window browser interface preserving the desktop UX language (clean monochrome light theme with RAG status indicators):
  - **Top Toolbar:** `LLM` selector (`Auto Select` + Slots 1–3), `Web Search` toggle, `Show Thinking` toggle (with pulsing thinking progress), `Plan` (Green) / `Act` (Amber) toggle synced bidirectionally with isolated `cline/data/settings/global-settings.json`, `Open Project`, `Project Explorer`, and `New Cline Session`.
  - **`Active Project` Strip:** Project title, type, URL/Service, root folder, and 30-second zero-flicker LLM health rows.
  - **Main Terminal View:** Interactive **`xterm.js`** terminal over WebSocket attached to a real Linux PTY (`pty.openpty()`) spawning `cline --tui`, with native browser copy/paste, dynamic resize (`TIOCSWINSZ`), and clean transcript logging to `<Project>/Logs/cline_YYYYMMDD_HHMMSS.log` + `/data/Logs/` alongside the Auto-Router's `Cline <-> LLM Exchange & Debug Log`.
  - **`Project Explorer` View:** Master-detail `Project Hierarchy` tree (Projects, Workspaces, Services, Folders, Tasks, Errors, Enhancements, in-place Hidden items) + full-space dynamic Details cards (`Project Details` with optional `Application Description` & `GitHub Repository` controls; `Task Details` / `Error Details` / `Enhancement Details` with **`Send to Cline`** exporting `.md` + `.json`, switching to **Plan** mode, returning to the terminal view, and writing the prompt directly into the PTY).

### SPEC-D03 — Cross-Platform Secret Vault (`hub_vault.py`)
- Preserves Windows DPAPI (`CryptProtectData`) untouched on `sys.platform == "win32"`.
- Adds a POSIX backend for Linux containers:
  - Encrypts API keys and target credentials with authenticated encryption (AES-256-GCM or Fernet) at `/data/vault.enc` (`0600`).
  - Loads the master key strictly from a Docker Secret (`/run/secrets/ai_primer_vault_key`) or mounted key file outside the image layer — never baked into the image.
  - Keeps existing `redact_secrets()` behavior identical across logs, exports, and Cloud routing.

### SPEC-D04 — Multi-Tier LLM Networking & Auto-Router Continuity
- Runs `hub_auto_router.py` inside the container on loopback (`127.0.0.1:<port>/v1`) with identical routing, Gemini `/v1beta/openai` sanitizer + `thought_signature` caching, synthetic-fixture-aware privacy guardrail, and automatic tool-secret redaction before Cloud escalation.
- Default container LLM endpoints:
  - **LLM 1 (Host GPU):** `http://host.docker.internal:8080/v1` (via `extra_hosts: ["host.docker.internal:host-gateway"]`).
  - **LLM 2 (LAN Ollama, e.g., Dell-Xeon):** `http://192.168.0.16:11434/v1`.
  - **LLM 3 (Cloud Gemini):** Direct HTTPS (or loopback Node relay if needed).

### SPEC-D05 — Host Workspace Mounts & Integrated GitHub Operations
- Host projects mount cleanly under `/workspace` (e.g., `C:\Development:/workspace`) and local GitHub repositories under `/github` (e.g., `C:\Development\GitHub:/github`).
- Bundles native Linux `git` and GitHub CLI (`gh`) inside the image alongside `Skills/github-repo-ops/SKILL.md`.
- `Project Details -> GitHub Repository` supports `Sync to GitHub`, `Secret Audit` (blocking real keys & `>50 MB` files), branch/status inspection, and `gh` CLI workflows (PRs, Issues, and Release uploads).

### SPEC-D06 — Container Image, Non-Root Execution & Compose Profiles
- **Base Image:** Slim Debian/Ubuntu with Python 3.12+, Node.js LTS, `git`, `gh`, `openssh-client`, `curl`, `ca-certificates`, and isolated `cline` CLI.
- **Security:** Dedicated non-root user (`appuser`), strict `.dockerignore` excluding `Data/`, `Software/`, `LocalLLM/`, `Logs/`, `Releases/`, `Archive/`, `*.dpapi`, `*.db`, `*.exe`.
- **Docker Compose Profiles:**
  - `default`: `ai-primer-agent` web + PTY + Auto-Router container.
  - `wordpress` (optional): Companion Linux PHP + Xdebug (`:9003`), MariaDB, and WP-CLI replacing Windows XAMPP.
  - `searxng` (optional): Local private web-search backend if LAN SearXNG is not used.

### SPEC-D07 — Network Exposure & Optional Authentication
- Defaults to binding strictly to **`127.0.0.1:8765`** on local workstations.
- Supports explicit LAN binding (`0.0.0.0:8765`) for trusted home/lab servers (e.g., Dell-Xeon `192.168.0.16`), paired with a required access token / basic-auth gate or reverse proxy (Caddy/Nginx + TLS).

### SPEC-D08 — Platform Capability Matrix (Desktop vs. Docker)
- **Both Editions:** Multi-LLM Auto-Router, Embedded Cline, Plan/Act & Show Thinking, Web Search ON/OFF, Project Explorer, Unified Tasks/Errors/Enhancements, `Send to Cline`, Git & GitHub CLI (`gh`), Cross-OS SSH/Linux/macOS admin, Python/PHP/Node/C++/WordPress, Agent Skills.
- **Windows Portable EXE Only:** Local AMD Vulkan `llama-server` management, Excel VBA COM automation, Windows `mstsc.exe` GUI RDP, and GitHub Desktop GUI launcher.

