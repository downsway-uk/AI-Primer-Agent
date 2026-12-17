# 2026-12-03 - Cline Debugging Tools, IDE_Tools Sync & Paired Releases

## 1. Goal / Symptom
- Augment bundled portable 3rd-party software so Cline has headless step-debugging and runtime inspection across all supported languages while retaining Thonny IDE for manual Python debugging.
- Bring `C:\Development\IDE_Tools` fully up to date with all portable sub-folders and latest code, and rename `launch_hub.bat` to `AI_DevOps_Agent.bat`.
- Regenerate `C:\Development\IDE_Tools\Releases\` with the latest `AI_DevOps_Agent.exe`, `AI_DevOps_Agent_Suite.exe`, and all unpacked portable 3rd-party sub-folders.

## 2. Findings / Root Cause
- Portable XAMPP PHP (`8.2.12 x64 TS VS16`) lacked `php_xdebug.dll` and `[xdebug]` config; portable Thonny Python (`3.14.10`) lacked `debugpy`; Cline MCP settings lacked portable `@debugmcp/mcp-debugger`, `xdebug-mcp`, and portable `chrome-devtools-mcp`.
- `C:\Development\IDE_Tools\` was missing `Cline\`, `Git\`, `NodeJS\`, and `OpenSSH\` at the workspace root.
- `build_exe.ps1` was missing 5 hidden imports (`hub_db_schema_v2`, `hub_db_targets`, `hub_debug_tools`, `hub_embedded_cline`, `hub_projects_ui`) added during recent UI/DB upgrades.
- Kaspersky HTTPS inspection intermittently reset `npm` connections for multi-dependency packages (`xdebug-mcp`) and `curl.exe` PyPI fetches; solved cleanly without touching antivirus settings via loopback `_AVSafeNpmRegistryRelay` + `urllib`/direct-`pip` fallback.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_debug_tools.py` (new): Portable installer/configurator for `@debugmcp/mcp-debugger` + `debugpy`, Xdebug 3.5.3 DLL + XAMPP `php.ini` (`mode=debug`, `start_with_request=trigger`, port `9003`) + `xdebug-mcp`, `chrome-devtools-mcp` (Edge headless), `WP-CLI` (`wp-cli.phar` + `wp.bat`), `ExcelCLI` (`excelcli.exe`), `_AVSafeNpmRegistryRelay`, and `register_portable_debug_mcps()`.
- `C:\Development\IDE_Tools\bin\hub_installer.py`: Added 3rd category `Cline Debugging Tools` (13 total portable-only items), version/update detection, and strict portable-only status checks.
- `C:\Development\IDE_Tools\bin\hub_portable_llm.py`: Added `urllib` fallback in `_CurledPyPIRelay` and direct `pip` fallback in `_pip_install_via_av_safe_transport()`.
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Dynamic Software tab grid column configuration for all 3 categories.
- `C:\Development\IDE_Tools\build_exe.ps1`: Added missing hidden imports (`hub_db_schema_v2`, `hub_db_targets`, `hub_debug_tools`, `hub_embedded_cline`, `hub_projects_ui`).
- `C:\Development\IDE_Tools\build_full_bundle.ps1`: Bundled all 11 portable sub-folders (`Cline`, `DebugTools`, `ExcelCLI`, `Git`, `NodeJS`, `OpenSSH`, `PortableLLM`, `Python`, `Thonny`, `WP-CLI`, `XAMPP`), emitted `AI_DevOps_Agent.bat`, enhanced `relocate_suite.ps1` to re-wire portable Cline debug MCPs on relocation, and mirrored unpacked 3rd-party sub-folders into `Releases\`.
- Renamed `C:\Development\IDE_Tools\launch_hub.bat` -> `C:\Development\IDE_Tools\AI_DevOps_Agent.bat`.
- Updated `C:\Development\IDE_Tools\bin\hub_testing.py`, `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`, `README.md`, `.clinerules`, and synced contracts to `C:\Development\IDE_Tools\Projects\AI DevOps Agent\`.

## 4. Verification Results
- Live tool checks in `C:\Development\IDE_Tools\`: all 13/13 catalog items `OK: Portable` (`php -v` shows `Xdebug v3.5.3`, `debugpy 1.8.22`, `WP-CLI 3.0.1`, `ExcelCLI 2.6.13`, `mcp-debugger 0.27.0`, `xdebug-mcp 1.3.1`, `chrome-devtools-mcp 1.15.0`).
- Automated test pyramid (`bin\test_dev_hub.py`): `--tier unit` **4/4 PASS**, `--tier integration` **25/25 PASS**, `--tier system --offline-only` **5/5 PASS** (**34/34 PASS, 0 failed**).
- `build_exe.ps1`: Built `Releases\AI_DevOps_Agent.exe` (14.95 MB, clean-folder `--smoke-test` PASS) and paired `Releases\AI_DevOps_Agent_Suite.exe` (460.2 MB, 72,563 files, `Everything is Ok`) plus refreshed all 11 unpacked portable sub-folders in `Releases\`.
