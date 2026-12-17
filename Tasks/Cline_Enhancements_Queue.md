# Cline Ingestion Queue — Outstanding Error Reports & Enhancement Requests

- **Exported At:** `2026-12-13T08:59:46`
- **Outstanding Items:** `1`
- **Machine-Readable Queue:** `C:\Development\IDE_Tools\Tasks\Cline_Enhancements_Queue.json`

## Instructions for Cline
1. Review every item below in priority order (**High -> Medium -> Low**, fixing **Error Reports** before **Enhancement Requests**).
2. Implement each fix/enhancement cleanly using the listed **Application Area**, **UI Element**, and **Suggested Source Files**.
3. **Mandatory Regression Pack Update:** For EVERY item resolved, add or update corresponding automated test assertions in:
   - `bin/test_dev_hub.py` (core unit/integration/UI test suite)
   - `bin/hub_regression_runner.py` (silent regression test pack)
4. Run `Thonny\python.exe -u bin\test_dev_hub.py --offline-only` to **100% PASS (0 failed)**.
5. Mark resolved items `Closed` in SQLite via `hub_db.close_enhancement(<id>)` (which automatically stamps `closed_at`), update living docs (`Specifications.md`, `Testing.md`, `Project.md`), and rebuild `Ai_Agent_Assistant.exe` + `Ai_Agent_Assistant_Setup.exe` via `build_exe.ps1`.

## Summary Table

| ID | Priority | Type | Status | Project / Workspace / Task | Application Area | UI Element | Title | Created |
| :---: | :---: | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| #1 | **Medium** | Error Report | Open | localhost | Active Workspace | Status RAG Header | Active Workspace is incorrectly reporting Active LLM: None (Offline) when LLM 1 and LLM 3 there are both 'Active' (i.e. online). | 2026-12-13T08:54 |

## Detailed Item Specifications

### [#1] (Medium | Error Report) Active Workspace is incorrectly reporting Active LLM: None (Offline) when LLM 1 and LLM 3 there are both 'Active' (i.e. online).
- **Status:** `Open` | **Created:** `2026-12-13T08:54:58`
- **Parent Context:** Workspace: `localhost`
- **Application Area:** `Active Workspace` -> **UI Element:** `Status RAG Header`
- **Suggested Files:** `bin/dev_hub.py`, `bin/hub_portable_llm.py`
- **Details / Steps / Expected Result:**
  Active Workspace is incorrectly reporting Active LLM: None (Offline) when LLM 1 and LLM 3 there are both 'Active' (i.e. online).
- **Required Regression Test Update:** Add/update test case verifying item `#1` in `bin/test_dev_hub.py` and `bin/hub_regression_runner.py`.
