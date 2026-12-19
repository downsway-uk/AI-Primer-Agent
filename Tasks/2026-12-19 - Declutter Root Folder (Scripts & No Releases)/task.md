# Task: Declutter Root Folder (Scripts\ & Remove Releases\)

## 1. Goal / Symptom
Declutter the workspace root (`C:\Development\AI\AI Agents\AI Primer Agent`) by moving all root script files (`*.ps1`, `*.bat`) into `Scripts\`, removing the `Releases\` folder, storing `AI_Primer_Agent.exe` and `ReadMe.txt` directly in the workspace root, and ensuring all scripts, Python modules, builds, GitHub sync, and tests continue to work seamlessly.

## 2. Findings / Root Cause
- 8 root script files (`AI_Dev_Setup.ps1`, `AI_Primer_Agent.bat`, `build_exe.ps1`, `build_full_bundle.ps1`, `dev_hub.ps1`, `Manage-ClineSessions.ps1`, `relocate_suite.ps1`, `sync_to_github.ps1`) resolved the workspace root via `$MyInvocation.MyCommand.Path` / `$PSScriptRoot` assuming they lived directly in root.
- `build_exe.ps1`, `build_full_bundle.ps1`, `bin\hub_github.py`, `bin\hub_setup_ui.py`, `.gitignore`, and `bin\test_dev_hub.py` referenced `Releases\` and `Releases\README.txt`.
- `.clineignore` ignored `Scripts/`.

## 3. Changes Made
- Moved all 8 root scripts into `C:\Development\AI\AI Agents\AI Primer Agent\Scripts\`.
- Moved `Releases\README.txt` to `C:\Development\AI\AI Agents\AI Primer Agent\ReadMe.txt` and removed `C:\Development\AI\AI Agents\AI Primer Agent\Releases\`.
- Updated `Scripts\build_exe.ps1`, `Scripts\build_full_bundle.ps1`, `Scripts\dev_hub.ps1`, `Scripts\relocate_suite.ps1`, `Scripts\sync_to_github.ps1`, and `Scripts\AI_Dev_Setup.ps1` to resolve the workspace root from `Scripts\` cleanly and output `AI_Primer_Agent.exe` + `ReadMe.txt` directly to root.
- Updated `bin\hub_github.py`, `bin\hub_setup_ui.py`, `bin\hub_db.py`, `bin\test_dev_hub.py`, `.gitignore`, `.clineignore` (un-ignored `Scripts/`), `.clinerules`, `README.md`, `ReadMe.txt`, `Project.md`, `Specifications.md`, `Projects\AI Primer Agent\README.md`, `Projects\AI Primer Agent\Specifications.md`, and `github-repo-ops\SKILL.md` mirrors.

## 4. Verification Results
- PowerShell AST syntax validation (`Parser::ParseFile`): `0` errors across all 7 `.ps1` files in `Scripts\`.
- Live script checks: `Scripts\relocate_suite.ps1 -NoLaunch` (exit `0`), `Scripts\dev_hub.ps1 -List` (exit `0`), `Scripts\sync_to_github.ps1` to temp GitHub dir (`exe=True readme=True scripts=True no_releases=True`).
- `Scripts\build_exe.ps1`: built `AI_Primer_Agent.exe` (`15.86 MB`) directly in root with `SMOKE_OK frozen=True` and `SETUP_SMOKE_OK frozen=True` (no `Releases\` folder created).
- Full automated pre-release test gate (`Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`): **15/15 PASSED (0 failed)** + **66-test silent Regression Pack (`0F`)**.
