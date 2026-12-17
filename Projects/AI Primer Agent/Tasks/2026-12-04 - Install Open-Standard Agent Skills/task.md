# Task: Install Open-Standard Agent Skills (SysOps & Application Development)

## 1. Goal / Symptom
Identify, audit, install, and verify open-standard (`agentskills.io`) Agent Skills compatible with Cline (CLI `v3.0.76+`, VS Code extension, AI DevOps Agent), Claude Code, OpenCode, Codex, Cursor, and GitHub Copilot across:
- **SysOps:** IT discovery, incident diagnosis, reliability/monitoring, deployment automation, security review, and evidence-based verification.
- **Application Development Platforms:** WordPress & Websites, Python, PHP, C++, C# / VB.NET (MSBuild), SQL, Excel / Excel VBA, and live MCP debugging (`mcp-debugger`, `xdebug`, `chrome-devtools`).
- **Portability:** Install globally into `%USERPROFILE%\.agents\skills\` and mirror into `C:\Development\IDE_Tools\Skills\` with non-destructive first-run sync wired into `build_full_bundle.ps1` (`relocate_suite.ps1`).

## 2. Findings / Root Cause
- Inspected `@cline/shared/dist/storage/index.js` and `@cline/core/dist/index.js` in portable Cline CLI `v3.0.76`:
  - Confirmed native global skill discovery searches `%USERPROFILE%\.cline\skills` and the cross-agent open-standard path `%USERPROFILE%\.agents\skills` (plus workspace `.clinerules/skills`, `.cline/skills`, `.claude/skills`, `.agents/skills`).
  - Confirmed Cline enforces strict `agentskills.io` YAML frontmatter fields (`name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`) with `name == folder` and `description <= 1024` chars.
- Direct `git clone` / bare `node.exe fetch()` encountered antivirus TLS resets under Kaspersky; reused `SysOps\bin\sysops_installer.py` (`C:\Windows\System32\curl.exe --ssl-no-revoke`) to fetch official GitHub archives cleanly with zero AV changes.

## 3. Changes Made
- **Global Open-Standard Skills Directory:** `%USERPROFILE%\.agents\skills\` (22 validated skills installed)
- **Portable Suite Mirror:** `C:\Development\IDE_Tools\Skills\` (identical 22 skills + `MANIFEST.md`)
  - **18 Audited Upstream Open-Standard Skills:**
    - `Jeffallan/claude-skills` (MIT): `devops-engineer`, `sre-engineer`, `monitoring-expert`, `debugging-wizard`, `python-pro`, `php-pro`, `cpp-pro`, `sql-pro`, `security-reviewer`
    - `WordPress/agent-skills` (Official, GPL-2.0): `wp-project-triage`, `wp-plugin-development`, `wp-wpcli-and-ops`, `wp-performance`
    - `dotnet/skills` (Official Microsoft, MIT): `csharp-expert`, `msbuild`
    - `obra/superpowers` (MIT): `verification-before-completion`
    - `vercel-labs/agent-skills` (Official, MIT): `web-design-guidelines`
    - `anthropics/skills` (Official Anthropic, Apache-2.0): `xlsx`
  - **4 Bespoke AI DevOps Agent Skills (`agentskills.io` format, MIT):**
    - `C:\Development\IDE_Tools\Skills\sysops-it-discovery\SKILL.md`
    - `C:\Development\IDE_Tools\Skills\sysops-incident-diagnosis\SKILL.md`
    - `C:\Development\IDE_Tools\Skills\excel-vba-ops\SKILL.md`
    - `C:\Development\IDE_Tools\Skills\mcp-live-debugging\SKILL.md`
  - **Catalog Manifest:** `C:\Development\IDE_Tools\Skills\MANIFEST.md`
- **Portable Suite Builder:** `C:\Development\IDE_Tools\build_full_bundle.ps1`
  - Bundled optional `Skills\` mirror into `AI_DevOps_Agent_Suite.exe` staging and unpacked `Releases\Skills\`.
  - Added non-destructive first-run sync in `relocate_suite.ps1` copying missing skill folders from `$suite_root\Skills\` into `%USERPROFILE%\.agents\skills\` without overwriting user-edited skills.
  - Updated `Releases\README.txt` template text.

## 4. Verification Results
- **Upstream & Bespoke Schema Audit:** `22/22` skills passed strict `agentskills.io` / Cline `v3.0.76` YAML frontmatter validation with `0` errors and `0` warnings.
- **Cline CLI `v3.0.76` Discovery & Mirror Parity:** Verified via `@cline/shared/storage` `resolveSkillsConfigSearchPaths`: `22` skills discovered, `100%` parity between `C:\Development\IDE_Tools\Skills\` and `%USERPROFILE%\.agents\skills\`, estimated startup metadata footprint `~2,651` tokens.
- **PowerShell 5.1 Syntax & ASCII Gate:** `[System.Management.Automation.Language.Parser]::ParseFile('C:\Development\IDE_Tools\build_full_bundle.ps1')` -> `ParseErrors=0`, `NonAscii=0`.
- **Automated Hub Test Gate:** `Thonny\python.exe bin\test_dev_hub.py --offline-only` -> **`34/34 PASS (0 failed)`**.
