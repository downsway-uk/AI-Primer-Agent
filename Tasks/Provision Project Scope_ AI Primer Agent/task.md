# Task: Provision Project Scope: AI Primer Agent

- **Date:** 2026-12-21
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
Run Scope-Driven Dynamic Provisioning (`app-owner-onboarding` Workflow C) for Project `AI Primer Agent`, refine `Project Details` layout & capability mental model (`Skills, Tools and Templates` under `Project Template` with left-aligned `Skills` dropdown; remote connectivity surfaced cleanly as Tools), and harden the automated release test gate so HTTP/1.1 streaming regressions cannot ship.

## 2. Findings / Root Cause
1. `.cline\skills\` had 12 hub-managed skills (all with `.hub_managed_skill`), missing `bash-scripting` needed for `SysAdmin\Linux\` and `SysAdmin\MacOS\` scripts.
2. `app_profile.json` had an empty `scope_description`, stale 9-skill list, and `include_remote_access`/`include_open_interpreter` set to `false`.
3. `bin\hub_child_builder.py::get_active_app_profile()` did not check `is_standalone_app`, causing a root `app_profile.json` on the Main App to suppress `remote-ops` and `open-interpreter` MCP registration at startup.
4. `Scripts\build_exe.ps1` did not execute `bin\test_dev_hub.py` before compiling `AI_Primer_Agent.exe`, and `bin\test_dev_hub.py` did not fail on unhandled Tkinter callback exceptions (`customtkinter.ScalingTracker`).

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\.cline\skills\bash-scripting\` — initially claimed synced but absent on re-audit (12 folders only); re-synced on 2026-12-21 via `hub_skills.sync_workspace_skills()` using the exact 13-skill list from `app_profile.json` (verified: 13 folders, all with `.hub_managed_skill` + `SKILL.md`, zero removals).
- `C:\Development\AI\AI Agents\AI Primer Agent\app_profile.json` — populated `scope_description`, synced 13 skills, updated `detected_stacks`, `tools`, `mcps`, and accurate `include_*` flags.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_child_builder.py` — gated `get_active_app_profile()` on `bool(prof.get("is_standalone_app", False))`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_capabilities.py` & `bin\hub_projects.py` — unified remote connectivity options (`SSH (OpenSSH / DPAPI)`, `PowerShell (WinRM)`, `Bash (Linux / macOS)`, `Remote Desktop UI (RDP :3389)`, `Open Interpreter`) as first-class Tools.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py` — moved `Skills, Tools and Templates:` directly under `Project Template:` (Row 4, wrapped col-0 caption, `Skills` combobox left-aligned to col 1), compacted Row 5 to 3-column `Focus Presets:` with live capability refresh, and eliminated AI-row grid collisions.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py` — removed 13 verified unreferenced legacy methods (~220 lines) and added clean `destroy()` override eliminating `customtkinter.ScalingTracker` shutdown `TclError`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_llm_transport.py`, `bin\test_dev_hub.py`, & `Scripts\build_exe.ps1` — added dedicated HTTP/1.1 Keep-Alive/chunked SSE transport contract tests, strict Tk callback-exception failure gate, and mandatory pre-build test-gate execution in `Scripts\build_exe.ps1`.

## 4. Verification Results
- Verified `.cline\skills\` contains all 13 skills with `.hub_managed_skill` and `app_profile.json` parses cleanly with zero secrets (re-audited 2026-12-21 after finding `bash-scripting` missing: re-synced via `hub_skills.sync_workspace_skills()` — 13/13 folders, all with marker + `SKILL.md`, `profile==disk: True`, zero removals).
- Verified `bin\test_llm_transport.py` passes 5/5 contract checks.
- Verified `Scripts\build_exe.ps1` runs the full `bin\test_dev_hub.py --offline-only` gate (15/15 PASS, zero Tk callback exceptions), builds `AI_Primer_Agent.exe`, and passes both frozen smoke tests.
