# Task: SPEC-32 Simplified Portable-Only Software Tab

## 1. Goal / Symptom
Simplify the **Software** tab and its supporting installer backend in the AI DevOps Agent Hub to support **portable-only** installs into sub-folders under the selected Target directory (`C:\Development\IDE_Tools`) for only:
- All current Core Components (`Python 3`, `Node.js LTS`, `Cline CLI (npm)`, `Git / Git Bash`, `OpenSSH Client (ssh/scp)`)
- `Portable LLM + DDG Search (llama-server :8088, Portable Only)`
- `Thonny`
- `VSCodium + Cline`

Each item displays a compact per-item **`Install`** button **only when uninstalled** (hidden once installed), and the top **`Install All`** button is enabled when one or more items are missing and **disabled** once all items are installed.

## 2. Findings / Root Cause
- `bin\hub_installer.py` previously exposed a 4-category, 20+ item platform-filtered catalog mixing system installers (`winget`/MSI/EXE) with portable archives.
- `bin\dev_hub.py` exposed a Platform dropdown, Portable/Install radio toggles (`inst_mode_v`), per-item checkboxes (`_setup_vars`/`_setup_chks`), and an `Install / Update` button.
- `bin\hub_backend.py` checked `item.get("cat") == "Local LLM Servers"` when discovering active Software-tab LLM servers.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_installer.py`:
  - Replaced the 4-category catalog with a strictly portable-only 2-pane (`Core Components`, `Portable AI & IDEs`) 8-item catalog deploying into `<Target>\<SubFolder>\` (`Python`, `NodeJS`, `Cline`, `Git`, `OpenSSH`, `PortableLLM`, `Thonny`, `VSCodium`).
  - Added safe ZIP extraction with single-folder flattening (`_safe_extract_zip`), official portable asset resolvers (`_resolve_python_embed_zip`, `_resolve_nodejs_lts_zip`, `resolve_portable_asset`), portable `npm install --prefix "<Target>\Cline" cline` + wrapper shim (`_install_portable_cline`), silent PortableGit 64-bit extraction (`_install_portable_git`), and portable VSCodium extraction + automatic `saoudrizwan.claude-dev` Cline extension install (`_install_portable_vscodium_with_cline`).
  - Removed non-portable/winget install flows and unsupported catalog entries.
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Simplified `_build_software_tab()` to remove the Platform selector, Portable/Install radio buttons, and per-item checkboxes; kept `Target:` selector + `...` browse + Portable-Only caption + 3:2 **`Check Status`**, **`Check Updates`**, and **`Install All`** buttons.
  - Updated `_rebuild_software_grid()`, `_refresh_setup_status()`, `_sync_software_install_btn()`, `_install_all_missing()`, and `_install_items()` so each item renders a compact horizontal **`Install`** button (`52x22`) only when `state == "missing"` (hidden when installed) and **`Install All`** automatically disables when all 8 items are installed or while an install job is running.
  - Preserved `Portable LLM` row controls (`Auto-Start`, `Start`, `Stop`, `Models`), hover guidance & health diagnostics, and pure greyscale (`R == G == B`) + bold BRAG status rules.
- `C:\Development\IDE_Tools\bin\hub_backend.py`:
  - Updated `discover_active_llm_servers()` to match Software-tab LLM servers by `item.get("port")` so `portable_llm` (`:8088`) continues auto-discovering cleanly under the `Portable AI & IDEs` category.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Updated `TEST-11`, `TEST-23`, `TEST-24`, and `TEST-29` to verify the 8-item portable-only catalog, portable sub-folder extraction + VSCodium Cline extension install, per-item `Install` button show/hide behavior, `Install All` enable/disable toggling, and button geometry/greyscale invariants.
- `C:\Development\IDE_Tools\Specifications.md`, `C:\Development\IDE_Tools\Testing.md`, `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Project.md`:
  - Documented `SPEC-32` / `REQ-011` and updated traceability + latest verification results.

## 4. Verification Results
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier unit`: **4/4 PASS (0 failed)**
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier integration`: **24/24 PASS (0 failed)** (`TEST-23`, `TEST-24`, `TEST-29` all PASS)
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier system --offline-only`: **`TEST-11` (126 button checks across all 7 tabs), `TEST-18`, `TEST-22` PASS** (`TEST-06` skipped offline; pre-existing external local Jan `:1337` timed out in live `TEST-28`).
- Verified live `check_item()` against `C:\Development\IDE_Tools`: 7/8 items detected as installed (`OK: Portable` / `Installed` / `OK: Portable (+Cline)`), 1/8 (`portable_llm`) missing.
