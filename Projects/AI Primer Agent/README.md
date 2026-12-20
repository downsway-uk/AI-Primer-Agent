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
> - **Detailed Specifications (`SPEC-01`–`SPEC-54`):** [`Specifications.md`](Specifications.md)
> - **Automated Testing & Release Checklist (`TEST-01`–`TEST-15`):** [`Testing.md`](Testing.md)
> - **Portable Windows Download (Single Executable — Built-In First-Run Setup):**
>   - **[Download `AI_Primer_Agent.exe` (~15.8 MB)](AI_Primer_Agent.exe?raw=1)**

---

## Get Up & Running in 3 Steps (Windows — No Python, Git, or Admin Rights Needed)

1. **Download One File:** Click **[`AI_Primer_Agent.exe`](AI_Primer_Agent.exe?raw=1)** (~15.8 MB) and save it into any folder where you want AI Primer Agent to live (for example, `D:\AI-Primer-Agent` or a folder in your user profile).
2. **Run First-Time Setup Automatically:** Double-click **`AI_Primer_Agent.exe`**. On first run, it automatically opens its built-in setup screen targeting that folder:
   - Downloads the free open-source core tools it needs (Python, Node.js, Git, GitHub CLI, and Cline) into a self-contained `Software\` subfolder — no Windows system changes or Administrator rights required.
   - Automatically scans your PC and local network for any running AI (LLM) servers, or lets you deploy a local AI server and download a model from Hugging Face (or connect a Cloud API key) as **`LLM 1`**.
3. **Start Working:** Click **Save LLM 1 & Launch AI Primer Agent**. Your chosen folder opens automatically as your default project, and you can add `LLM 2` / `LLM 3` or open any other project folder anytime from the main Console.

---

## Additional Ways to Run, Build, or Verify

### Run From Source (No Extra Python Packages Required)
```powershell
& '.\Software\Thonny\python.exe' '.\bin\dev_hub.py'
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
& '.\Software\Thonny\python.exe' -u '.\bin\test_dev_hub.py' --offline-only
```

---

## Architecture Highlights

- **Simple Single-Window Workspace:** Brings together the embedded Cline AI assistant, an **Active Project** status bar, a visual **Project Explorer** (to organize projects, target computers, tasks, error reports, and enhancements), and one-click **Send to Cline** planning in one clean window backed by a small local database.
- **Portable, Self-Contained Layout:** Keeps all supporting open-source tools (Python, Node.js, Git, GitHub CLI, OpenSSH, Cline, and optional web/debugging tools) inside a single `Software\` folder and local AI models in `LocalLLM\`, leaving the rest of Windows untouched and requiring no Administrator rights.
- **Clean Project Setup & Ready-Made Templates:** Supports 8 common project types (`IT Services`, `WordPress & Websites`, `Python`, `PowerShell`, `PHP`, `C / C++`, `Excel VBA`, and `C# / VB.NET`). When you open an existing folder, the setup form automatically identifies non-code clutter (such as old chat logs, Word/PDF documents, shortcuts, and build folders) so you can exclude them from AI searches or move reference documents into `docs\reference\`, keeping the AI focused on real project files.
- **Flexible Local, Network & Cloud AI Models:** Connects to a local AI server running on your own PC (`llama.cpp`), a shared AI server on your local network (such as Ollama), or cloud AI providers (such as Google Gemini). You can start or stop the local AI server with a single switch, open any server's web chat page with one click, and rely on built-in safeguards that prevent accidental model changes on shared network servers.
- **Reliable Long Sessions & Smart Safety Controls:** Automatically summarizes older conversation history during long sessions while preserving your active `Plan` / `Act` mode and remembering files you already edited — keeping local AI responses fast and consistent. Before switching AI providers it asks for your confirmation, detects repetitive AI loops, and keeps passwords, API keys, and private keys encrypted locally (using Windows DPAPI) so sensitive data is never sent to cloud AI services.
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
