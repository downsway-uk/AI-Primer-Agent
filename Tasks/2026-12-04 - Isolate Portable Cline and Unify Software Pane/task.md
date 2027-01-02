# Task: Isolate Bundled Portable Cline, Unified Software Pane & Fix Stale Update Banner

## 1. Goal / Symptom
1. **Critical Bug:** Embedded/CLI Cline on the `Console` tab was reading/writing `%USERPROFILE%\.cline\data\` and inheriting the LLM Server/Model configured in external VS Codium / standalone Cline instead of running the bundled portable Cline 100% independently on the Hub's configured `LLM 1` / routing ladder.
2. **Stale Update UI:** Pressing a per-item `Update` button on `System Administration -> Software` updated the software, but the `[Update: ...]` badge, `Update` button, and update banner persisted until restarting the app.
3. **Software Tab Consolidation:** Combine `Core Components`, `Mandatory Tools & AI`, and `Cline Debugging Tools` into a single unified pane with optimal logical grouping and a user-friendly caption.

## 2. Findings / Root Cause
- `sysops_backend.cline_data_dir()`, `hub_backend._sessions_db_path()`, `gemini_relay.py`, `hub_debug_tools.py`, `hub_portable_llm.py`, and `build_full_bundle.ps1` all defaulted to `%USERPROFILE%\.cline\data\`.
- `_build_embedded_cline_cmd()` launched Cline `--tui` without `--config`, `--data-dir`, `CLINE_DIR`, or `-P`/`-m`, and `find_agent_cli("Cline")` fell back to system `PATH` / `%APPDATA%\npm\cline.cmd`.
- `setup_done` in `dev_hub.py` refreshed status before clearing stale `self._updates[iid]` / `_VER_CACHE` entries, and `_apply_updates()` merged rather than replaced full check results.

## 3. Changes Made
- **100% Isolated Bundled Portable Cline (`<APP_ROOT>\ClineData\`):**
  - `C:\Development\IDE_Tools\bin\hub_paths.py`: added `get_portable_cline_home()`, `get_portable_cline_data_dir()`, `ensure_portable_cline_home()` (auto-mirrors `Skills\` into `ClineData\skills\`).
  - `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py`: pointed `cline_data_dir()` to `<IDE_ROOT>\ClineData\data`, removed VSCodium MCP mirroring, locked `find_agent_cli("Cline")` strictly to bundled `<IDE_ROOT>\Cline\`, isolated `list_recent_sessions()`.
  - `C:\Development\IDE_Tools\bin\hub_backend.py`: added `portable_cline_home()`, `portable_cline_data_dir()`, `portable_cline_cli_args()`, `build_portable_cline_env()`, `bootstrap_portable_cline_config()`, locked `get_installed_agents()` to `["Cline", "Direct Chat"]`, preferred portable Node.js in `resolve_cline_invocation()`, and pointed `_sessions_db_path()` to `<APP_ROOT>\ClineData\data\db\sessions.db`.
  - `C:\Development\IDE_Tools\bin\gemini_relay.py`, `bin\hub_debug_tools.py`, `bin\hub_portable_llm.py`, `bin\hub_embedded_cline.py`, `build_full_bundle.ps1`, `build_exe.ps1`: pointed all MCP/relay/env paths to `<APP_ROOT>\ClineData\` and added the 5 new Hub modules to `build_exe.ps1` hidden imports.
  - `C:\Development\IDE_Tools\bin\dev_hub.py`: added `_select_preferred_hub_llm_slot()` & `_sync_embedded_cline_llm()`, updated `_build_embedded_cline_cmd()`, `_build_cline_cmd()`, `_send_chat()`, `_open_native_tui()`, `_on_llm_choice_change()`, and `_save_llm_slot_card()` to always pass `--config`, `--data-dir`, `CLINE_DIR`, and Hub `-P`/`-m` and restart Embedded Cline when Hub LLMs change.
- **Unified Software Pane & Immediate Post-Update Clearing:**
  - `C:\Development\IDE_Tools\bin\hub_installer.py`: added `SOFTWARE_GROUPS` (3 logical groups), `clear_update_cache()`, and bundled-only `cline` checks.
  - `C:\Development\IDE_Tools\bin\dev_hub.py`: combined the 3 category panes into one scrollable **`Portable Software & AI Tools`** pane above **`Software Logs`**, passed updated IDs in `("setup_done", succeeded)`, cleared caches & `self._updates` immediately on `setup_done`, and used `replace=True` on full update checks.
- **Tests & Contracts:**
  - `C:\Development\IDE_Tools\bin\test_dev_hub.py` (added `TEST-36`, updated `TEST-24` for unified pane)
  - `C:\Development\IDE_Tools\Projects\Ai Agent Assistant\Specifications.md` (`SPEC-36`) & `Testing.md` (`TEST-36`)

## 4. Verification Results
- `build_exe.ps1` & `build_full_bundle.ps1`: `ParseErrors=0`, `NonAscii=0`.
- `Thonny\python.exe bin\test_dev_hub.py --tier unit --offline-only`: **4/4 PASS**
- `Thonny\python.exe bin\test_dev_hub.py --tier integration --offline-only`: **27/27 PASS** (including `TEST-36`)
- `Thonny\python.exe bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS** (`TEST-06` skipped offline; `TEST-28` live Slot 1 Cline chat passed on isolated `ClineData`)
- **Total:** **`36/36 PASS (0 failed)`**
