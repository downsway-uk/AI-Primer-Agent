# Task: Streamlined New Project & AI Onboarding Workflow

## 1. Goal / Symptom
Add a dedicated **`New Project`** button directly before **`Open Project`** in the Console toolbar that opens a streamlined 1-screen onboarding workflow allowing users to:
- Enter a high-level project summary,
- Choose between **Project in AI Primer Agent Portfolio** vs. **New Standalone Application**,
- Select an existing **Project Type** or enter a **new custom Project Type**, and
- Pick a new or pre-existing folder via a folder picker dialog — automatically scanning existing folder contents, pre-filling `Project Details`, and launching Cline in Plan mode to discover existing functionality, ask only for missing details, and provision FOSS Skills/Tools/Templates when a custom Project Type is requested.

## 2. Findings / Root Cause
- Existing project creation required opening an uninitialized folder via `Open Project` and filling a dense multi-section form.
- Existing `app_profile.json` updates authored by Cline during onboarding did not automatically sync back into SQLite `Project Details`.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_child_builder.py`: Added `_parse_git_origin_url()` (credential-stripping), `inspect_folder_for_project_details()`, `build_new_project_onboarding_prompt()`, and `sync_project_details_from_profile()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`: Re-exported the new folder-inspection, onboarding-prompt, and profile-sync helpers.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_project_wizard_ui.py`: Added streamlined `InlineNewProjectForm` (Setup Kind radio toggle, Folder Picker + live pre-scan badge with 1-click `Open Existing Project`, Project Name, Project Type + `+ New Custom Project Type...`, High-Level Summary, and `Create & Onboard with Cline` / `Create Without Cline`).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Added uniform **`New Project`** button immediately before **`Open Project`**, wired `_new_project_dialog()` + `_finalize_new_project_form()`, and wired `sync_project_details_from_profile()` when opening Project Explorer.
- `C:\Development\AI\AI Agents\AI Primer Agent\Skills\app-owner-onboarding\SKILL.md`: Documented automatic `app_profile.json` → SQLite `Project Details` sync.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py` & `Testing.md`: Updated `TEST-11` toolbar assertion and added `TEST-12` end-to-end assertions for `InlineNewProjectForm`, pre-scan detection, custom Project Type Workflow C prompt, and `app_profile.json` → SQLite `Project Details` sync.

## 4. Verification Results
- Verified via `Scripts\build_exe.ps1` (`15/15` `test_dev_hub.py --offline-only`, `10/10` `test_llm_transport.py`, `TK-CALLBACK-GATE` 0 errors, rebuilt `AI_Primer_Agent.exe`, and both frozen smoke tests passing).
