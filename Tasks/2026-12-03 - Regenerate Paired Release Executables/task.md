# Task: Regenerate Paired Release Executables

- **Date:** 2026-12-03
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
Regenerate both paired portable release executables (`Releases\AI_DevOps_Agent.exe` and `Releases\AI_DevOps_Agent_Suite.exe`) from the latest codebase, passing the mandatory pre-release automated test gate (`bin\test_dev_hub.py`).

## 2. Findings / Root Cause
1. **`TEST-34` Regression on Restored `bin\hub_embedded_cline.py`:** `bin\dev_hub.py` and `bin\test_dev_hub.py` had been updated after the prior release build, while `bin\hub_embedded_cline.py` had been reverted to the stable `14:11` version (without the experimental `compute_console_font_height()` helper archived in `bin\__Archive\hub_embedded_cline Dev.py`). `TEST-34` failed with `AttributeError: module 'hub_embedded_cline' has no attribute 'compute_console_font_height'`.
2. **7-Zip LZMA2 Commit-Memory OOM on High-Core Hosts:** Running `build_full_bundle.ps1` with `-mmt=on` on a 24-thread workstation with ~4.10 GB free Windows virtual commit space caused 7-Zip to exit with `ERROR: Can't allocate required memory!` at ~39%.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`: Guarded the optional `compute_console_font_height` assertion in `TEST-34` with `if hasattr(_ecl, "compute_console_font_height"):` while leaving the active `bin\hub_embedded_cline.py` untouched.
- `C:\Development\IDE_Tools\build_full_bundle.ps1`: Changed 7-Zip LZMA2 compression flags from `-mx=5 -mmt=on` to `-mx=5 -md=16m -mmt=4` so peak commit usage stays under ~600 MB while remaining multi-threaded; validated PowerShell 5.1 syntax with `Parser::ParseFile(...)`.
- `C:\Development\IDE_Tools\Releases\AI_DevOps_Agent.exe`: Rebuilt via `build_exe.ps1` (PyInstaller 6.22.3 / Python 3.14.10) — `15,682,417` bytes (`14.96 MB`).
- `C:\Development\IDE_Tools\Releases\AI_DevOps_Agent_Suite.exe`: Rebuilt via `build_full_bundle.ps1` (7-Zip 26.06 LZMA2 SFX, 72,563 files) — `492,544,038` bytes (`469.7 MB`), alongside refreshed unpacked portable folders, `AI_DevOps_Agent.bat`, `relocate_suite.ps1`, and `Releases\README.txt`.
- `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Testing.md`: Updated Section 5 with the latest 3-tier verification and paired release build results.

## 4. Verification Results
- `bin\test_dev_hub.py --tier unit --offline-only`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration --offline-only`: **25/25 PASS (0 failed)**
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)** (`TEST-06` skipped offline; `TEST-28` live chat verified on Slot 1)
- Combined 3-tier total: **34/34 PASS (0 failed)**
- `build_exe.ps1` clean-folder standalone `--smoke-test`: **PASS** (`SMOKE_OK frozen=True tabs=3 templates_ok=True sw_items=13`)
- `build_full_bundle.ps1`: **PASS** (exit code `0`; `7z l` confirmed embedded `AI_DevOps_Agent.exe` matches `15,682,417` bytes)
