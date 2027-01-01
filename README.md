# AI Primer Agent — Portable AI Workspace for IT Administration & Small Projects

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

**AI Primer Agent** is a simple, portable Python wrapper for **[Cline](https://github.com/cline/cline)** intended to make it easy to set up, develop, and deploy small IT System Administration and software projects using free and open-source software. It brings together local or cloud AI models, ready-made project templates, remote administration tools, and GitHub publishing in one straightforward desktop window — without complex installation or Administrator rights.

> **Project Documentation & Direct Download**
> - **Project Overview:** [`Project.md`](Project.md) & [`Projects/AI Primer Agent/Project.md`](Projects/AI%20Primer%20Agent/Project.md)
> - **Detailed Specifications (`SPEC-01`–`SPEC-68`):** [`Specifications.md`](Specifications.md)
> - **Automated Testing & Release Checklist (`TEST-01`–`TEST-15`):** [`Testing.md`](Testing.md)
> - **Portable Windows Download (Single Executable — Built-In First-Run Setup):**
>   - **[Download `AI_Primer_Agent.exe` (~22 MB)](AI_Primer_Agent.exe?raw=1)**

---

## Install on Windows 11, macOS, or Linux

### Windows 11 (No Python, Git, or Admin Rights Required)
**Option 1 — One-Command PowerShell Installer:**
```powershell
irm https://raw.githubusercontent.com/downsway-uk/AI-Primer-Agent/main/install.ps1 | iex
```
Downloads `AI_Primer_Agent.exe` into `%USERPROFILE%\AI-Primer-Agent`, adds a Start Menu shortcut, and launches built-in First-Run Setup.

**Option 2 — Direct Portable Download:**
1. Click **[`AI_Primer_Agent.exe`](AI_Primer_Agent.exe?raw=1)** (~22 MB) and save it into any writable folder (for example, `D:\AI-Primer-Agent`).
2. Double-click **`AI_Primer_Agent.exe`** — on first run it automatically downloads the free open-source tools it needs (Python, Node.js, Git, GitHub CLI, and Cline) into a self-contained `Software\` subfolder, detects or deploys your local AI server (`LocalLLM`) or Cloud API key as **`LLM 1`**, and opens directly into the Console.

---

### macOS (Apple Silicon & Intel) & Linux (Ubuntu / Debian / Fedora / Arch)
**One-Command Installer:**
```bash
curl -fsSL https://raw.githubusercontent.com/downsway-uk/AI-Primer-Agent/main/install.sh | bash
```
- Checks prerequisites (`git`, `python3` with `tkinter` & `venv`, `node`/`npm`) and prints the exact `brew` / `apt` / `dnf` / `pacman` command if anything is missing.
- Clones `https://github.com/downsway-uk/AI-Primer-Agent` into `~/AI-Primer-Agent` (customizable via `--dir <path>`).
- Sets up an isolated Python environment (`Software/venv`) and isolated Cline CLI (`Software/Cline`) without polluting your system packages.
- Creates native launchers:
  - **macOS:** `~/Applications/AI Primer Agent.app`, `AI Primer Agent.command`, and `~/.local/bin/ai-primer-agent`
  - **Linux:** App Menu entry (`~/.local/share/applications/ai-primer-agent.desktop`), `ai-primer-agent.sh`, and `~/.local/bin/ai-primer-agent`

**Manual Source Launch (macOS / Linux):**
```bash
git clone https://github.com/downsway-uk/AI-Primer-Agent.git
cd AI-Primer-Agent
python3 -m venv Software/venv && Software/venv/bin/pip install -r requirements.txt
npm --prefix Software/Cline install cline
Software/venv/bin/python bin/app.py
```

---

## Additional Ways to Run, Build, or Verify

### Run From Source (No Extra Python Packages Required)
```powershell
& '.\Software\Thonny\python.exe' '.\bin\app.py'
```

### Build the Portable Windows Executable
Builds and smoke-tests the single unified `AI_Primer_Agent.exe` directly in the workspace root (with built-in first-run setup):
```powershell
& '.\Scripts\build_exe.ps1'
```

### Sync Clean Source to a GitHub Desktop Folder
```powershell
& '.\Scripts\sync_to_github.ps1' -OpenDesktop
```

### Run the Automated Verification Tests
```powershell
& '.\Software\Thonny\python.exe' -u '.\tests\test_dev_hub.py' --offline-only
```

---

## Architecture Highlights

- **Simple Single-Window Workspace:** Brings together the embedded Cline AI assistant, an **Active Project** status bar, a visual **Project Explorer** (to organize projects, target computers, tasks, error reports, and enhancements), and one-click **Send to Cline** planning in one clean window backed by a small local database.
- **Portable, Self-Contained Layout:** Keeps all supporting open-source tools (Python, Node.js, Git, GitHub CLI, OpenSSH, Cline, and optional web/debugging tools) inside a single `Software\` folder and local AI models in `LocalLLM\`, leaving the rest of Windows untouched and requiring no Administrator rights.
- **Clean Project Setup & Ready-Made Templates:** Supports 8 common project types (`IT Services`, `WordPress & Websites`, `Python`, `PowerShell`, `PHP`, `C / C++`, `Excel VBA`, and `C# / VB.NET`). When you open an existing folder, the setup form automatically identifies non-code clutter (such as old chat logs, Word/PDF documents, shortcuts, and build folders) so you can exclude them from AI searches or move reference documents into `docs\reference\`, keeping the AI focused on real project files.
- **Flexible Local, Network & Cloud AI Models:** Connects to a local AI server running on your own PC (`llama.cpp`), a shared AI server on your local network (such as Ollama), or cloud AI providers (such as Google Gemini). You can start or stop the local AI server with a single switch, hot-switch between LLM 1 / LLM 2 / LLM 3 mid-task without restarting Cline, pin strictly to a chosen LLM when `Auto Select` is OFF (zero automatic switching, with informative messages on failure), or click **Verify Plan (Cloud)** in Plan mode for a low-token, secret-guarded Cloud second opinion before switching to Act mode.
- **Reliable Long Sessions, Tolerant Issue Tracking & Smart Safety Controls:** Automatically caps oversized single tool reads, respects configured Local/LAN context ceilings, summarizes older conversation history while preserving active `Plan`/`Act` mode and edited files, terminates SSE streams cleanly on timeout, deduplicates recurring errors using tolerant multi-signal fingerprinting (updating occurrence history rather than spawning duplicate issues), detects repetitive AI loops, and keeps passwords, API keys, and private keys encrypted locally (using Windows DPAPI) so sensitive data is never sent to cloud AI services.
- **Built-In IT System Administration & Official Documentation Lookup:** Includes safe, read-only-first administration helpers for managing Windows, macOS, and Linux computers via standard PowerShell/WinRM, OpenSSH, and Remote Desktop (without leaving permanent keys behind on client machines). Optional web search and official technical documentation lookup (covering Microsoft Learn, Python, PHP, WordPress, Linux, networking standards, and CVE security advisories) can be switched on or off at any time for offline work.
- **Built-In GitHub Publishing & Pre-Push Checks:** Integrates portable Git, GitHub CLI, and GitHub Desktop so projects can be synced cleanly to GitHub with automatic checks that block accidental passwords, private keys, or oversized files before anything is pushed.
- **Clean Shutdown & Antivirus-Friendly Operation:** Closing the application cleanly shuts down Cline, asks whether you want to stop the local AI server, clears temporary files automatically, and operates reliably alongside standard antivirus software (such as Kaspersky) without requiring security exemptions.

---

## License & Disclaimer (No Warranty / Zero Liability)

**AI Primer Agent** is free and open-source software licensed under the **[MIT License](LICENSE)** (`Copyright (c) 2026 downsway-uk`).

**IMPORTANT — NO WARRANTY & ZERO LIABILITY:**
- This software is provided **"AS IS"**, without warranty of any kind, express or implied, including but not limited to the warranties of merchantability, fitness for a particular purpose, accuracy, or non-infringement.
- To the **fullest extent permitted by applicable law** (including under the laws of England & Wales / the United Kingdom and any other jurisdiction), the author(s) and copyright holder(s) accept **zero liability** for any direct, indirect, incidental, special, exemplary, or consequential damages, data loss, system disruption, security exposure, or third-party costs arising from the use, misuse, or inability to use this software.
- **User Responsibility for AI-Assisted Actions:** AI models and autonomous coding/SysAdmin agents can generate inaccurate code, commands, or configuration changes. You are solely responsible for reviewing all proposed actions, verifying outputs, maintaining reliable backups, and complying with all applicable laws and organizational policies before running any command or applying any change to local or remote systems.
- **Third-Party Tools & Models:** Optional third-party components downloaded or orchestrated by this software (e.g., Python, Node.js, Git, GitHub CLI, Cline, llama.cpp, XAMPP, local/cloud LLMs) remain subject to their own respective upstream licenses and terms of service.
