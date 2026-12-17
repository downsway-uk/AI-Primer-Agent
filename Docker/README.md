# AI Primer Agent — Docker Web Edition (Draft Proposal / Option 1)

> **Status:** High-Level Proposal & Draft Project Contract (No implementation code or Docker build yet).
> **Parent Project:** [`AI Primer Agent`](../README.md) (`C:\Development\AI\AI Agents\AI Primer Agent`)
> **Living Project Files:** [`Project.md`](Project.md) | [`Specifications.md`](Specifications.md) | [`Testing.md`](Testing.md) | [`Docker_Compose_and_Hosting.md`](Docker_Compose_and_Hosting.md)

---

## Vision (Option 1 — Docker Web Edition)

Package **AI Primer Agent** as a portable, cross-platform **Linux Docker container** exposing a responsive **Browser Web UI + `xterm.js` WebSocket Terminal** while reusing ~80% of the existing Python backend (`bin/hub_auto_router.py`, `bin/hub_db.py`, `bin/hub_github.py`, `bin/hub_playbooks.py`, `bin/hub_projects.py`, `bin/hub_skills.py`, `bin/hub_web_search.py`, `Skills/`, and `Projects/Templates/`).

This enables two seamless deployment modes from a single image:
1. **Local Workstation (Docker Desktop on Windows/macOS/Linux):** Mount local project folders (`-v C:\Development:/workspace`), connect to your local GPU LLM (`http://host.docker.internal:8080/v1`), LAN Ollama (`http://192.168.0.16:11434/v1`), and Cloud Gemini, and use **AI Primer Agent** in any browser (`http://127.0.0.1:8765`).
2. **LAN Server Deployment (e.g., Dell-Xeon `192.168.0.16`):** Run **AI Primer Agent** directly beside Ollama and SearXNG so any desktop, laptop, or tablet on the LAN can access the full Console, `Project Explorer`, and Embedded Cline terminal in a browser.

---

## High-Level Architecture

```text
+-----------------------------------------------------------------------------+
| Browser Client (Desktop / Laptop / Tablet)                                  |
|  - Single-Window Web UI (Active Project Strip, LLM Health, Plan/Act,        |
|    Show Thinking, Web Search, Project Explorer + Task/Error/Enhancement)    |
|  - Embedded Cline Interactive Terminal (xterm.js over WebSocket)            |
+------------------------------------+----------------------------------------+
                                     | HTTP/REST + WebSocket (Port 8765)
+------------------------------------v----------------------------------------+
| Docker Container: ai-primer-agent (Linux, Python 3.12+ & Node.js LTS)       |
|  - Web/API Host (bin/web_hub.py)  <-- Thin adapter replacing Tkinter UI     |
|  - Linux PTY Host                 <-- Replaces Win32 conhost.exe embedding  |
|  - Reused Core Python Modules     <-- hub_auto_router, hub_db (6-table),    |
|                                       hub_github, hub_skills, hub_playbooks |
|  - Cross-Platform Secret Vault    <-- Encrypted file + Docker Secret key    |
|  - Bundled Linux CLI Tools        <-- Cline CLI, git, gh, ssh, wp-cli       |
+----+-----------------------+-----------------------+------------------------+
     |                       |                       |
     v                       v                       v
  Bind Mounts           LLM Endpoints           Persistent Volumes
  /workspace/*      LLM 1: host.docker.internal  /data/hub.db
  /github/*         LLM 2: LAN Ollama (:11434)   /data/vault.enc
                    LLM 3: Cloud Gemini          /data/cline_data/
```

---

## Planned Target File Layout (Future Implementation)

```text
Docker/
├── README.md                  # This overview
├── Project.md                 # Requirements, ADRs, roadmap & context restoration
├── Specifications.md          # High-level technical specifications (SPEC-D01..D08)
├── Testing.md                 # Planned verification & test gates (TEST-D01..D08)
├── .clinerules                # Project-specific coding & security rules
├── .clineignore               # Context ignore rules
├── Docker_Compose_and_Hosting.md  # Docker Compose strategy, in-container Compose & registry hosting guide
├── Dockerfile                 # [Planned] Multi-stage slim Linux image
├── docker-compose.yml         # [Planned] Local Desktop + LAN Server profiles
└── web/                       # [Planned] Lightweight HTML/CSS/JS + xterm.js UI
```

---

## Coexistence With Windows Portable Edition

The Docker Web Edition is designed as a **companion packaging target** sharing the same core Python modules and SQLite schema — **not** a replacement for `AI_Primer_Agent.exe` / `AI_Primer_Agent_Setup.exe` on Windows (which remains preferred for Windows-native tasks such as Excel VBA, local AMD RX 9060 XT Vulkan inference, and local Windows RDP `mstsc.exe`).
