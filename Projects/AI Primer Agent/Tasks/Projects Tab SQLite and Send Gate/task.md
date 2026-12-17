# Task: Projects Tab SQLite and Send Gate

- **Topic:** Python
- **Updated:** 2026-11-29T10:51:59
- **Agent:** Cline
- **LLM:** gemini / gemini-4-neon

## Task Transcript

### Agent

## 1. Goal
- Change Console Send button caption to 'Send' and enable it only when instruction text is non-empty (plus all readiness gates green).
- Mark active Task dirty immediately as soon as the user types/edits an instruction or changes Project folders, targets, topic, Web Stack, Agent, or LLM so Task Save enables and Load switches to ReLoad right away.
- Persist unsent draft text, Agent, and LLM metadata per Task (task.json, task.md, SQLite).
- Add a lightweight SQLite-backed Projects & Tasks management tab (top toolbar + Status/BRAG/Topic filters + Search, middle Treeview, bottom Details & Update form with Save Update & Cancel).

## 2. Changes Made
- Created C:\Development\IDE_Tools\hub_bin\hub_db.py (stdlib sqlite3 with contextmanager auto-close, zero credentials, %LOCALAPPDATA%\DevHub\hub.db).
- Updated C:\Development\IDE_Tools\hub_bin\hub_projects.py & hub_backend.py (draft_prompt, agent, llm_provider, llm_model, llm_base_url persistence + hub_db exports).
- Updated C:\Development\IDE_Tools\dev_hub.py (4-tab UI with Projects tab, Send caption + non-empty gate, live _on_input_change dirty detection, Agent/LLM save & restore).
- Updated Specifications.md (SPEC-01, SPEC-04, SPEC-14, SPEC-15), Testing.md, README.md, Project.md, and hub_bin\test_dev_hub.py (TEST-15).

## 3. Verification Results
- Full Pre-Release Suite (hub_bin\test_dev_hub.py): 15/15 PASS (0 failed, exit 0) including 62 zero-clipping button checks across all 4 tabs.
- Offline Mode (--offline-only): 15/15 PASS (TEST-06 skipped, 0 failed, exit 0).
