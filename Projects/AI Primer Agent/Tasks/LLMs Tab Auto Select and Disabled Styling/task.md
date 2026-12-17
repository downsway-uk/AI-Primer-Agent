# Task: LLMs Tab Auto Select and Disabled Styling

- **Topic:** Python
- **Updated:** 2026-11-29T12:06:05
- **Agent:** Cline
- **LLM:** gemini / gemini-4-neon

## Task Transcript

### Agent

## 1. Goal
- Give disabled buttons a clearly distinct background color (#dde1e6) and flat relief, plus concise hover reasons across all controls.
- Gate Projects tab Save Update and Cancel strictly on unsaved edits.
- Replace the Switch LLM popup with a 3-slot LLMs tab (Local, LAN, Cloud) stored in SQLite + DPAPI vault, plus an LLM dropdown on Console (Auto Select first, under Mode/Plan/Web Search).
- Implement Built-in Hybrid Auto Select routing (Local -> LAN -> Cloud, privacy guard, optional Slot 1 tie-breaker, optional external router URL).
- Add LLM RAG indicators (Server+Model online -> Red, Web Search mismatch -> Amber, all OK -> Green) and Project/Task BRAG dots (Green when unpopulated) to Active Folders & Computers.

## 2. Changes Made
- Updated hub_bin/hub_db.py (llm_slots table, load/save helpers, Project/Task BRAG lookups).
- Updated hub_bin/hub_backend.py (probe_llm_slot, activate_llm_slot, select_auto_llm, DPAPI slot API keys).
- Updated dev_hub.py (5-tab UI with LLMs tab, Console LLM dropdown, _set_btn_state distinct disabled styling, Projects dirty-gated Save/Cancel, LLM RAG + BRAG dots + concise hover reasons).
- Updated Specifications.md (SPEC-01, SPEC-15, SPEC-16), Testing.md, README.md, Project.md, and hub_bin/test_dev_hub.py (TEST-16).

## 3. Verification Results
- Full Pre-Release Suite (hub_bin/test_dev_hub.py): 16/16 PASS (0 failed, exit 0) including 82 zero-clipping button checks across all 5 tabs and 78 hover tips.
- Offline Mode (--offline-only): 16/16 PASS (TEST-06 skipped, 0 failed, exit 0).
