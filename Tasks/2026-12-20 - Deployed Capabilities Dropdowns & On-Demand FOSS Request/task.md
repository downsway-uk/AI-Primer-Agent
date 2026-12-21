# Task: Deployed Skills / Tools / Templates Dropdowns & On-Demand Attach / AI FOSS Sourcing

## 1) Goal / Symptom
Support the application's role as an AI Agent Primer & Tutorial by exposing read-only `Skills`, `Tools`, and `Templates` dropdowns on every `Project`, `Workspace`, and `Task` card, and enabling users to request additional Skills, Tools, or Templates on demand (instant local attach if already in the app; Free & Open Source AI sourcing/creation & deployment if not).

## 2) Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_capabilities.py` (new): Implemented `list_catalog_assets()`, `get_deployed_capabilities()`, `load_attached_capabilities()`, `save_attached_capability()`, and `attach_or_request_capability()` (instant local catalog attach + `.cline\skills` sync vs. Free & Open Source ONLY Cline prompt).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`: Re-exported `get_deployed_capabilities`, `list_catalog_assets`, and `attach_or_request_capability`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py`: Added the reusable `Deployed:` bar (read-only `Skills (N)`, `Tools (N)`, `Templates (N)` dropdowns + `+ Add / Request` dialog & two-path attach/AI handler + pre-save attachment overlay) to `Project Details`, `Workspace Details`, and `Task Details`.
- `C:\Development\AI\AI Agents\AI Primer Agent\Skills\app-owner-onboarding\SKILL.md`, `Scripts\build_exe.ps1`, `bin\test_dev_hub.py`, `Specifications.md` (`SPEC-62`), `Testing.md`, and `Projects\AI Primer Agent\` mirrors.

## 3) Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (`41` compiled Python modules, `TEST-14`: `56P/10NS/0NA/0F`).
- `Scripts\build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` with `SMOKE_OK` and `SETUP_SMOKE_OK`.
- `Scripts\sync_to_github.ps1`: Clean sync to `C:\Development\GitHub\AI-Primer-Agent` (`Audit PASS`, 0 secrets, 0 files >50 MB).
