# Task: Normalized Targets/Services/Folders (@short_name), Platform+Service Skills, Guided Playbooks & Zero Floating Forms

## 1. Goal / Symptom
Enhance AI DevOps Agent with:
1. Application-level normalized **Targets -> Child Services & Folders** storage with unique **`@short_name`** shorthand aliases and `service_app` metadata, optionally attachable to Projects, Tasks, Task Actions, Tests, and Test Actions.
2. Move Target Computers management out of `System Administration` into an on-demand **inline** panel inside `Console`.
3. Automatic loading & workspace sync of appropriate open-standard (`agentskills.io`) **Agent Skills** whenever a Platform or Target Service/Protocol is selected (expanding Platforms to 7 by adding `PHP` and `C / C++`).
4. User-friendly inline **Playbooks** guided forms (Captions, Placeholders, Dropdown Lists, Dynamic Service Overlays, `@short_name` bindings, Live Compiled LLM Brief preview) for creating optimal Cline/LLM instructions across Projects, Tasks, Task Actions, Tests, and Test Actions.
5. **Zero floating application forms** — mount all application forms inline inside their parent panel.

## 2. Findings / Root Cause
- `hub_db_schema_v2.py` already provided a 3NF `targets` table (`parent_target_id`, `canonical_key`) and all 5 entity junction tables, needing only `short_name` (unique index + backfill) and `service_app` extensions.
- Target Computers previously lived under `System Administration`, and several legacy forms (`ProjectPlatformDialog`, `OpenProjectDialog`, `HistoryDialog`, `HighLevelMIDialog`, Quick LLM) still spawned floating `tk.Toplevel` windows.
- `C:\Development\IDE_Tools\Skills\` held 22 validated open-standard skills; adding `hub_skills.py` enables deterministic Platform + Service + Activity skill selection and non-destructive `.cline/skills/` sync.

## 3. Changes Made
- **Schema & Target Hierarchy:**
  - `C:\Development\IDE_Tools\bin\hub_db_schema_v2.py` (added `short_name`, `service_app`, `SERVICE_APPS`, `normalize_short_name`, `ensure_unique_short_name`, idempotent migration + backfill + unique index, updated `v_project_available_targets`)
  - `C:\Development\IDE_Tools\bin\hub_db_targets.py` (added `upsert_child_service`, `upsert_child_folder`, `delete_target`, `list_target_hierarchy`, `format_target_short_summary`, `format_target_lookup_options`, `expand_shorthand_references`)
  - `C:\Development\IDE_Tools\bin\hub_db.py` (seeded `PHP`, `C / C++`, and `service_app` options in `lookup_values`)
- **Skills, Playbooks & Backend:**
  - `C:\Development\IDE_Tools\bin\hub_skills.py` (new — Platform + Service + Activity open-standard skill resolver, non-destructive workspace `.cline/skills/` sync, Cline skill-directive builder)
  - `C:\Development\IDE_Tools\bin\hub_playbooks.py` (new — Playbooks catalog for all 5 entity levels, 7 Platforms, SysOps/Dev activities, Service Field Overlays, validation & LLM-optimal brief compiler)
  - `C:\Development\IDE_Tools\bin\hub_backend.py` (added `PHP` & `C / C++` Platforms, re-exported new APIs, injected Active Skills & `@short_name` target expansions into `build_session_context`)
  - `C:\Development\IDE_Tools\bin\hub_projects.py` + `C:\Development\IDE_Tools\Projects\Templates\PHP\*` + `C:\Development\IDE_Tools\Projects\Templates\C - C++\*` (full 6-file templates for all 7 Platforms)
- **Inline Zero-Floating UI:**
  - `C:\Development\IDE_Tools\bin\hub_targets_ui.py` (new — inline `InlineTargetsManagerPanel` hosting hierarchical Targets/Services/Folders Registry + moved `Live Connections (3 Slots)` inside `Console`)
  - `C:\Development\IDE_Tools\bin\hub_playbook_ui.py` (new — `PlaceholderEntry`, `PlaceholderText`, `InlinePlaybookPanel`)
  - `C:\Development\IDE_Tools\bin\hub_inline_panels.py` (new — `InlineNewProjectPanel`, `InlineOpenProjectPanel`, `InlineHistoryPanel`, `InlineMIPanel`)
  - `C:\Development\IDE_Tools\bin\dev_hub.py` & `C:\Development\IDE_Tools\bin\hub_projects_ui.py` (removed `Target Computers` from `System Administration`, mounted inline `Targets & Svcs` & `Playbook` in `Console` + `Projects, Tasks & Testing`, added `Active Skills` bar, replaced floating dialogs with parent-panel inline frames)
- **Tests & Living Contracts:**
  - `C:\Development\IDE_Tools\bin\test_dev_hub.py` (updated `TEST-10`/`TEST-11`, added `TEST-35`)
  - `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Specifications.md` (added `SPEC-35`)
  - `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Testing.md` (added `TEST-34`/`TEST-35`, updated Section 5)

## 4. Verification Results
- `Thonny\python.exe bin\test_dev_hub.py --offline-only`: **`35/35 PASS (0 failed)`** (`TEST-06` skipped offline; `TEST-28` live chat passed on Slot 1; `TEST-33` verified all 7 Platform 6-file templates; `TEST-35` verified normalized Targets -> Services/Folders + `@short_name` dedup/expansion, Platform + Service Skills resolution & workspace sync, Playbooks across all 5 entity types + Service Overlays + LLM brief compiler, and zero floating `tk.Toplevel` windows).
