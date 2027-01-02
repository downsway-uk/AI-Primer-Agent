# Task: Actionable Cline Actions vs Non-Actionable LLM Source Caption & Embedded Test Pack (SPEC-29)

- **Date:** 2026-12-01
- **Project:** AI DevOps Agent
- **Status:** Completed
- **BRAG:** Green

## 1. Goal / Symptom
Distinguish Console commands with an actionable task from conversational / non-actionable prompts:
1. If there **is** an actionable task in the user's command, `Cline` responds with the **actions planned** or **actions taken** (alongside the LLM caption).
2. If there **is not** an actionable task, display the **LLM response** with a clear **caption stating which LLM the response came from**.
3. Embed **both scenarios** thoroughly into the automated test pack (strictly non-destructive actionable tasks such as `pwd`, `ls`, and `trigger login prompt`), SQLite ISO 29119 test cases, and project requirements/solution/testing documentation.

## 2. Findings / Root Cause
- Previously, `_send_chat()` routed every command sent under `Cline` through the autonomous coding-agent CLI without intent classification, discarded Cline's `--json` tool invocations from the final displayed text, and rendered only a generic `Cline:` or `Direct Chat:` prefix without naming which LLM answered.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_backend.py`:
  - Added `classify_prompt_intent(prompt)`, `format_llm_response_caption(...)`, `extract_cline_tool_action(ev)`, and `format_cline_action_response(...)`.
  - Updated `build_cline_compact_system_prompt(..., mode=...)` with Plan/Act `Actions Planned:` / `Actions Taken:` directives.
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Updated `_send_chat()`, `_send_direct_chat()`, and `_poll_queue()` so non-actionable prompts return the direct LLM response under `Response from LLM <slot> — <Server> [<Model>]:`, and actionable tasks run via Cline capturing tool events and rendering `Actions Taken:` / `Actions Planned:` under `Cline (<Mode> Mode) — LLM <slot> — <Server> [<Model>]:`.
- `C:\Development\IDE_Tools\bin\hub_testing.py`:
  - Backfilled and implemented two core ISO/IEC/IEEE 29119-5 SQLite test cases (`TC-INT-003` -> `REQ-007`, `TC-INT-004` -> `REQ-008`) covering both scenarios with strictly non-destructive commands (`pwd`, `ls`, `Trigger login prompt`).
- `C:\Development\IDE_Tools\bin\regression_cases.json` & `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Added 5 `prompt_intent` golden regression cases (21 total in `TEST-17`).
  - Enhanced `TEST-28` to verify live non-actionable `"Hi"` source-LLM caption AND live non-destructive Cline `pwd`/`ls` on Slot 1 with directory snapshot check.
  - Added `TEST-31` verifying both scenarios end-to-end in the live Hub Console GUI (`_send_chat()` -> `chat_out`) + embedded ISO 29119 SQLite pack (`TC-INT-003` & `TC-INT-004`).
- Embedded into `Specifications.md` (`SPEC-29`), `Testing.md` (`TEST-31` + Section 3.1 Scenario Test Pack Matrix), `Projects\AI DevOps Agent\Project.md` (`REQ-005`–`REQ-008`, `ADR-004`), mirrored project docs, and synced live SQLite DB.

## 4. Verification Results
- `bin\test_dev_hub.py --tier all --offline-only`: **31/31 PASS (0 failed, exit 0)**.
- `bin\test_dev_hub.py --tier all`: **31/31 PASS (0 failed, exit 0)**.
