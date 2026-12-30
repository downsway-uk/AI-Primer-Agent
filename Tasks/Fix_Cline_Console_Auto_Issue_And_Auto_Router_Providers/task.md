# Task: Fix Embedded Cline Console Error Auto-Issue Detection & Shortcut Auto-Router `providers.json` Target

## 1. Goal / Symptom
When running `AI_Primer_Agent.lnk` from `C:\Development\WordPress`, Embedded Cline printed `* Error: model 'auto-router' not found` in `C:\Development\WordPress\Logs\cline_20261230_134046.log`, yet no automatic `Issue` was created under `C:\Development\WordPress\Tasks\`.

## 2. Findings / Root Cause
1. **Why `* Error: model 'auto-router' not found` happened:** `SysAdmin\bin\sysadmin_backend.py` set `IDE_ROOT = Path(sys.executable).resolve().parent` when frozen (and `cline_data_dir()` resolved relative to `sb.IDE_ROOT`), while `hub_backend.py`'s `activate_auto_router_for_cline()` / `set_active_llm()` / `set_web_search_enabled()` passed `data_dir=None` to `sb.*`. Under a shortcut working folder (`C:\Development\WordPress`), `bootstrap_portable_cline_config()` wrote `baseUrl = http://127.0.0.1:11438/v1` into `C:\Development\WordPress\Software\Cline\data\settings\providers.json`, while `activate_auto_router_for_cline()` wrote the loopback Auto-Router `baseUrl` into `EXE_ROOT\Software\Cline\data\settings\providers.json` instead — causing Cline to send `"model": "auto-router"` directly to `llama-server :11438`.
2. **Why no automatic `Issue` was created:** Because Cline bypassed `hub_auto_router.py`, the error appeared solely inside Embedded Cline's `conhost.exe` console screen buffer. `bin\hub_embedded_cline.py` captured that text into `Logs\cline_*.log` but had no error scanner invoking `_auto_record_issue()`.

## 3. Changes Made
- `SysAdmin\bin\sysadmin_backend.py` — Routed `IDE_ROOT`, `cline_home_dir()`, and `cline_data_dir()` through `hub_paths.get_app_root()` / `get_portable_cline_home()` / `get_portable_cline_data_dir()` so frozen shortcut launches always read/write the active working folder's Cline data dir.
- `bin\hub_backend.py` — Defaulted `data_dir` to `portable_cline_data_dir()` across `activate_auto_router_for_cline`, `get_active_llm`, `set_active_llm`, `get_saved_llm_profiles`, `get_web_search_enabled`, and `set_web_search_enabled`.
- `bin\hub_embedded_cline.py` — Added `extract_cline_console_errors()` (detects `* Error: ...` / `API Request Failed` banners above the prompt composer divider while ignoring diff lines), `on_console_error` callback, initial scrollback baseline gating, and live detection in both `_composer_poll_thread` and `capture_to_log_file()`.
- `bin\dev_hub.py` — Passed explicit `data_dir=bk.portable_cline_data_dir()` to `activate_auto_router_for_cline()`, wired `on_console_error=self._on_embedded_cline_console_error` -> queue `"cline_console_error"` -> `_auto_record_issue("cline_console_error", ...)`, and refreshed Project Explorer's tree + activity bar when an auto-Issue is created.
- `bin\hub_self_repair.py` — Whitelisted `hub_embedded_cline.` for read-only `callable_assert` declarative regression tests.
- `bin\regression_cases.json` — Added permanent fixed-error regression cases `reg_fix_cline_console_error_detection` and `reg_fix_auto_router_shortcut_cline_data_dir`.
- `bin\test_dev_hub.py` — Added live `TEST-11` assertions for Embedded Cline TUI `* Error: model 'auto-router' not found` -> auto-Issue creation and shortcut `providers.json` Auto-Router `baseUrl` alignment.

## 4. Verification Results
- `Scripts\build_exe.ps1`: **15/15 Core Suite PASSED (0 failed)** (`TEST-02` **23/23** golden+learned regression cases PASS; `TEST-11` Embedded Cline TUI auto-Issue & shortcut `providers.json` PASS; `TEST-14` **68-test silent Regression Pack `0F`**), rebuilt `AI_Primer_Agent.exe` (`16.99 MB`) + `AI_Primer_Agent.lnk`, both frozen smoke tests PASS.
- `Scripts\sync_to_github.ps1`: Synced cleanly to `C:\Development\GitHub\AI-Primer-Agent` with clean secret & size audit.
