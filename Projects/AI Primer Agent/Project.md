# Project: AI Primer Agent (`C:\Development\AI\AI Agents\AI Primer Agent`)

<!-- HUB:META:START -->
- **Project Name:** AI Primer Agent
- **Platform:** IT Services
- **Project Folder:** `C:\Development\AI\AI Agents\AI Primer Agent`
- **Description:** Workspace root (`C:\Development\AI\AI Agents\AI Primer Agent`) hosting the single-edition portable **AI Primer Agent** desktop application (synced cleanly for GitHub Desktop at `C:\Development\GitHub\AI-Primer-Agent`):
- **Cline Session ID:** `1798823505898_nskpi`
- **Last Updated:** 2027-01-02
<!-- HUB:META:END -->

## Context Restoration Prompt

Workspace root (`C:\Development\AI\AI Agents\AI Primer Agent`) hosting the single-edition portable **AI Primer Agent** desktop application (synced cleanly for GitHub Desktop at `C:\Development\GitHub\AI-Primer-Agent`):
- **`AI Primer Agent` (8-module `bin\` architecture: `models.py`, `storage.py`, `mcp.py`, `llm.py`, `cline.py`, `workspace.py`, `ui_views.py`, `app.py`; automated test suite under `tests\`; root `AI_Primer_Agent.exe` + `QUICKSTART.txt`, scripts under `Scripts\`):** Single-window, **tabless** Core UI (`app.nb is None`) backed by a clean **6-table SQLite 3.7+ Core DB** (`Data\hub.db`, schema v5: `projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements` — all `*_at` columns stored as sortable `REAL` float Unix timestamps, `status_at` immediately after `status` with automatic status-change updates, zero `is_deleted`/`deleted_at` columns, using `status = 'Deleted'` to permanently hide deleted rows from the UI). Opens directly into the Embedded **Cline** Console with enforced startup defaults (**Web Search ON**, **Plan mode Green**, **Show Thinking ON**, **LocalLLM Auto-Start**), **`Plan` (Green `#1e7a46`) / `Act` (Amber `#d97706`)** slider synced bidirectionally with `Software\Cline\data\settings\global-settings.json` + live `VK_TAB`, 1-click **`Verify Plan (Cloud)`** in Plan mode, folder-first **`Open Project`** (auto-creating cross-OS Project Junctions/Symlinks in `Projects\`), **`Project Explorer`**, **`New Task`** (multi-Project-Type connectors), and **`New Cline Session`**.
- **`Active Project` Inline Header, LLMs-Only List (`+ Add LLM`, Max 3), Website URL `Browse` & Cline Right-Pane Inline `Task / Issue` Editor (`bin\app.py`, `bin\cline.py`, `bin\workspace.py`):** Header shows inline segments (`<Project Name> [<Project Type>] | <Project Folder> [Browse] | <Hostname (IP)> [| <Website URL> [Browse]] [| Task: <Title>]`) with **`+ Add LLM`** positioned in the bottom-right footer bar directly to the left of the `▲`/`▼` collapse toggle (enabled while `< 3` LLMs are listed and disabled at 3); the `LLMs`/`Tasks` toggle is withdrawn so the panel exclusively lists up to **3** LLM Servers/Models (`LLM 1`–`LLM 3` + `LocalLLM` Start/Stop toggle) with auto-sized vertical height (1–3), prominent bold blue pill-styled **`Chat UI`** links (`Chat URL:` above `API URL:` in `Setup`), polled silently every **30 seconds** strictly in-place (zero flicker). On the Cline UI form, selecting **`Task / Issue`** in the **`Right Pane:`** dropdown (or clicking the `Task:` header) mounts `EmbeddedTaskPane` for inline viewing, switching, editing (`Type`, `Priority`, `Status`, `Title`, `Details / Description`, `How to Check / Test`), and saving the active Task/Issue while preserving per-Task Cline sessions in `<Task Folder>\cline_session\`.
- **LocalLLM Preset Router (`Qwen4`), LAN Lock, Context Ceiling & Unload-Before-Load (`bin\llm.py`, `bin\workspace.py`):** Uses `LocalLLM\llama\llama-server.exe` (`b13331`+) in `--models-preset --models-max 1 --models-autoload` router mode (`LocalLLM\models_preset.ini`) advertising all root & subfolder/sharded GGUFs; allows model switching on **localhost** (always unloading active models first) and **Cloud** while locking **LAN** server models read-only. Passive health probes clamp live server context (`_LIVE_CTX_CACHE`) to `min(live_ctx, configured_ctx)` so an Ollama server advertising 262k/1M cannot disable compaction above the configured `hub.db` window.
- **Unified Portable Authoritative Docs MCP (`docs-hub`, 11 Zero-Auth Repos — `bin\mcp.py`, `Data\mcp_docs_registry.json`):** Pure-stdlib, AV-safe (`curl.exe --ssl-no-revoke`) stdio MCP covering `microsoft-learn` (live Streamable HTTP MCP), `ietf-rfc`, `apple-docs`, `context7`, `tldr-docs`, `cve-intel` (NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE/ATT&CK), `wordpress-docs`, `python-docs`, `php-docs`, `linux-archwiki`, and `mdn-docs`, synchronized with the Console **Web Search ON/OFF** toggle.
- **`Project Explorer`, Key Field Locking, User-Friendly `Project Summary & Options`, OS-Aware Workspace `Connections` vs. `Services`, Remote Open Interpreter Deployment, Plain-English Cascading `Skills -> Tools -> Templates`, Merged `Task / Error / Enhancement` Form & `Send to Cline` (`bin\ui_views.py`, `bin\workspace.py`, `bin\mcp.py`, `bin\cline.py`):** Master-detail hierarchy tree (`ProjectSetup.Treeview` with crisp 16×16 native icons, distinct `Connection:` and `Service:` Workspace child nodes), symmetric 2×4 uniform left-pane buttons, unified 4-column `Project Details` with multi-line word-wrapped `Project Summary & Options` and integrated **`GitHub Repository`** controls, dedicated OS- and local/remote-aware **`Connections:`** section cleanly separated from running **`Services:`**, 1-click **`Deploy Open Interpreter`** workflow (`oi_deploy_workspace` MCP tool), plain-English cascading `Skills -> Tools -> Templates` dropdowns, automatic locking of key Project & Workspace identity fields once active Tasks exist, and full-space dynamic Details card (`Task` / `Error` / `Enhancement`) with DPI-aware uniform buttons including **`Send to Cline`**.
- **Integrated GitHub Repository Management (`bin\workspace.py`, `Scripts\sync_to_github.ps1`, `Software\GitHubCLI\`, `Skills\github-repo-ops\`):** Built-in portable Git + GitHub CLI (`gh`) + GitHub Desktop integration, automated secret & >50 MB pre-push auditing, junction-safe workspace-to-GitHub-Desktop syncing, and per-project `github_repo_url` / `github_local_dir` tracking in SQLite `projects`.
- **Auto-Router, Zero-Restart Live LLM Switching, Strict `Auto Select` OFF Pinning, `Verify Plan (Cloud)`, Tolerant Auto-Issue Deduplication & Zero-Leak `_MEI*` Cleanup (`bin\llm.py`, `bin\workspace.py`, `bin\cline.py`, `bin\app.py`):**
  - KV-cache sticky Local-first routing, chunked sticky compaction (`low_ratio=0.52`, preserving ≥14 recent turns + Act/Plan mode & edited-files digest), per-tool-result size cap (`trim_oversized_local_tool_outputs`) + short-session watermark compaction, Local/LAN unused multi-agent tool pruning, `StreamLoopGuard`, and clean SSE `"finish_reason": "stop"` + `data: [DONE]` termination on upstream timeout after early keepalive headers (`sse_sent_ref`).
  - **Strict `Auto Select` OFF Pinning:** When `Auto Select` is disabled, never switches or fails over to any other LLM under any circumstance (preserving manual selection even if offline/loading/disabled) and returns clear `[Auto Select is OFF]` guidance.
  - **Zero-Restart Mid-Session LLM Hot-Switching & 1-Click `Verify Plan (Cloud)`:** Switching between LLM 1 / LLM 2 / LLM 3 / Auto Select updates the loopback Auto-Router live without restarting Embedded Cline (and syncs `_conv_id` before any fallback restart); **Verify Plan (Cloud)** sends a low-token, secret-guarded Plan-mode outline to an online Cloud LLM and renders an inline critique card (`Send Critique to Cline` / `Approve -> Switch to Act`).
  - **Tolerant Multi-Signal Auto-Issue Deduplication (`extract_issue_signature`, `compare_issue_signatures`, `deduplicate_project_issues`):** Strips ANSI/cursor glyphs, volatile numbers/timestamps/URLs/paths, and routing prefixes, enforces conflict vetoes across distinct error codes/families, blends stemmed token/3-gram/sequence similarity, updates `occurrence_count` + `Recurrence History` on matching open Issues, and opens fresh Issues only after a prior Issue is fixed/closed.
- **Pre-Flight Spurious Artifact Hygiene, Single Unified `AI_Primer_Agent.exe` & Self-Updater (`bin\workspace.py`, `bin\ui_views.py`, `bin\app.py`, `Scripts\build_exe.ps1`):** `scan_spurious_artifacts()` + `sync_project_ignore_files()` (`.clineignore`, `.gitignore`, `.ignore`); built-in First-Run Setup (`needs_first_run_setup()`); automatic GitHub update checks + atomic `.exe` self-swap; 8 Project Types, 11 3rd-party tools under `Software\`, `LocalLLM\` at root, and 28+ silent open-standard Agent Skills (`Skills\`).
- Security & Quality Invariants: PowerShell 5.1 ASCII-safe scripts; non-destructive scaffolding; zero plaintext secrets in Markdown/JSON/SQLite/logs/GitHub repos (all secrets strictly in Windows DPAPI `Data\vault.dpapi` and ephemeral DPAPI XMLs); antivirus-safe operation alongside Kaspersky untouched; 100% pass on `ruff`, `mypy`, `pytest` (`31` tests across `test_storage.py`, `test_mcp.py`, `test_issue_dedup.py`), `tests\test_llm_transport.py` (`13/13`), and `Software\Thonny\python.exe -u tests\test_dev_hub.py --offline-only` (`TEST-01`–`TEST-15` + 68-test silent Regression Pack) before every release.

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
| 2 | LAN Server (Dell-XEON) | LAN | openai | qwen3.8-flash-next:q8_0 | http://192.168.0.16:11434/v1 | Yes |
| 3 | Cloud (Google Gemini) | Cloud | gemini | gemini-4-neon |  | Yes |
<!-- HUB:LLM:END -->

## Specifications & Licensing

Full numbered specifications (`SPEC-01`–`SPEC-69`), task logs (`Tasks\` & `Projects\AI Primer Agent\Tasks\`), verification matrix (`TEST-01`–`TEST-15` Core Suite + `13` HTTP/1.1 Transport Tests + `31` `pytest` Unit Tests + `68`-test silent Regression Pack), and MIT License are maintained in:
- [`LICENSE`](LICENSE)
- [`Specifications.md`](Specifications.md) (synced with [`Projects/AI Primer Agent/Specifications.md`](Projects/AI%20Primer%20Agent/Specifications.md))
- [`Testing.md`](Testing.md) (synced with [`Projects/AI Primer Agent/Testing.md`](Projects/AI%20Primer%20Agent/Testing.md))
- [`README.md`](README.md) (synced with [`Projects/AI Primer Agent/README.md`](Projects/AI%20Primer%20Agent/README.md))
