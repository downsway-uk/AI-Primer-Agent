# Task: Active Project LLMs-Only Header, Website URL Browse & Cline Right-Pane Task Editor

- **Date:** 2027-01-02
- **Status:** Completed
- **Spec:** `SPEC-69`

## 1. Goal / Requirements
1. Withdraw the `LLMs` / `Tasks` toggle from the `Active Project` panel so the panel lists LLMs only (`LLM 1`–`LLM 3`).
2. Remove the `LLMs`, `Tasks`, `Show Closed`, and right-side `Browse` buttons from the `Active Project` right-hand header bar.
3. Move the `Browse` button inline next to the `Project Folder` text and before the `|` splitter character.
4. When the active Project is a website, display the URL to the right of `Hostname (IP)` and add a button that opens/browses to the website URL in the default web browser.
5. On the Cline UI form, add functionality allowing the current `Task` (or `Issue`) to be displayed and edited inline in the `Right Pane`.

## 2. Findings & Design
- In `bin\app.py`, `ctx_hdr_bar` previously rendered a single flat `ctx_ws_info_lbl` label while `_ctx_mode_llms_btn`, `_ctx_mode_tasks_btn`, `_ctx_show_closed_chk`, and `_project_browse_btn` lived in `ctx_hdr_r`. For website projects, `_format_active_project_header_info()` also replaced `host_label` (`Hostname (IP)`) with the URL rather than showing both.
- In `bin\app.py` and `bin\cline.py`, the Cline UI `console_split` Right Pane already hosted `EmbeddedFolderPane` and `workspace_embed` via `split_ws_mode_cb`, making an inline editable `EmbeddedTaskPane` (`"Task / Issue"`) a clean native addition accessible from both the `Right Pane:` dropdown and clicking `split_task_lbl`.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\cline.py`:
  - Added `EmbeddedTaskPane(ttk.Frame)` with a Project Task/Issue switcher combobox, inline editable `Type`, `Priority`, `Status`, `Title`, `Details / Description`, and `How to Check / Test` fields, dirty-state badge, `Save`, `Mark Closed` / `Reopen`, `Folder`, `↻` Refresh, and `Explorer` jump buttons.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`:
  - Withdrew `_ctx_mode_llms_btn`, `_ctx_mode_tasks_btn`, `_ctx_show_closed_chk`, `_ctx_list_mode`, `set_context_list_mode()`, and `_render_context_tasks_strip()`; simplified `_autosize_ctx_box()`, `_sync_add_llm_button()`, and `_refresh_context_strip()` for LLMs-only rendering; moved `_add_llm_btn` (`+ Add LLM`) into `ctx_foot_bar` directly to the left of `toggle_panels_btn` (`▲`).
  - Replaced flat `ctx_ws_info_lbl` with structured inline `ctx_info_bar` segments: `ctx_proj_info_lbl`, inline `_project_browse_btn` (next to Project Folder, before the `|` splitter), `ctx_host_info_lbl`, website-only `ctx_url_sep_lbl` + `ctx_url_lbl` + `_project_url_browse_btn` (`_browse_project_website_url()`), and `ctx_task_info_lbl`.
  - Updated `_resolve_scoped_workspace_info()` and `_format_active_project_header_parts()` so website projects always display `Hostname (IP)` followed by `| <URL>` and the website `Browse` button.
  - Wired `self.task_pane` (`"Task / Issue"`) into `console_split`, `_get_available_right_pane_modes()`, `set_console_split_mode()`, `_refresh_split_bar_state()`, clickable `split_task_lbl`, `_on_right_pane_select_task()`, `_on_right_pane_save_task()`, and `_open_task_in_project_explorer()`.
  - Updated `Verify Plan` button via `_make_uniform_console_btn()` to match the exact size of `New Project`/`Open Project`/`Project Explorer`/`New Task`, dynamically display `Verify Plan (LLM *)` for the best online Cloud model or largest online LAN model fallback (`bin\llm.py`: `select_plan_verification_slot()`), disable when neither is available, and enable **only** when there are unverified plan changes (`compute_plan_fingerprint()` / `_has_unverified_plan_changes()`).
  - Implemented full Cline session user settings persistence across application restarts (`save_cline_session_prefs()` / `restore_cline_session_prefs()` in SQLite `settings` `cline_session_ui_state`): selected LLM, active Task/Issue per project, `Plan`/`Act` mode, `Web Search`, `Show Thinking`, Right Pane mode & layout, Active Project collapsed state, and verified plan hashes.
- `C:\Development\AI\AI Agents\AI Primer Agent\Tests\test_dev_hub.py`:
  - Updated `TEST-11` to verify LLMs-only panel, inline `Browse` placement before `|`, website URL + `Browse` button right of `Hostname (IP)`, non-website URL hiding, and Cline Right Pane `"Task / Issue"` inline editing & persistence.
- `C:\Development\AI\AI Agents\AI Primer Agent\Specifications.md`, `Project.md`, `Testing.md`, `README.md`:
  - Documented `SPEC-69` and updated verification/manual checklists.

## 4. Verification Results
- `ruff` on all new/edited lines in `bin\cline.py` and `bin\app.py`: **0 issues**
- `mypy bin\cline.py bin\app.py`: **0 issues**
- `pytest Tests\test_storage.py Tests\test_mcp.py Tests\test_issue_dedup.py`: **31/31 PASSED**
- `Software\Thonny\python.exe -u Tests\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** including **13/13** HTTP/1.1 LLM Transport tests and **68-test** silent Regression Pack (`0F`).
- `Scripts\build_exe.ps1`: Built `C:\Development\AI\AI Agents\AI Primer Agent\AI_Primer_Agent.exe` (`22.08 MB`), refreshed `AI_Primer_Agent.lnk`, and passed both frozen smoke tests (`SMOKE_OK` and `SETUP_SMOKE_OK`).
