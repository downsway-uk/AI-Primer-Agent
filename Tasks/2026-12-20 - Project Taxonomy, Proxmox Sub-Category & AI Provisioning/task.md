# Task: High-Level Project Taxonomy, Sub-Categories (incl. Proxmox VE), Standalone App & AI Scope Provisioning

## 1) Goal / Symptom
Refine Project properties so Project Type is a high-level extensible category (`IT Services`, `Software Application`, `WordPress & Websites` + custom types), with rich Sub-Categories (including `Proxmox VE & Virtualization`, Windows AD/Entra, macOS, Linux, Docker Compose, Monitoring/Logs, Network/Devices, Information Security, programming languages + Preferred IDE, and WordPress/Novamira/Websites), a Standalone Application (Core AI Primer Agent) toggle, and AI-driven dynamic skill/tool/template provisioning based on project scope.

## 2) Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_projects.py`: Added `HIGH_LEVEL_PROJECT_TYPES`, `PREFERRED_IDES`, `PROJECT_TAXONOMY` (with `Proxmox VE & Virtualization` under `IT Services`), `list_project_types()`, `list_subcategories_for_type()`, `normalize_project_type_and_subcategories()`, and `resolve_subcategory_bundle()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_backend.py`: Added additive columns `subcategories_json`, `scope_description`, `is_standalone_app`, `preferred_ide` on `projects` (plus `"Proxmox VE"` in `SERVICE_APPS`), `set_project_properties()`, `get_custom_project_types()`, and `add_custom_project_type()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_skills.py`, `bin\hub_child_builder.py`, `Skills\app-owner-onboarding\SKILL.md`: Added `Proxmox VE` / AD / Entra / Network / InfoSec / Novamira skill & stack detectors, schema v2 `app_profile.json`, `build_ai_provisioning_brief()`, and **Workflow C — Scope-Driven Dynamic Provisioning**.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py`, `bin\dev_hub.py`: Updated `Project Details` with high-level Project Type + `+` Add Custom Type button, dynamic Sub-Categories checkbox grid, Scope/Description + `AI Provision` button, `Standalone Application` toggle, `Preferred IDE` dropdown (for `Software Application`), and full SQLite + `app_profile.json` persistence.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`: Added automated tests in `TEST-12` covering high-level types, custom type creation, `Proxmox VE & Virtualization` + all `IT Services` / `Software Application` sub-categories, `Preferred IDE`, `Standalone Application`, and Workflow C AI scope provisioning.
- `C:\Development\AI\AI Agents\AI Primer Agent\Specifications.md` (`SPEC-61`), `Testing.md`, and `Projects\AI Primer Agent\` mirrors.

## 3) Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)**; `TEST-14` silent Regression Pack `56P/10NS/0NA/0F`.
- `Scripts\build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` with `SMOKE_OK` and `SETUP_SMOKE_OK`.
- `Scripts\sync_to_github.ps1`: Clean sync to `C:\Development\GitHub\AI-Primer-Agent` (`Audit PASS`, 0 secrets, 0 files >50 MB).
