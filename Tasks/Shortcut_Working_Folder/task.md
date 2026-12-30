# Task: Use Shortcut Folder as Working Folder (Two-Root Architecture + LocalLLM `.lnk` Resolution)

## 1. Goal / Symptom
- Launching via `AI Primer Agent.lnk` in `C:\Development\WordPress` was not pulling `C:\Development\WordPress`'s Project Information (`Data\hub.db`) or Cline session history (`Software\Cline\data`).
- Copying `AI_Primer_Agent.exe` into a project folder loaded Project Information, but could not access `LocalLLM` unless a manual NTFS Junction was created.

## 2. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_paths.py`:
  - Split `get_install_root()` (`EXE_ROOT`) from `get_app_root()` (`WORK_ROOT` = shortcut's stored folder when launched via `.lnk` / `--work-dir`, else `EXE_ROOT`).
  - Added automatic fallback from `WORK_ROOT` to `EXE_ROOT` in `resolve_software_path()`, `find_portable_python()`, `find_portable_node()`, `get_templates_root()`, `get_bin_dir()`, and `get_sysadmin_bin_dir()`.
  - Scoped `get_portable_cline_data_dir()` to the project (`<WORK_ROOT>\Software\Cline\data` if present, else `<WORK_ROOT>\Data\cline_data` when `WORK_ROOT != EXE_ROOT`), while keeping `get_portable_cline_home()` falling back to `<EXE_ROOT>\Software\Cline` for the Cline CLI binary.
  - Added `resolve_windows_lnk_target()` and `ensure_app_launch_shortcut()`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_portable_llm.py`:
  - Updated `portable_llm_dir()` to check `<root>\Data\local_llm_path.txt` -> `<root>\LocalLLM` -> `<root>\LocalLLM*.lnk` (resolves regular Windows shortcuts without NTFS Junctions!) -> `<EXE_ROOT>\LocalLLM`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_setup_ui.py`, `bin\hub_backend.py`, `bin\hub_updater.py`, `bin\dev_hub.py`:
  - Added `seed_workspace_from_install_root()` so brand-new project folders launched via shortcut inherit LLM 1–3 automatically and skip First-Run Setup; added read-only `<EXE_ROOT>\Data\vault.dpapi` fallback for API keys; anchored self-updater & copyable shortcut generation to `get_install_root()`.

## 3. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen smoke tests), live frozen `.lnk` shortcut E2E verification confirming `app_root`, `install_root`, `db`, `cline_data`, and `local_llm`, and `Scripts\sync_to_github.ps1`.
