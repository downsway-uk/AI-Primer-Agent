# 2026-12-05 — Unified Console UX, Workspace Terminology & Auto-Refreshing LLM Model Dropdown

## 1) Goal / Symptom
1. Rename user-facing `"Target"` terminology to **`"Workspace"`** consistently across both **Ai Agent Assistant** (Lite) and **Ai Agent Assistant Pro** (retaining calendar `"Target Date"` labels and underlying SQLite table names for zero migration breakage).
2. On **Ai Agent Assistant** (Lite), rename `"Model ID"` to **`"LLM Model"`**, replace the text box with a dropdown list (`ttk.Combobox`) of available models that auto-refreshes whenever **Provider**, **Base URL**, or **API Key** is entered/changed, and include an on-demand **`Refresh`** button.
3. Align the **Ai Agent Assistant** (Lite) `Console` layout visually and structurally with **Ai Agent Assistant Pro**'s `Console`.

## 2) Findings / Root Cause
- Lite's first release used simpler inline buttons and a plain `Checkbutton` for Web Search + plain `Entry` for `Model ID`, whereas Pro uses a monochrome greyscale tab strip, `ToggleSwitch` pill slider, 3:2 action buttons, a collapsible `Active Workspace` pane inside a `PanedWindow`, and a sunken bottom status/help bar.
- User-facing `"Target"` captions remained across Console, Projects, Workspaces Manager, Playbook Builder, and the Project & Workspace Setup Wizard.

## 3) Changes Made
- **Project-First Single-Panel Console (`Project -> LLM -> Workspace (Services & Folders)`):**
  - `C:\Development\IDE_Tools\bin\ai_agent_lite.py`:
    - Consolidated all controls above Embedded Cline into ONE single 3-row panel (`Project -> LLM -> Workspace`) with a slim header strip (`Console (Cline)`, status badge, `Agent`, `Web Search` pill switch, `Hide Panel`), zero duplicate controls, and zero clipping at `860x600`, `960x640`, and `1280x800`.
    - Added pure-stdlib `fetch_available_models(provider, base_url, api_key)` and replaced `Model ID` with an editable auto-refreshing **`LLM Model`** combobox + **`Refresh`** button.
    - Nested **`services[]`** and **`folders[]`** cleanly under the attached Workspace (`Configure Workspace` drawer), auto-suggesting default services per **Project Type**.
    - Added **`_open_task_template_panel()`** (`New Task` button) locked strictly to the active Project's **Project Type**.
    - Made Agent Skills attachment completely silent & automatic (no visual `Active Skills:` banner).
  - `C:\Development\IDE_Tools\bin\dev_hub.py`, `bin\hub_projects_ui.py`, `bin\hub_targets_ui.py`, `bin\hub_project_wizard_ui.py`, `bin\hub_playbook_ui.py`, `bin\hub_playbooks.py`, `bin\hub_inline_panels.py`:
    - Renamed `'Target'` -> **`'Workspace'`**, `'Platform'` -> **`'Project Type'`**, and `'Playbook'` -> **`'Task Template'`** (removing duplicate `Playbook` buttons from Console & Projects tabs).
    - Reordered Pro's shared drill-down bar to **Project-first** (`Project -> Project Type -> Task -> Workspace -> Agent`) and hid the visual `Active Skills:` banner (Skills attach silently on every Project/Workspace change).
    - Enforced strict Project-Type Task Template guardrails in `hub_playbooks.list_playbooks()` and locked `Project Type` in `InlinePlaybookPanel.configure_context(..., lock_project_type=True)` when creating Tasks under an active Project (while preserving Parent Project grouping across mixed child Project Types).
- **Console Row Order (`1. LLM -> 2. Workspace -> 3. Project`), Smart Startup & Unified Pre-Cline Setup Form:**
  - `C:\Development\IDE_Tools\bin\hub_lite_setup_ui.py` *(new)* & `C:\Development\IDE_Tools\bin\ai_agent_lite.py`:
    - Reordered Lite's single Console top panel to **`1. LLM` -> `2. Workspace` -> `3. Project`** (zero duplicates, zero clipping).
    - Added pure-stdlib `pick_best_portable_model()` scanning `.\PortableLLM\models\*.gguf` against host VRAM/RAM on first run or when no last active Project exists; otherwise automatically loads the last active Project.
    - Created `LiteUnifiedSetupForm` occupying the entire Embedded Cline window area (`self._body`) so the user manages LLM, Workspace, Services, Folders, Project & Task in ONE single location, with **`Save & Open Cline Console`** strictly disabled until all required fields are gathered (preventing premature Cline entry).
  - `C:\Development\IDE_Tools\bin\hub_portable_llm.py` & `C:\Development\IDE_Tools\bin\dev_hub.py`:
    - Added `pick_best_local_model()` scanning `.\PortableLLM\models\*.gguf` against `detect_host_hardware()` VRAM/RAM and wired it into Pro's startup when no last active Project exists and no LLM model is configured.
    - Reordered Pro's Console panes to **`1. LLM` -> `2. Workspace` -> `3. Project`** (`llm_bar` -> `ctx_box` -> `console_top_panel`).
    - Added Pro's pre-Cline readiness gate (`_pro_cline_missing_items` + `_show_pro_cline_gate`) so Embedded Cline never launches before an LLM Model and Active Project are configured.
  - `C:\Development\IDE_Tools\build_exe.ps1`: Added `hub_lite_setup_ui` to `$lite_hidden` (keeping `sqlite3` and all `hub_db*` excluded).
- `C:\Development\IDE_Tools\bin\hub_regression_llm_matrix.py`:
  - Made `REG-S<n>-05` return `N/A` cleanly for disabled/unconfigured LLM slots.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Updated UI & Project-first ordering assertions (`TEST-10`, `TEST-11`, `TEST-13`, `TEST-16`, `TEST-34`) and expanded `TEST-40` to verify single-panel consolidation, `LLM Model` auto-refreshing combobox, `Hide Panel`/`Show Panel`, and strict Project-Type Task Template guardrails.

## 4) Verification Results
- `bin\test_dev_hub.py --offline-only`: **40/40 PASSED (0 failed)**.
- Consolidated Lite top controls into a single DPI-safe panel above Embedded Cline (eliminated stacked `PanedWindow` panes, hardcoded clipping heights, and duplicate Folder/Workspace buttons):
  - Geometry audit passed at `860x600`, `960x640`, and `1280x800` with **all 6 buttons visible and 0 clipped widgets** (`ctx_box` height `144px`).
- Rebuilt paired releases:
  - `Releases\Ai_Agent_Assistant.exe` + `Releases\Ai_Agent_Assistant_Setup.exe` (`--smoke-test` PASS)
  - `Releases\Ai_Agent_Assistant_Pro.exe` + `Releases\Ai_Agent_Assistant_Pro_Setup.exe` (`--smoke-test` PASS)
