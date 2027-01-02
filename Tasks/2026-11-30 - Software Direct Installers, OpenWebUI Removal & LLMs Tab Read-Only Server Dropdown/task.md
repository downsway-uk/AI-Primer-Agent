# Task: Software Direct Installers, OpenWebUI Removal & LLMs Tab Read-Only Server Dropdown

## 1. Goal / Symptom
1. Remove Open WebUI from the Software tab (`Local LLM Servers`), since it is a frontend/RAG proxy rather than a model host.
2. Convert the LLMs tab `Name:` field into a dropdown populated with active LLM servers the Hub is aware of (active Local LLM Servers from the Software tab + active previously entered LAN/Cloud servers).
3. Make LLMs tab server properties read-only by default, requiring an `Update` button (with `Cancel` rollback and automatic re-lock on `Test & Save`) to prevent accidental changes.
4. Upgrade Software tab `Install` mode to download and initiate official Windows installers directly via stdlib `urllib` instead of opening vendor web pages (e.g., AnythingLLM when `winget` is absent).

## 2. Findings / Root Cause
- `openwebui` was inherited from `SysOps\bin\sysops_installer.py` into `bin\hub_installer.py` under `Local LLM Servers`.
- On PCs without `winget`, `sysops_installer.install_item()` fell straight through to `webbrowser.open(url)` for installer-only entries like AnythingLLM, Jan, Zed, Geany, Phoenix Code, Visual Studio Community, Git, Node.js, Python, PuTTY, WinSCP, XAMPP, and .NET SDK.
- `llm_slots` only tracked the 3 active slots, so previously entered LAN/Cloud servers were lost whenever a slot was reassigned, and all card inputs remained editable at all times.

## 3. Changes Made
- `C:\Development\IDE_Tools\SysOps\bin\sysops_installer.py` — Added `resolve_github_release_asset()`, `_resolve_dynamic_installer()` (`nodejs_lts`, `dotnet_9`, `python_win`, `xampp_win`), `resolve_direct_installer()`, `_download_file_stream()`, `_validate_installer_binary()` (rejects HTML pages & checks MZ/MSI/PK magic bytes), `_launch_installer()` (`os.startfile` / `msiexec /i` / WP-CLI `.phar`), `_download_and_launch_installer()`, and `_download_zip_url()`; added verified `installer_re` / `installer_url` / `installer_resolver` / `portable_zip_url` metadata across catalog items.
- `C:\Development\IDE_Tools\bin\hub_installer.py` — Removed `openwebui` from `CATALOG` & `NOTES`, added direct installer metadata for Hub-specific entries (`vscommunity`, `thonny`, `phoenix`, `geany`, `xampp`, `wpcli`, `dotnet`), updated pre/post-install hover notes, and exported `resolve_direct_installer()`.
- `C:\Development\IDE_Tools\bin\hub_db.py` — Added SQLite `llm_servers` registry table, `upsert_llm_server()`, `list_llm_servers()`, automatic seeding from `llm_slots`, and automatic server mirroring on `save_llm_slot()`.
- `C:\Development\IDE_Tools\bin\hub_backend.py` — Added server-named DPAPI vault key lookup (`_server_vault_key`), `is_llm_server_active()`, and `discover_active_llm_servers()` combining active Software Tab Local LLM Servers and active previously entered LAN/Cloud servers (with strict loopback filtering so RFC1918 LAN hosts are preserved).
- `C:\Development\IDE_Tools\bin\dev_hub.py` — Converted `Name:` to `ttk.Combobox` on all 3 LLMs tab cards, wired `_set_llm_slot_edit_mode()` (Read-Only by default while preserving Green/Red `Enabled`/`Disabled` badge colors), added `Update` / `Cancel` button with snapshot rollback, auto-population + silent model fetch on known server selection (`_on_llm_name_selected()`), automatic re-lock on `Test & Save`, and background active server discovery inside `_probe_all_llm_slots()`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`, `Projects\AI DevOps Agent\Specifications.md`, `Projects\AI DevOps Agent\Testing.md` — Added `SPEC-23` and `TEST-24`.

## 4. Verification Results
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all --offline-only` -> **24/24 PASS (0 failed)**
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all` -> **24/24 PASS (0 failed)**
