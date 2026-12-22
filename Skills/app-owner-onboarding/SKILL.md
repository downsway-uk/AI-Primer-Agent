---
name: app-owner-onboarding
description: Onboard any new application folder OR audit and refresh an existing application's living project files (.clinerules, .clineignore, .gitignore, .ignore, Project.md, Specifications.md, Testing.md, README.md) so Cline can reliably own ongoing maintenance and enhancements. Use when onboarding an app, initializing ownership docs, checking for documentation/config drift, or identifying missing skills, tools, or user information.
---

# Application Ownership: Onboarding & Living-Docs Refresh

Supports three workflows:
- **Workflow A — Onboard a New Application Folder:** Learn the codebase, surface missing skills/tools/info, and establish clean living project files for ongoing maintenance and enhancements.
- **Workflow B — Audit & Refresh an Existing Application:** Compare existing ownership files against the live codebase, detect drift or missing files, and non-destructively bring everything up to date.
- **Workflow C — Scope-Driven Dynamic Provisioning (Framework Lifecycle):** Inspect `Project Type`, `Sub-Categories` (e.g., Windows AD/Entra, macOS, Linux, Proxmox VE, Docker Compose, Monitoring/Logs, Network/Devices, InfoSec, Software Languages, WordPress/Novamira), `Preferred IDE`, `Standalone Application` flag, and the user's `Scope / Description`, then use Web Search + authoritative docs MCPs to determine and deploy any additional project-scoped Skills, Tools/MCPs, and User-Input Templates required at creation and throughout the project's lifetime.

## Core Invariants
- **Plan Before Writing:** Finish read-only discovery and present findings, gaps, and a proposed file plan before creating or editing files (unless already approved).
- **Non-Destructive:** Preserve user prose, custom rules, and fenced `HUB:*` blocks; edit surgically.
- **Zero Plaintext Secrets:** Never write passwords, API keys, tokens, private keys, DPAPI blobs, or personal usernames into `.md`, `.clinerules`, `.clineignore`, `Tasks/`, or Git-tracked files.
- **Lean & Fast-Startup:** Keep `.clinerules` compact and put a short `## Quick State` block at the top of `Project.md` so future sessions load fast without bulk-reading large docs.
- **No Unapproved Runtime Code Edits:** Do not modify application source code during onboarding or doc-refresh unless explicitly asked.

---

## Workflow A — Onboard a New Application Folder

### Stage 1: Read-Only Discovery Scan
Cap output (`-Depth 2`, `Select-Object -First 30`, `| head -n 60`); skip `.git`, `node_modules`, virtualenvs, build outputs, caches, and binaries. Inspect:
1. **Purpose & Entry Points:** What the app does, primary users, and main startup files.
2. **Stack & Dependencies:** Languages, runtimes, frameworks, package manifests (`package.json`, `pyproject.toml`, `*.csproj`, `composer.json`, `CMakeLists.txt`, `*.xlsm`, etc.).
3. **Architecture & Data:** Key modules/folders, configs, databases/storage, external services, and build/deploy scripts.
4. **Quality Gates:** Existing linters, automated tests, CI pipelines, and Git workflow.
5. **Ownership Files & Clutter:** Check `.clinerules`, `.clineignore`, `.gitignore`, `.ignore`, `Project.md`, `Specifications.md`, `Testing.md`, `README.md`, `Tasks/`; flag non-code clutter (logs, transcripts, binaries, backups, stray docs) to ignore or move to `docs/reference/`.

### Stage 2: Ownership Gap Audit (Pause for Confirmation)
Report a concise summary covering:
1. **Missing Tools / Runtimes / MCPs:** Compilers, package managers, test runners, linters, debuggers, DB clients, or docs/web MCPs needed.
2. **Recommended Agent Skills:** Existing or new stack/domain skills needed (`python-pro`, `powershell-scripting`, `bash-scripting`, `wp-project-triage`, `csharp-expert`, `sql-pro`, `github-repo-ops`, etc.).
3. **User Info / Decisions:** Target environments, deployment workflow, coding/branching rules, out-of-scope folders, or secure credential locations (never ask for plaintext secrets).
4. **Exact File Plan:** Files to create or update in Stage 3.

