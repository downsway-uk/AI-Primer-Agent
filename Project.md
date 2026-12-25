# Project: AI Primer Agent (`C:\Development\AI\AI Agents\AI Primer Agent`)

<!-- HUB:META:START -->
- **Project Name:** AI Primer Agent
- **Platform:** Python
- **Project Folder:** `C:\Development\AI\AI Agents\AI Primer Agent`
- **Description:** Workspace root (`C:\Development\AI\AI Agents\AI Primer Agent`) hosting the single-edition portable **AI Primer Agent** desktop application (synced cleanly for GitHub Desktop at `C:\Development\GitHub\AI-Primer-Agent`):
- **Cline Session ID:** `1797668417441_ybukr`
- **Last Updated:** 2026-12-25
<!-- HUB:META:END -->

## Context Restoration Prompt

Workspace root (`C:\Development\AI\AI Agents\AI Primer Agent`) hosting the single-edition portable **AI Primer Agent** desktop application (synced cleanly for GitHub Desktop at `C:\Development\GitHub\AI-Primer-Agent`):
- **`AI Primer Agent` (`bin\dev_hub.py`, root `AI_Primer_Agent.exe` + `QUICKSTART.txt`, scripts under `Scripts\`):** Single-window, **tabless** Core UI (`app.nb is None`) backed by a clean **6-table SQLite 3.7+ Core DB** (`Data\hub.db`, schema v4: `projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements`). Opens directly into the Embedded **Cline** Console with enforced startup defaults (**Web Search ON**, **Plan mode Green**, **Show Thinking ON**, **LocalLLM Auto-Start**), **`Plan` (Green `#1e7a46`) / `Act` (Amber `#d97706`)** slider synced bidirectionally with `Software\Cline\data\settings\global-settings.json` + live `VK_TAB`, folder-first **`Open Project`** (auto-creating cross-OS Project Junctions/Symlinks in `Projects\`), **`Project Explorer`**, **`New Task`** (multi-Project-Type connectors), and **`New Cline Session`**.
- **`Active Project` Full Caption, `+ Add LLM` (Max 3) with Auto-Sized Height, `LLMs` / `Tasks` Toggle, Per-Task Cline Sessions & Zero-Flicker Health Polling (`bin\dev_hub.py`, `bin\hub_backend.py`):** Header shows full Project details (`<Project Name> [<Project Type>] | <Root Folder> | <URL or Service:Port> [| Task: <Title>]`) plus **`+ Add LLM`** (shown in `LLMs` mode, enabled while `< 3` LLMs are listed and disabled at the maximum of 3), **`LLMs` / `Tasks`** toggle (with optional **`Show Closed`** checkbox) and **`Browse`** button (removing the redundant `Project:` list row). `LLMs` mode lists up to **3** LLM Servers/Models (`LLM 1`–`LLM 3` + `LocalLLM` Start/Stop toggle) with the list panel's vertical height automatically sized to match the exact number of displayed LLMs (1–3), prominent bold blue pill-styled **`Chat UI`** links (`Chat URL:` above `API URL:` in `Setup`), polled silently every **30 seconds** strictly in-place (zero flicker). `Tasks` mode lists Project Tasks so selecting any Task loads/resumes its own Cline session history stored portably inside `<Task Folder>\cline_session\` (auto-snapshotted on turn completion, Task/project switch, and close; excluded from GitHub & search).
- **LocalLLM Preset Router (`Qwen4`), LAN Lock & Unload-Before-Load (`bin\hub_portable_llm.py`, `bin\hub_backend.py`):** Uses `LocalLLM\llama\llama-server.exe` (`b13331`+) in `--models-preset --models-max 1 --models-autoload` router mode (`LocalLLM\models_preset.ini`) advertising all root & subfolder/sharded GGUFs; allows model switching on **localhost** (always unloading active models first) and **Cloud** while locking **LAN** server models read-only.
- **Unified Portable Authoritative Docs MCP (`docs-hub`, 11 Zero-Auth Repos — `bin\hub_docs_mcp.py`, `bin\verify_docs_mcp.py`, `Data\mcp_docs_registry.json`):** Pure-stdlib, AV-safe (`curl.exe --ssl-no-revoke`) stdio MCP covering `microsoft-learn` (live Streamable HTTP MCP), `ietf-rfc`, `apple-docs`, `context7`, `tldr-docs`, `cve-intel` (NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE/ATT&CK), `wordpress-docs`, `python-docs`, `php-docs`, `linux-archwiki`, and `mdn-docs`, synchronized with the Console **Web Search ON/OFF** toggle.
- **`Project Explorer`, Key Field Locking, User-Friendly `Project Summary & Options`, OS-Aware Workspace `Connections` vs. `Services`, Remote Open Interpreter Deployment, Plain-English Cascading `Skills -> Tools -> Templates`, Merged `Task / Error / Enhancement` Form & `Send to Cline` (`bin\hub_console_setup_ui.py`, `bin\hub_capabilities.py`, `bin\hub_open_interpreter.py`, `bin\hub_template_engine.py`):** Master-detail hierarchy tree (`ProjectSetup.Treeview` with crisp 16×16 native icons, distinct `Connection:` and `Service:` Workspace child nodes), symmetric 2×4 uniform left-pane buttons, unified 4-column `Project Details` with multi-line word-wrapped `Project Summary & Options` (auto-formatting long delimited strings into readable bulleted lines, plain-English option labels `Project Focus Areas`, `Auto-Setup Tools`, `Package as Standalone Windows App`, `Build Windows App (.exe)`, `Code Editor`) and integrated **`GitHub Repository`** controls, dedicated OS- and local/remote-aware **`Connections:`** section on `Workspace Details` (Windows WinRM/WinRM HTTPS/RDP/SSH/Open Interpreter; Linux SSH/xRDP/VNC/Open Interpreter; macOS SSH/VNC/Open Interpreter; Local PowerShell/Terminal/Open Interpreter) cleanly separated from running **`Services:`** (HTTP/HTTPS web servers, databases, WordPress, Docker, Proxmox VE), 1-click **`Deploy Open Interpreter`** workflow (probe, dry-run preview, remote WinRM / SSH+SCP deployment + `oi_deploy_workspace` MCP tool), plain-English `Skills, Tools and Templates` dropdowns with dynamic cascading filtering (`Active Skill -> Tools` and `Active Skill + Active Tool -> Templates`), automatic locking of key Project & Workspace identity fields once active Tasks exist, and full-space dynamic Details card (`Task` / `Error` / `Enhancement`) with DPI-aware uniform buttons including **`Send to Cline`**.
- **Integrated GitHub Repository Management (`bin\hub_github.py`, `Scripts\sync_to_github.ps1`, `Software\GitHubCLI\`, `Skills\github-repo-ops\`):** Built-in portable Git + GitHub CLI (`gh`) + GitHub Desktop integration, automated secret & >50 MB pre-push auditing, junction-safe workspace-to-GitHub-Desktop syncing, and per-project `github_repo_url` / `github_local_dir` tracking in SQLite `projects`.
- **Auto-Router, Chunked KV-Cache Compactor, `StreamLoopGuard`, Clean Close & Zero-Leak `_MEI*` Cleanup (`bin\hub_auto_router.py`, `bin\hub_router_guards.py`, `bin\hub_paths.py`, `bin\hub_embedded_cline.py`):** KV-cache sticky Local-first routing, chunked sticky compaction (`low_ratio=0.52`, preserving ≥14 recent turns + deterministic Act/Plan mode & edited-files digest with locked KV-cache prefix across follow-up turns), Local/LAN unused multi-agent tool pruning (`team_*`, `spawn_agent`, `ux_verifier`), `StreamLoopGuard`, AutoSelect Yes/No switch confirmation, Gemini `/v1beta/openai` sanitizer & `thought_signature` caching, HTTP 4xx/5xx/timeout failover, context-aware regex/fixture privacy guardrail & tool-secret redaction, dual-mirrored `cline_YYYYMMDD_HHMMSS.log`, clean window close with LocalLLM shutdown prompt (even while loading), and `isolated_child_dll_dir()` + automatic temp/`_MEI*` cleanup.
- **Pre-Flight Spurious Artifact Hygiene & Lean Platform-Scoped Project Templates (`bin\hub_projects.py`, `bin\hub_project_wizard_ui.py`, `Templates\*`):** `scan_spurious_artifacts()` flags pre-existing non-code distractions (transcripts, binaries, shortcuts, Office/PDF docs, stray notes, stale folders) in `InlineOpenCreateProjectForm` with checkboxes and optional non-destructive move to `docs\reference\`; `sync_project_ignore_files()` generates `.clineignore`, `.gitignore`, and `.ignore` in sync; all 8 platform templates ship compact `## Quick State` headers, fast-startup `.clinerules`, and platform-scoped `HUB:CROSS_OS_OPS` blocks.
- **Single Unified `AI_Primer_Agent.exe` with Built-In First-Run Bootstrap (`bin\hub_setup_ui.py`, `bin\hub_llm_discovery.py`, `bin\dev_hub.py`, `Scripts\build_exe.ps1`):** Dispenses with `Releases\` and any separate setup binary. Root holds `AI_Primer_Agent.exe` + `QUICKSTART.txt`, while all workspace scripts live under `Scripts\`. On first run in any folder (`needs_first_run_setup()`), `AI_Primer_Agent.exe` automatically uses its execution folder as the default root, downloads required core tools (`Software\`), auto-detects running localhost/LAN LLM servers (ARP-neighbor safe probing), requires configuring `LLM 1` (existing server, deployed `LocalLLM` + Hugging Face / URL GGUF model download, or Cloud API key in DPAPI), initializes `<AppRoot>` itself as the default `IT Services` Project (auto-ignoring `Software/`, `Data/`, `LocalLLM/`), and transitions seamlessly into the main Console (where `LLM 2` / `LLM 3` can be added anytime).
- Supports **8 Project Types** (`IT Services`, `WordPress & Websites`, `Python`, `PowerShell`, `PHP`, `C / C++`, `Excel VBA`, `C# / VB.NET`) with embedded Core **IT Services**, integrated **`remote-ops`** (SSH+Bash / PowerShell / RDP) & **`open-interpreter`** (Cline ↔ Target `interpreter exec`) MCP bridges, profile-driven onboarding & optional stripped Child `.exe` builder (`Scripts\build_child_exe.ps1`), all 11 3rd-party tools under `Software\`, `LocalLLM\` at root, and 28 silent open-standard Agent Skills (`Skills\`). Deprecated Pro/Lite modules & tables live in `Archive\Pro_Edition_Deprecated\`.
- Security & Quality Invariants: PowerShell 5.1 ASCII-safe scripts; non-destructive scaffolding; zero plaintext secrets in Markdown/JSON/SQLite/logs/GitHub repos (all secrets strictly in Windows DPAPI `Data\vault.dpapi` and ephemeral DPAPI XMLs); antivirus-safe operation alongside Kaspersky untouched; 100% pass on `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only` (`TEST-01`–`TEST-15` + 66-test silent Regression Pack) before every release.

<!-- HUB:FOLDERS:START -->
## Active Folders
1. **Project Folder:** `C:\Development\AI\AI Agents\AI Primer Agent`
<!-- HUB:FOLDERS:END -->

<!-- HUB:TARGETS:START -->
## Active Targets

| Slot | Alias | OS | Protocol | Host | Port | Working Folder |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| - | *(none)* | - | - | - | - | - |
<!-- HUB:TARGETS:END -->

<!-- HUB:LLM:START -->
## Hub LLM Configuration
*(AI Primer Agent coding LLM slots — distinct from any target application's own LLM configuration.)*

| Slot | Server Name | Tier | Provider | Model | Base URL | Enabled |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| 1 | Portable LLM (llama-server :11438) | Local | openai | Qwen4-35B-A3B-UD-Q4_K_XL | http://127.0.0.1:11438/v1 | Yes |
| 2 | LAN Server (Dell-XEON) | LAN | openai | qwen3.8-flash-next:ud-q4_k_xl | http://192.168.0.16:11434/v1 | Yes |
| 3 | Cloud (Google Gemini) | Cloud | gemini | gemini-4-neon |  | Yes |
<!-- HUB:LLM:END -->

## Specifications & Licensing

Full numbered specifications (`SPEC-01`–`SPEC-56`), task logs (`Projects\AI Primer Agent\Tasks\`), verification matrix (`TEST-01`–`TEST-15` Core Suite + 66-test silent Regression Pack), and MIT License are maintained in:
- [`LICENSE`](LICENSE)
- [`Specifications.md`](Specifications.md) (synced with [`Projects/AI Primer Agent/Specifications.md`](Projects/AI%20Primer%20Agent/Specifications.md))
- [`Testing.md`](Testing.md) (synced with [`Projects/AI Primer Agent/Testing.md`](Projects/AI%20Primer%20Agent/Testing.md))
- [`README.md`](README.md) (synced with [`Projects/AI Primer Agent/README.md`](Projects/AI%20Primer%20Agent/README.md))
