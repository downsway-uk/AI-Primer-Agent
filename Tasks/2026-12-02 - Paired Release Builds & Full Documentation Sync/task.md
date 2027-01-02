# Task: Paired Release Builds & Full Documentation Sync

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
1. Ensure that whenever `Releases\AI_DevOps_Agent.exe` is built (`build_exe.ps1`), a fresh synchronized `Releases\AI_DevOps_Agent_Suite.exe` is automatically built alongside it.
2. Bring all project documentation, rules, and test plans (`Project.md`, `Specifications.md`, `Testing.md`, `README.md`, `.clinerules`, and `Projects\AI DevOps Agent\.clinerules`) 100% up to date.

## 2. Findings / Root Cause
- `build_exe.ps1` previously built only `Releases\AI_DevOps_Agent.exe`, leaving `Releases\AI_DevOps_Agent_Suite.exe` stale unless `build_full_bundle.ps1` was manually run afterward.
- Several living docs (`README.md`, `Projects\AI DevOps Agent\.clinerules`, `Specifications.md` Section 1, `Testing.md` headers & checklist) still referenced earlier `SPEC-01..21` / `TEST-01..22`, `:8088`, or retired `VSCodium`/`PuTTY` tools.

## 3. Changes Made
- `C:\Development\IDE_Tools\build_exe.ps1` & `C:\Development\IDE_Tools\build_full_bundle.ps1`:
  - Wired `build_exe.ps1` to automatically invoke `build_full_bundle.ps1` after the standalone EXE clean-folder smoke test passes (with `-SkipSuite` used internally by `build_full_bundle.ps1 -RebuildExe` to prevent recursion).
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` (`TEST-24`):
  - Added automated assertion confirming `build_exe.ps1` invokes `build_full_bundle.ps1` and `-SkipSuite` recursion guard is present in both scripts.
- Synchronized all living documentation & rules:
  - `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Project.md` (`REQ-001`–`REQ-012`, `:11438`, `hub_paths.py`, paired release builders)
  - `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Specifications.md` (Section 1.1–1.2, `SPEC-22`, `SPEC-32` updated for `:11438`, `--parallel 1`, AV-safe transport, Live HF GGUF Search + hyperlinks + MTP filtering, paired `build_exe.ps1` -> `build_full_bundle.ps1`)
  - `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Testing.md` (`TEST-01`–`TEST-33`, updated `TEST-23`/`24`/`27`/`28`, Pre-Release Gate Checklist, Visual Smoke Checklist)
  - `C:\Development\IDE_Tools\README.md`, `C:\Development\IDE_Tools\.clinerules`, `C:\Development\IDE_Tools\Projects\AI DevOps Agent\.clinerules`
- Executed `build_exe.ps1` to rebuild both `Releases\AI_DevOps_Agent.exe` and `Releases\AI_DevOps_Agent_Suite.exe` (plus `Releases\README.txt`) with all latest features and fixes.

## 4. Verification Results
- PowerShell syntax check (`Parser::ParseFile`): `build_exe.ps1` (`0` errors), `build_full_bundle.ps1` (`0` errors).
- Paired `build_exe.ps1` build: rebuilt `Releases\AI_DevOps_Agent.exe` (`14.84 MB`, clean-folder smoke test PASS) AND automatically rebuilt `Releases\AI_DevOps_Agent_Suite.exe` + `Releases\README.txt`.
- `bin\test_dev_hub.py`: `--tier unit` **4/4 PASS**, `--tier integration` **24/24 PASS**, `--tier system --offline-only` **5/5 PASS** (including live `TEST-28` on Slot 1 `:11438`).