### Stage 3: Establish Living Ownership Files
Create or non-destructively update:
1. **`.clineignore`** *(sync `.gitignore` & `.ignore` via `# HUB:AUTO_IGNORE:START/END` if present)* — exclude `.env*`, keys, secrets, virtualenvs, caches, build artifacts, logs, large binaries, and confirmed clutter.
2. **`.clinerules`** — fast-startup (`Read Project.md Quick State first`), clean/compact/succinct coding rules, architecture invariants, exact build/lint/test commands, `Tasks/<Task>/task.md` logging, and zero-secrets rule.
3. **`Project.md`** — `## Quick State`, overview, folder/module map, active environments/targets, and run/build/test commands.
4. **`Specifications.md`** — baseline numbered specs (`SPEC-01`, ...), data contracts, and invariants.
5. **`Testing.md`** — test commands, baseline results, manual smoke checks, and coverage gaps.
6. **`README.md`** — create if missing (or update only if approved) with accurate quick start.

### Stage 4: Baseline Verification & Handover
Run existing non-destructive build/lint/test checks (if any) and report files created/updated, verified baseline results, open tool/skill/test gaps, and ready-to-work status.

---

## Workflow B — Audit & Refresh an Existing Application

### Step 1: Completeness & Drift Matrix (Read-Only)
Compare required ownership files against the live workspace and report a compact table (`OK` | `Missing` | `Drifted` | `Secret Risk`):
- **Ignore Files (`.clineignore`, `.gitignore`, `.ignore`):** Cover new build dirs, caches, logs, large binaries, and secret globs?
- **`.clinerules`:** Accurate on paths, scripts, coding rules, retired tools, test gates, and zero-secrets policy?
- **`Project.md`:** Do `## Quick State`, architecture, active folders, and run/build/test commands match disk?
- **`Specifications.md`:** Are recent features/schema changes captured and retired specs marked?
- **`Testing.md`:** Do test commands, test IDs/counts, and latest verification run match the live suite?
- **`README.md`:** Are quickstart steps, prerequisites, and entry points still valid?
- **Skills, Tools & Secret Scan:** Any missing skills/MCPs/tools? Confirm zero leaked credentials or usernames in docs/rules/logs.

### Step 2: Confirm & Apply Surgical Refresh
1. Present the drift table, new tool/skill/user-info gaps, and proposed minimal edits.
2. After confirmation, apply non-destructive updates preserving user prose and `HUB:*` fenced blocks.
3. Re-run the app's non-destructive test/lint gate and report exact files updated + verified status.

---

## Workflow C — Scope-Driven Dynamic Provisioning (Creation & Ongoing Lifecycle)
AI Primer Agent provides the **framework**; the connected AI + Web Search + MCPs dynamically extend each project based on the user's scope:
1. **Read Project Profile:** Inspect `app_profile.json`, `Project.md`, `Project Type`, `Sub-Categories`, `Scope / Description`, `Preferred IDE`, and `Standalone Application` status.
2. **Research Gaps Online:** When Web Search / `docs-hub` MCP is enabled, verify current best-practice CLIs, APIs, MCPs, IDE bridges (e.g. VS Code, Visual Studio, JetBrains, Thonny), or target tools (e.g. Proxmox `qm`/`pct`/`pvesh`, Docker Compose, Active Directory/Entra PowerShell modules, Novamira/WP-CLI, Open Interpreter) needed for the user's scope.
3. **Deploy Project-Scoped Assets (Non-Destructive):**
   - Author or install missing **Skills** under `<Project>\.cline\skills\<skill-name>\SKILL.md`.
   - Propose & verify required **Tools / CLIs / MCPs** (never storing plaintext secrets).
   - Generate tailored **User-Input Templates** under `<Project>\Templates\` for recurring project/task inputs.
   - Update `app_profile.json` (`subcategories`, `scope_description`, `preferred_ide`, `is_standalone_app`, `github_repo_url`, `skills`, `tools`, `mcps`) and `Project.md` — `AI Primer Agent` automatically syncs these `app_profile.json` fields back into `Project Explorer -> Project Details` (SQLite) and bundles newly provisioned assets into Standalone Child `.exe` builds.
6. **On-Demand User Requests (Project / Workspace / Task):**
   - When a user requests an additional Skill, Tool, or Template via the UI **`+ Add / Request`** button:
     - If it already exists in the application catalog, attach it immediately (zero LLM cost).
     - If it does not exist yet, source or author **Free & Open Source (FOSS) ONLY** assets (MIT / Apache-2.0 / BSD / GPL-compatible), verify via Web Search & `docs-hub` MCP, deploy into `<Project>\.cline\skills\`, portable `Software\`/MCP config, or `Data\custom_templates.json`, and record it via `hub_capabilities.save_attached_capability()` so the UI read-only dropdown updates immediately.
