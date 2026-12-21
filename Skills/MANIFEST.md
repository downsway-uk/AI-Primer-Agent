# AI Primer Agent — Open-Standard Agent Skills Manifest

All skills in this folder conform to the **Agent Skills Open Standard** (`https://agentskills.io/specification`) and are compatible with **Cline** (CLI `v3.0.76+`, VS Code extension, AI Primer Agent), **Claude Code**, **OpenCode**, **Codex**, **Cursor**, and **GitHub Copilot**.

## Discovery & Portability
- **Global Open-Standard Path:** `%USERPROFILE%\.agents\skills\` (automatically discovered by Cline and compatible agents across all projects and folders).
- **Isolated Bundled Cline Skills:** `<APP_ROOT>\Software\Cline\skills\` (non-destructively synced by `bin\hub_skills.py`).
- **Portable Suite Mirror:** `C:\Development\AI\AI Agents\AI Primer Agent\Skills\` (bundled in `AI_Primer_Agent.exe` and non-destructively synced into `<APP_ROOT>\Software\Cline\skills\` and `%USERPROFILE%\.agents\skills\` by `Scripts\relocate_suite.ps1` / `hub_skills.py` — never overwriting user-edited skills).

## Installed Skills (28 Total)

### 1. IT Services, App Ownership & Cross-OS Operations — Administration, Onboarding, Scripting, Discovery, Diagnosis & Deployment (13)
| Skill | Source | License | Domain |
| :--- | :--- | :--- | :--- |
| `app-owner-onboarding` | AI Primer Agent (Bespoke, Universal Default) | MIT | Onboard any new application folder or audit & refresh existing living project files (`.clinerules`, `.clineignore`, `Project.md`, `Specifications.md`, `Testing.md`, `README.md`) and identify missing skills, tools, or user info |
| `open-interpreter-ops` | AI Primer Agent (Bespoke) | MIT | Deploy, adopt, configure, probe, and talk to local/remote Open Interpreter instances on Workspaces via `interpreter exec` and `open-interpreter` MCP |
| `cross-os-target-admin` | AI Primer Agent (Bespoke, Universal Default) | MIT | Core IT Services across localhost & remote Windows (WinRM / RDP `:3389`), Linux & macOS (OpenSSH DPAPI): logs, networking, WordPress/app repair, debugging & safe software deployment |
| `github-repo-ops` | AI Primer Agent (Bespoke, Universal Default) | MIT | Portable Git, GitHub CLI (`gh`), GitHub Desktop sync, secret & >50 MB pre-push auditing |
| `powershell-scripting` | AI Primer Agent (Bespoke, Default Windows Host/Target) | MIT | Default Windows scripting skill: clean, compact, succinct PowerShell 5.1 / 7 (`pwsh`), AST `Parser::ParseFile`, remoting & Pester |
| `bash-scripting` | AI Primer Agent (Bespoke, Default Non-Windows Host/Target) | MIT | Default Linux/macOS/Unix scripting skill: clean, compact, succinct Bash/POSIX (`set -euo pipefail`), `bash -n`, `shellcheck`, systemd/cron |
| `devops-engineer` | `Jeffallan/claude-skills` | MIT | CI/CD pipelines, Docker, Kubernetes, Terraform, rollout & rollback automation |
| `sre-engineer` | `Jeffallan/claude-skills` | MIT | Reliability engineering, SLOs/SLIs, incident management, toil reduction |
| `monitoring-expert` | `Jeffallan/claude-skills` | MIT | Structured logging, metrics, profiling, alerting, capacity planning |
| `debugging-wizard` | `Jeffallan/claude-skills` | MIT | Hypothesis-driven root-cause analysis, stack traces, log correlation, `git bisect` |
| `verification-before-completion` | `obra/superpowers` | MIT | Evidence-before-claims completion verification gate |
| `sysadmin-it-discovery` | Ai Agent Assistant (Bespoke) | MIT | Read-only-first Windows (WinRM/PS 5.1), Linux & macOS (OpenSSH DPAPI) IT discovery |
| `sysadmin-incident-diagnosis` | Ai Agent Assistant (Bespoke) | MIT | Windows Event Logs, systemd/journalctl, macOS logs, XAMPP/Apache/Nginx/IIS & DB triage |

### 2. WordPress & Websites (5)
| Skill | Source | License | Domain |
| :--- | :--- | :--- | :--- |
| `wp-project-triage` | `WordPress/agent-skills` (Official) | GPL-2.0 | Automatic WordPress repo/version/tooling detection |
| `wp-plugin-development` | `WordPress/agent-skills` (Official) | GPL-2.0 | Plugin architecture, hooks, Settings API, nonces/capabilities/sanitization |
| `wp-wpcli-and-ops` | `WordPress/agent-skills` (Official) | GPL-2.0 | WP-CLI operations, safe search-replace, cron/cache/DB administration |
| `wp-performance` | `WordPress/agent-skills` (Official) | GPL-2.0 | WordPress caching, query profiling, Server-Timing optimization |
| `web-design-guidelines` | `vercel-labs/agent-skills` (Official) | MIT | Website UI/UX, responsive HTML/CSS/JS, accessibility, web quality audit |

### 3. Application Development Platforms & Live Debugging (10)
| Skill | Source | License | Domain |
| :--- | :--- | :--- | :--- |
| `python-pro` | `Jeffallan/claude-skills` | MIT | Modern Python 3, typing, async, packaging, `pytest`, performance |
| `php-pro` | `Jeffallan/claude-skills` | MIT | Modern PHP 8.x, strict typing, Composer, XAMPP/Apache/PHP-FPM security |
| `cpp-pro` | `Jeffallan/claude-skills` | MIT | Modern C++ (C++17/20/23), RAII, templates, CMake/MSVC/GCC/Clang, sanitizers |
| `csharp-expert` | `dotnet/skills` (Official Microsoft) | MIT | Modern C# / .NET idioms, LINQ, async/await, nullability, architecture |
| `msbuild` | `dotnet/skills` (Official Microsoft) | MIT | MSBuild / `dotnet build` / `.sln` / `.csproj` / `.vbproj` diagnosis & config |
| `sql-pro` | `Jeffallan/claude-skills` | MIT | SQLite, MySQL/MariaDB, PostgreSQL, SQL Server indexing, CTEs & query tuning |
| `security-reviewer` | `Jeffallan/claude-skills` | MIT | OWASP security review, auth, injection & secrets hygiene |
| `xlsx` | `anthropics/skills` (Official Anthropic) | Apache-2.0 | Excel workbook creation, formulas, formatting & analysis |
| `excel-vba-ops` | Ai Agent Assistant (Bespoke) | MIT | Portable `ExcelCLI` (`vba-edit`), `Backups/`, `Option Explicit`, 64-bit `PtrSafe` Win32 APIs |
| `mcp-live-debugging` | Ai Agent Assistant (Bespoke) | MIT | Live debugging via pre-wired `mcp-debugger`, `xdebug` (`:9003`), and `chrome-devtools` MCP |
