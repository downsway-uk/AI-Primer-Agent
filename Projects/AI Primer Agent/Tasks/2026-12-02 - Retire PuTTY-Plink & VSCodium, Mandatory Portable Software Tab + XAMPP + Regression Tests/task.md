# Task: Retire PuTTY/Plink & VSCodium, Mandatory Portable Software Tab + XAMPP + Regression Tests

## 1. Goal / Symptom
- Retire `putty.exe` and `plink.exe` across the Hub and SysOps remote dispatcher.
- Simplify the **Software** tab and installer code to support **only** the 8 mandatory portable-only software items installed into sub-folders under the selected **Target** directory (`<Target>\<SubFolder>\`):
  1. `Core Components`: **Python 3**, **Node.js LTS**, **Git / Git Bash**, **OpenSSH Client (ssh/scp)**
  2. `Mandatory Tools & AI`: **Portable LLM + DDG Search (`llama-server :8088`, Portable Only)**, **Thonny**, **XAMPP (Apache / PHP / MariaDB)**, **Cline CLI (npm)** (retiring **VSCodium**)
- Display a compact **`Install`** button per item **only when not yet installed** (hidden once installed) and an **`Install All`** button enabled whenever any mandatory item is missing (disabled once all 8 are installed).
- Ensure regression test packs verify **installing and updating every single one of the 8 mandatory 3rd-party software components**.

## 2. Findings / Root Cause
- Legacy optional PuTTY/Plink branches remained in `SysOps\bin\sysops_backend.py`, `SysOps\bin\sysops-run.ps1`, `SysOps\bin\sysops_installer.py`, `bin\hub_backend.py`, and 5 legacy `connect_*_v2.ps1` / `win-plink*.ps1` scripts.
- `bin\hub_installer.py` previously included `VSCodium + Cline`, omitted portable `XAMPP`, and delegated update checks to `sysops_installer.py` (which lacked portable version detection / latest-release lookup for Python, Node.js LTS, Thonny, XAMPP, and portable `<Target>\Cline\`).
- `find_agent_cli("Cline")` in `SysOps\bin\sysops_backend.py` did not check portable `<IDE_ROOT>\Cline\cline.cmd` first.

## 3. Changes Made
- **Retired PuTTY/Plink:**
  - Deleted `C:\Development\IDE_Tools\SysOps\Linux\connect_linux_v2.ps1`, `MacOS\connect_macos_v2.ps1`, `Windows\connect_windows_v2.ps1`, `Windows\win-plink_v2.ps1`, and `Windows\win-plink.ps1`.
  - Removed `putty` protocol entries, `_ensure_putty_tunnel()`, and switch/probe branches in `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py`, `C:\Development\IDE_Tools\SysOps\bin\sysops-run.ps1`, `C:\Development\IDE_Tools\SysOps\bin\sysops_installer.py`, `C:\Development\IDE_Tools\bin\hub_backend.py`, and `C:\Development\IDE_Tools\bin\hub_projects.py`.
- **Retired VSCodium & Added Portable XAMPP + Full Install/Update Support:**
  - Updated `C:\Development\IDE_Tools\bin\hub_installer.py` to strictly 2 panes / 8 mandatory portable-only items (`Core Components` + `Mandatory Tools & AI`), added SourceForge RSS portable ZIP resolver (`_resolve_xampp_portable_zip()`) and `_install_portable_xampp()` (preserving existing `htdocs\` and `mysql\data\` on update + silent `setup_xampp.bat -refresh`), upgraded `_install_portable_cline()` to `cline@latest`, and implemented self-contained `get_installed_version()`, `fetch_latest_version()`, `check_updates()`, and `update_item()` for all 8 mandatory items.
  - Updated `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py` `find_agent_cli("Cline")` to prioritize portable `<IDE_ROOT>\Cline\cline.cmd`.
  - Removed VSCodium references from `C:\Development\IDE_Tools\bin\hub_backend.py` and `C:\Development\IDE_Tools\bin\dev_hub.py`, and wired Software tab updates to `inst.update_item()`.
- **Regression Test Packs & Living Docs:**
  - Added `verify_mandatory_software_install_and_update()` and SQLite ISO 29119 Regression test case **`TC-REG-002`** in `C:\Development\IDE_Tools\bin\hub_testing.py` testing fresh portable install, update detection (`v1 -> v2`), in-place portable update (preserving XAMPP user sites/DBs & Portable LLM GGUFs), up-to-date re-check, HTML download rejection, and PuTTY/VSCodium retirement across **all 8 mandatory items**.
  - Updated `TEST-08`, `TEST-11`, and `TEST-24` in `C:\Development\IDE_Tools\bin\test_dev_hub.py`.
  - Updated `Specifications.md`, `Testing.md`, `.clinerules`, and `Projects\AI DevOps Agent\Project.md`, mirrored docs into `Projects\AI DevOps Agent\`, and synced `hub.db`.

## 4. Verification Results
- **PowerShell 5.1 Parser Gate:** `SysOps\bin\sysops-run.ps1` -> **PASS (`0` syntax errors)**.
- **Live Portable Resolvers:** Verified live URLs for XAMPP (`xampp-portable-windows-x64-8.2.12-0-VS16.zip`), Node.js LTS (`node-v26.14.0-win-x64.zip`), and Python (`python-3.14.10-embed-amd64.zip`).
- **`bin\test_dev_hub.py --tier unit`:** **4/4 PASS (0 failed)**.
- **`bin\test_dev_hub.py --tier integration`:** **24/24 PASS (0 failed)** — including **`TEST-02`** (`['Cline', 'Direct Chat']`) and **`TEST-24`** (all 8 mandatory items install + update + `TC-REG-002` PASS + per-item `Install` visibility + `Install All` toggle).
- **`bin\test_dev_hub.py --tier system --offline-only`:** **5/5 PASS (0 failed)** — `TEST-11` (132 button checks, 136 hover tips), `TEST-18`, `TEST-22`, `TEST-28` (live Slot 1 Direct Chat + Cline actionable `pwd`/`ls`).
