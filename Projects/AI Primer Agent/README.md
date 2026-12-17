# AI Primer Agent — Portable AI Development, GitHub & IT Services Suite

> [!WARNING]
> **Under Construction — Early / Active Development**
>
> This project is actively **under construction** and has not yet reached a stable release. **Errors, rough edges, breaking changes, and missing or incomplete functionality are to be expected at this time.**
>
> - Features, UI layouts, templates, and configuration formats may change without notice.
> - Do **not** rely on this software for unattended or production-critical workflows.
> - Always review AI-proposed code/commands carefully and maintain reliable backups before running actions on local or remote systems.

> **Companion Repository:** Part of the **[AI-Primer](https://github.com/downsway-uk/AI-Primer)** ecosystem (`https://github.com/downsway-uk/AI-Primer-Agent`).
> **License:** Free & Open Source under the **[MIT License](LICENSE)** — provided *"AS IS"* with **no warranty** and **zero liability** (see [License & Disclaimer](#license--disclaimer-no-warranty--zero-liability)).
>
> **Entry Point & Living Project Contracts**
> - **Project Contract:** [`Project.md`](Project.md) & [`Projects/AI Primer Agent/Project.md`](Projects/AI%20Primer%20Agent/Project.md)
> - **Full Functional & Technical Specifications (`SPEC-01`–`SPEC-51`):** [`Specifications.md`](Specifications.md)
> - **Automated Core Test Gate & 66-Test Silent Regression Pack (`TEST-01`–`TEST-15`):** [`Testing.md`](Testing.md) (`bin/test_dev_hub.py`, `bin/hub_regression_runner.py`)
> - **Portable Windows Releases (Included in `Releases/` for 1-Click Download):**
>   - **[Download `AI_Primer_Agent_Setup.exe` (~15.8 MB — Recommended Portable Installer)](Releases/AI_Primer_Agent_Setup.exe?raw=1)**
>   - **[Download `AI_Primer_Agent.exe` (~15.8 MB — Standalone Portable App)](Releases/AI_Primer_Agent.exe?raw=1)**

---

## Get Up & Running in 3 Steps (Windows — Zero Python / Git / Admin Needed)

1. **Download the Installer:** Click **[`AI_Primer_Agent_Setup.exe`](Releases/AI_Primer_Agent_Setup.exe?raw=1)** (~15.8 MB) to download it directly (or clone/Download ZIP of this repo and open `Releases\AI_Primer_Agent_Setup.exe`).
2. **Run the Portable Setup Wizard:** Double-click `AI_Primer_Agent_Setup.exe`, choose any writable folder (e.g., `C:\AI-Primer-Agent`), keep the **Recommended** preset, and click **Install** — it extracts the app, templates, skills, and clean database, then automatically downloads the latest portable runtime tools (Python, Node.js, Cline, LocalLLM, etc.) into that folder without touching your Windows system or requiring Administrator rights.
3. **Launch & Open a Project:** Double-click **`AI_Primer_Agent.exe`** in your install folder, click **Open Project**, pick any new or existing folder, and start working with Cline!

---

## Quickstart: Run, Install, Sync to GitHub, or Build From Scratch

### 1. Fresh Portable Install (Recommended for New Machines)
- Download and run **`AI_Primer_Agent_Setup.exe`** (~15.8 MB, zero Administrator rights required):
  - Stages `AI_Primer_Agent.exe`, `Projects\Templates\`, `Skills\`, `SysAdmin\`, `LICENSE`, `README.md`, and a clean empty 6-table `Data\hub.db` into your chosen portable folder.
  - Downloads and installs the latest upstream release of each selected component (**Recommended** Core + LocalLLM, **Core Only**, or **Full Stack**) with resume/skip support and per-item fault isolation.

### 2. Run Directly (Portable Release — Zero Python Required)
- Launch **`AI_Primer_Agent.exe`** (or **`AI_Primer_Agent.bat`**):
  - Opens directly into a **single-window, tabless Core UI** (`app.nb is None`) backed by a clean **6-table SQLite 3.7+ Core DB** (`Data\hub.db`, schema v4: `projects`, `workspaces`, `tasks`, `llms`, `settings`, `enhancements`).
  - **Enforced Startup Defaults:** `Web Search` **ON**, Cline **`Plan`** mode (Green), `Show Thinking` **ON**, and automatic `LocalLLM` startup.
  - **Console Toolbar:** `LLM` selector, `Web Search:` toggle, `Show Thinking:` toggle (10pt Deep Navy pulsing progress), **`Plan` (Green) / `Act` (Amber)** slider synced bidirectionally with `Software\Cline\data\settings\global-settings.json` + live `VK_TAB`, folder-first **`Open Project`** (auto-creating cross-OS Project Junctions/Symlinks inside `Projects\` for external folders), **`Project Explorer`**, **`New Task`**, and **`New Cline Session`**.
  - **`Active Project` Strip:** Displays `<Project Name> [<Project Type>]` plus `<URL>` or `<Service>:<Port>` / `<Workspace (host/IP)>`, the **`Project:`** root folder row (+ uniform `Browse`), and live LLM rows (`LLM 1`, `LLM 2`, `LLM 3`, `LocalLLM` Start/Stop) with prominent clickable blue **`Chat UI ↗`** pill badges (and `Chat URL:` above `API URL:` in `Change LLM`), auto-polled every **30 seconds** strictly in-place (zero flicker), with a bottom-right `▲`/`▼` collapse toggle.
  - **`Project Explorer`** (`bin\hub_console_setup_ui.py`): Unified hierarchy tree (`Project`, `Workspace`, `Service`, `Folder`, `Task`, `Error`, `Enhancement`, `Hidden`), symmetric 2×4 uniform buttons, optional `Application Description` + dynamic runtime/test pick-lists + integrated **`GitHub Repository`** management (`Sync to GitHub`, `Secret Audit`, `GitHub Desktop`), and a full-space dynamic Details card (`Task` / `Error` / `Enhancement`) with **`Send to Cline`** (exports `.md` + `.json`, switches to **`Plan`** mode, switches to Embedded Cline view, and auto-submits).

### 3. Run From Source (Zero External `pip` Dependencies)
```powershell
& '.\Software\Thonny\python.exe' '.\bin\dev_hub.py'
```

### 4. Build Paired Portable Releases (`AI_Primer_Agent.exe` + Online `AI_Primer_Agent_Setup.exe`)
Building via `build_exe.ps1` compiles, clean-folder smoke-tests, and packages both `Releases\AI_Primer_Agent.exe` and `Releases\AI_Primer_Agent_Setup.exe` in ~22 seconds:
```powershell
& '.\build_exe.ps1'
```

### 5. Sync Clean Source to GitHub Desktop (`C:\Development\GitHub\AI-Primer-Agent`)
```powershell
& '.\sync_to_github.ps1' -OpenDesktop
```

### 6. Verify Installation (Pre-Release Gate & 66-Test Silent Regression Pack)
```powershell
& '.\Software\Thonny\python.exe' -u '.\bin\test_dev_hub.py' --offline-only
```

---

## Architecture Highlights
- **Single-Window Tabless Core Product (`Console` + `Project Explorer` + Unified `Task / Error / Enhancement` & `GitHub Repository` Workflows):** 35 active pure-stdlib Python modules (`bin\` + `SysAdmin\bin\`); deprecated Pro/Lite modules live in `Archive\Pro_Edition_Deprecated\` (excluded from GitHub).
- **Decluttered Root (`Software\` vs `LocalLLM\`):** All 11 bundled 3rd-party tools (`Cline`, `DebugTools`, `ExcelCLI`, `Git`, `GitHubCLI`, `NodeJS`, `OpenSSH`, `Python`, `Thonny`, `WP-CLI`, `XAMPP`) live under `<APP_ROOT>\Software\`, while `LocalLLM\` (`llama-server.exe` b13331+ with `Qwen4` support + `models\` + `models_preset.ini`) stays directly at `<APP_ROOT>\LocalLLM\`.
- **Multi-Model LocalLLM Preset Router, LAN Lock & Unload-Before-Load (`bin\hub_portable_llm.py`, `bin\hub_backend.py`):** Launches `llama-server` in `--models-preset --models-max 1 --models-autoload` router mode exposing all root & subfolder/sharded GGUFs; allows model switching on **localhost** (always unloading active model(s) before loading the new one) and **Cloud** slots while locking **LAN** server models read-only.
- **Unified Portable Authoritative Documentation MCP (`docs-hub`, 11 Zero-Auth Repos — `bin\hub_docs_mcp.py`, `Data\mcp_docs_registry.json`):** Pure-stdlib, AV-safe (`curl.exe --ssl-no-revoke`) stdio MCP covering `microsoft-learn` (live Streamable HTTP MCP), `ietf-rfc`, `apple-docs`, `context7`, `tldr-docs`, unified `cve-intel` (NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE/ATT&CK), `wordpress-docs`, `python-docs`, `php-docs`, `linux-archwiki`, and `mdn-docs`, synchronized with the Console **Web Search ON/OFF** air-gap toggle.
- **Integrated GitHub Project Management (`bin\hub_github.py`, `Software\GitHubCLI\bin\gh.exe`, `Skills\github-repo-ops\`):** Portable Git + GitHub CLI (`gh`) + GitHub Desktop integration with automated secret & >50 MB pre-push blocking and junction-safe mirroring.
- **8 Project Types & Embedded Core `IT Services`:** `IT Services` (localhost + remote SSH, WinRM, RDP `:3389`, WordPress/log/software ops), `WordPress & Websites`, `Python`, `PowerShell`, `PHP`, `C / C++`, `Excel VBA`, and `C# / VB.NET`, with multi-type Task connector supplementing, external Project Junctions/Symlinks, and 26 silent open-standard Agent Skills (`Skills\`).
- **100% Isolated Bundled Portable Cline (`Software\Cline\`) & Unified AV-Safe Web Search (`bin\hub_web_search.py`):** Completely isolated from `%USERPROFILE%\.cline`; foreground-only `Ctrl+C`/`Ctrl+V` Win32 hook; dual-mirrored datetime-stamped `cline_YYYYMMDD_HHMMSS.log` captures (`<Active Project>\Logs\` AND `<APP_ROOT>\Logs\`); Web Search OFF disables all web/browser/docs MCPs for strict air-gapping.
- **In-Process OpenAI-Compatible Auto-Router (`bin\hub_auto_router.py`, `bin\hub_router_guards.py`) & Ollama Schema Normalizer (`bin\hub_mcp_schema_proxy.py`):** `<5 MB` RAM loopback proxy with KV-cache sticky Local-first routing, chunked KV-cache sticky auto-compaction (preserving ≥14 recent turns + deterministic Act/Plan mode & edited-files digest), Local/LAN unused multi-agent tool pruning, `StreamLoopGuard`, explicit Yes/No confirmation before switching LLMs in `AutoSelect`, context-aware escalation & failover on any HTTP 4xx/5xx/timeout, Gemini `/v1beta/openai` sanitizer & `thought_signature` caching, context-aware privacy guardrail + automatic tool-secret redaction before Cloud escalation, and `Show Thinking` stream filter.
- **Pre-Flight Spurious Artifact Hygiene & Lean Project Templates (`bin\hub_projects.py`, `bin\hub_project_wizard_ui.py`, `Projects\Templates\*`):** Scans existing folders during project onboarding for distracting non-code artifacts (transcripts, binaries, shortcuts, Office/PDF docs, stray notes, stale folders), lets the user confirm exclusions or move reference docs into `docs\reference\`, syncs `.clineignore` + `.gitignore` + `.ignore` together, and generates compact `## Quick State` headers & platform-scoped `.clinerules`.
- **Clean Shutdown, Zero-Leak Temp / `_MEI*` Cleanup & Strict Secret Isolation:** Closing the window cleanly stops Cline, prompts whether to stop running/loading `LocalLLM`, isolates child processes from PyInstaller's `SetDllDirectoryW(sys._MEIPASS)` lock, and removes temporary/stale `_MEI*` folders automatically. Works alongside Kaspersky untouched; all secrets stay strictly in per-user Windows DPAPI (`Data\vault.dpapi` and ephemeral DPAPI XMLs). PuTTY/Plink and VSCodium are retired.

---

## License & Disclaimer (No Warranty / Zero Liability)

**AI Primer Agent** is free and open-source software licensed under the **[MIT License](LICENSE)** (`Copyright (c) 2026 downsway-uk`).

**IMPORTANT — NO WARRANTY & ZERO LIABILITY:**
- This software is provided **"AS IS"**, without warranty of any kind, express or implied, including but not limited to the warranties of merchantability, fitness for a particular purpose, accuracy, or non-infringement.
- To the **fullest extent permitted by applicable law** (including under the laws of England & Wales / the United Kingdom and any other jurisdiction), the author(s) and copyright holder(s) accept **zero liability** for any direct, indirect, incidental, special, exemplary, or consequential damages, data loss, system disruption, security exposure, or third-party costs arising from the use, misuse, or inability to use this software.
- **User Responsibility for AI-Assisted Actions:** AI models and autonomous coding/SysAdmin agents can generate inaccurate code, commands, or configuration changes. You are solely responsible for reviewing all proposed actions, verifying outputs, maintaining reliable backups, and complying with all applicable laws and organizational policies before running any command or applying any change to local or remote systems.
- **Third-Party Tools & Models:** Optional third-party components downloaded or orchestrated by this software (e.g., Python, Node.js, Git, GitHub CLI, Cline, llama.cpp, XAMPP, local/cloud LLMs) remain subject to their own respective upstream licenses and terms of service.
