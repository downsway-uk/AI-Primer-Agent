# Task: Console UX Overhaul, Thinking Filter, Multi-Type Tasks, Cross-OS Defaults & Clean PyInstaller Exit

- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools`)
- **Project Type:** Python
- **Workspace:** localhost (`127.0.0.1`, Windows 11)
- **Date:** 2026-12-11
- **Spec / Test:** `SPEC-44` / `TEST-11`, `TEST-38`, `TEST-40`, `REG-PROJ-08` (40/40 test suite + 66-test silent Admin Regression Pack)

## 1. Goal / Symptom
1. Startup should show the Embedded **Cline** panel directly, not **Project Setup**.
2. Move `Hide/Show` out of the top toolbar into a compact up/down icon button at the bottom-right corner of **Active Workspace**.
3. Remove **New Project**; enhance **Open Project** to prompt for a folder, auto-load if valid `Project.md`/`.clinerules`/`.clineignore` exist, or open a concise combined Project + Workspace creation form.
4. Remove **Close Project**; rename **Clear History** -> **New Cline Session** (starts a fresh Cline session).
5. Hide **Pro Mode** toggle; add a **Show Thinking** toggle next to **Web Search** (default **On**; switching Off hides verbose detailed thinking while keeping a pulsing `Thinking...` progress indicator `%` + `secs left`).
6. Eliminate startup screen flicker and **Active Workspace** / whole-tab flicker when using the `LocalLLM` Start/Stop toggle (`DynamicColoredTabs.set_colors`/`select` no longer unmaps/remaps tab 0, `local_llm_toggle_done` preserves verified `Ready` state without flashing `Checking...`/double-probing, fixed-height LED rows with `width=10` switch caption, and change-guarded widget updates).
7. Allow **New Task** to add extra Project Types beyond the project's base type and automatically supplement Cline's connectors (`skills`, MCP `tools`, `rules`).
8. Provision default Cross-OS (`Windows` PowerShell, `macOS`/`Linux` Bash, `localhost`) `skills`, `tools`, and `rules` in every project covering logs, configuration/networking, debugging, and config/software deployment.
9. Fix the temporary-file removal warning appearing when closing `Ai_Agent_Assistant.exe`.

## 2. Findings / Root Cause
- Startup redirected Embedded Cline into `Project Setup` via `_pro_cline_missing_items()` / `_has_any_online_llm()` before background probes completed.
- `_refresh_context_strip()` destroyed and recreated every widget row inside `ctx_list_frame` on every status/probe/toggle update (and `local_llm_toggle_done` invoked it 3 times), and `ToggleSwitch.redraw()` wiped and redrew canvas primitives unconditionally.
- On exit of the PyInstaller `--onefile` EXE, spawned children (`conhost.exe`/Cline, `node.exe` Gemini relay running from `sys._MEIPASS\bin\`, and `llama-server.exe`) inherited `_MEIPASS` env variables (`PATH`, `TCL_LIBRARY`, `TK_LIBRARY`, `_MEIPASS2`) and open handles without `close_fds=True` or synchronous termination wait, causing PyInstaller's `_MEI*` temp cleanup warning.

## 3. Changes Made
- `C:\Development\IDE_Tools\Skills\cross-os-target-admin\SKILL.md` & `Cline\skills\cross-os-target-admin\SKILL.md` — Created universal Cross-OS target administration skill (Windows PowerShell, macOS/Linux Bash, localhost; logs, config/networking, debugging, deploy/install).
- `C:\Development\IDE_Tools\bin\hub_paths.py`, `bin\gemini_relay.py`, `bin\hub_portable_llm.py`, `bin\hub_embedded_cline.py` — Added `clean_subprocess_env()` and `resolve_runtime_helper()` (runs `gemini_relay_node.cjs` outside `sys._MEIPASS`), added `close_fds=True`, and waited synchronously for child termination on `stop()`.
- `C:\Development\IDE_Tools\bin\hub_skills.py` & `bin\hub_projects.py` — Added `BASE_DEFAULT_SKILLS`, `PLATFORM_MCPS`, `supplement_project_connectors()`, `validate_project_folder()`, `DEFAULT_CROSS_OS_RULES_BLOCK`, and `ensure_clinerules_cross_os_and_types()`.
- `C:\Development\IDE_Tools\bin\hub_auto_router.py` & `bin\hub_backend.py` — Added `_ThinkingStreamFilter` (strips `reasoning_content`/`reasoning`/`thought` & chunk-split `<think>...</think>` when `Show Thinking` is Off, emits SSE keepalives + rolling EMA `% / secs left` progress), single-slot pass-through via `selected_slots_provider`, and `show_detailed_thinking` SQLite setting.
- `C:\Development\IDE_Tools\bin\hub_project_wizard_ui.py` — Added concise single-page `InlineOpenCreateProjectForm` combining mandatory Project + Workspace + multi-type + stack fields and live auto-provisioned connectors preview.
- `C:\Development\IDE_Tools\bin\hub_playbook_ui.py` — Added multi-Project-Type checkboxes, merged Task Templates, and live supplemented-connectors readout to `InlinePlaybookPanel` (`New Task`).
- `C:\Development\IDE_Tools\bin\dev_hub.py` — Mounted Cline at startup; added bottom-right `▲`/`▼` collapse button in `Active Workspace`; removed `New Project` & `Close Project`; upgraded `Open Project` to folder-first auto-load/create; renamed `Clear History` -> `New Cline Session`; hid `Pro Mode`; added `Show Thinking:` toggle + pulsing `Thinking... XX% (~Ys left)` indicator; eliminated flicker via in-place `Active Workspace` updates, in-place `ToggleSwitch` updates, and `_building_ui` single-paint startup; hardened `_on_close()` teardown.
- `C:\Development\IDE_Tools\bin\dev_hub.py`, `bin\hub_backend.py`, `bin\hub_embedded_cline.py` — Added `Plan [switch] Act` slider right next to `Show Thinking:` (default `Act`, persisted in SQLite `cline_mode`, passes `-p` when launching Cline in Plan mode, and posts `VK_TAB` via Win32 `PostMessageW` to toggle live in Embedded Cline without restarting).
- `C:\Development\IDE_Tools\build_exe.ps1`, `bin\test_dev_hub.py`, `bin\hub_regression_runner.py` — Bundled `Skills\cross-os-target-admin`, updated `TEST-11`/`TEST-38`/`TEST-40`, and added `REG-PROJ-08` (66-test silent pack).

## 4. Verification Results
- `Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **40/40 passed (0 failed)**, including **66-test silent Admin Regression Pack** (`57P/7NS/2NA/0F`).
- Paired release build (`build_exe.ps1` + `build_full_bundle.ps1`) and live `.exe` launch/close check completed cleanly with zero temporary-file cleanup warning.
