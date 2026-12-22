# Task: Core Platform Readiness Upgrades (Standalone .exe, Dynamic Capability Sync, Sub-Projects & Connected Remote Ops)

## 1. Goal / Symptom
Close the 4 Core Platform plumbing/UI gaps needed before creating real-world Standalone App and Portfolio Sub-Project workflows (such as *WordPress Website Manager* and *IT System Administrator -> Linux Server Administration*) while letting Cline dynamically author and deploy all project-specific Skills, Tools, and Templates.

## 2. Findings / Root Cause
1. `Scripts\build_child_exe.ps1` had a misplaced closing brace, lacked `hub_chat_ui`/`hub_capabilities`/`customtkinter` imports, did not stage AI-deployed `<Project>\.cline\skills\*` or `<Project>\Templates\*`, and had no `Build Standalone .exe` UI button in `Project Details`.
2. `sync_project_details_from_profile()` did not register AI-deployed `.cline\skills\*`, `Templates\*`, or `app_profile.json` skills/tools/mcps into `hub_capabilities` so they appeared automatically in `Project Details` dropdowns.
3. SQLite `parent_project_id` existed, but neither `New Project` nor `Project Explorer` exposed Sub-Project creation or nested tree display.
4. `bin\hub_remote_ops.py` lacked SCP file transfer and a shared `tmux` bridge for concurrent side-by-side User + Cline + Linux SSH / Open Interpreter console collaboration, and `_build_embedded_workspace_cmd()` did not support SSH user / `tmux` / `Open Interpreter` / `XAMPP Shell` / `Git Bash` modes.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\Scripts\build_child_exe.ps1`: Fixed syntax (`AST_ERR_COUNT=0`), added `hub_chat_ui`, `hub_capabilities`, `customtkinter` + `--collect-data customtkinter`, and staged AI-deployed `<Project>\.cline\skills\*` and `<Project>\Templates\*`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_child_builder.py`: Extended `sync_project_details_from_profile()` to auto-register project `.cline\skills\*`, `Templates\*`, and `app_profile.json` capabilities into `hub_capabilities`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_remote_ops.py`: Added guarded `transfer_remote_file()` (native OpenSSH `scp.exe` upload/download), `tmux_send_command()`, and `tmux_capture_pane()` + exposed `remote_transfer_file`, `remote_tmux_send`, and `remote_tmux_capture` in `remote-ops` MCP.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_project_wizard_ui.py`, `bin\hub_console_setup_ui.py`, `bin\dev_hub.py`: Added `Parent Project` picker in `New Project`, nested `Sub-Project` tree nodes + `+ Sub-Project` button + one-click `Build Standalone .exe` button in `Project Details`, and side-by-side `Workspace Mode` selector (`Auto (tmux / Shell)`, `Open Interpreter`, `XAMPP Shell`, `Git Bash`) with `user@host` + shared `tmux new-session -A -s ai-primer` support.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py` & `Testing.md`: Added end-to-end automated coverage for all 4 upgrades.

## 4. Verification Results
- PowerShell AST parse of `Scripts\build_child_exe.ps1`: `0` errors.
- Full pre-release build & test gate (`Scripts\build_exe.ps1`): `15/15` Core Suite + `10/10` Transport Suite + `TK-CALLBACK-GATE` (`0` errors) + rebuilt `AI_Primer_Agent.exe` + frozen smoke tests PASS.
