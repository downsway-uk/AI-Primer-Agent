# Task: Automatic GitHub Update Detection & Atomic Self-Upgrade (`AI_Primer_Agent.exe`)

## 1. Goal / Symptom
Enhance `AI_Primer_Agent.exe` to automatically detect when updates are available from `https://github.com/downsway-uk/AI-Primer-Agent` and allow the user to upgrade cleanly to the latest version.

## 2. Findings / Root Cause
- Previously, `AI_Primer_Agent.exe` had no built-in self-update detector or in-place upgrade workflow (only 3rd-party portable tools in `hub_installer.py` had update checks).
- Inspecting `https://github.com/downsway-uk/AI-Primer-Agent` confirmed that `AI_Primer_Agent.exe` is currently published directly on `main` (with GitHub Contents API providing exact Git blob SHA-1 and raw download URL) while tagged GitHub Releases may also be used.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_updater.py` (new):
  - Added `APP_VERSION = "2.1.0"`, version comparison helpers, Git blob SHA-1 / SHA-256 & PE `MZ` header verifier (`verify_downloaded_exe`), AV-safe `curl.exe --ssl-no-revoke` transport + `urllib` fallback, dual-channel `check_for_app_update()` (GitHub Releases + `main` branch + zero-quota Atom fallback + local-dev downgrade guard), `download_update_exe()`, `build_windows_update_script()` (ASCII PowerShell 5.1 PID-wait atomic swap + `.bak` rollback + `--post-upgrade` relaunch), `apply_downloaded_upgrade()`, `run_post_upgrade_refresh()`, and centered `AppUpdateDialog` with blue progress bar.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added clickable bottom-right version/update badge (`app_update_badge_lbl`), hidden-by-default single-line top notification banner (`_update_banner_bar` with `Upgrade Now`, `GitHub`, `Later`), background startup check (6-hour cooldown, skipped in headless tests), Skip persistence (`app_update_skipped_id`), and `--post-upgrade` CLI flag.
- `c:\Development\AI\AI Agents\AI Primer Agent\Scripts\build_exe.ps1`:
  - Read `APP_VERSION` dynamically from `bin\hub_updater.py` for PE version stamping and added `"hub_updater"` to `$hidden_mods`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added comprehensive unit, mock-HTTP, and live GUI tests in `TEST-04` and `TEST-11`, documented `SPEC-65`, and recorded verification results.

## 4. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
