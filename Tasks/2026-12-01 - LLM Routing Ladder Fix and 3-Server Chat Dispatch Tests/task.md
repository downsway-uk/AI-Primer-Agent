# Task: LLM 1 -> LLM 2 -> LLM 3 Routing Ladder Fix & 3-Server Chat Tests (SPEC-28)

- **Date:** 2026-12-01
- **Project:** AI DevOps Agent
- **Status:** Completed
- **BRAG:** Green

## 1. Goal / Symptom
Typing `"Hi"` on the Console tab while `LLM 1 (Local Workstation)` was active immediately switched to `LLM 2` on Send. Fix the routing logic so `LLM 1` handles any request it is capable of handling, escalating `LLM 1 -> LLM 2 -> LLM 3` only when the lower slot cannot handle the request, and explicitly test routing + chat dispatch across all 3 LLM servers in unit, integration, regression, and system tiers.

## 2. Findings / Root Cause
1. `dev_hub.py` (`_send_chat()`) passed the old static `CLINE_MIN_CONTEXT_TOKENS = 24576` floor into `select_auto_llm()`, which filtered out 8,192-context Local `LLM 1` even for `"Hi"`—despite compact `-s` Cline mode using only ~3,331 tokens and fitting comfortably inside `8,192`.
2. `select_auto_llm()` escalated prompts `>= 1,400` characters straight to Cloud (`LLM 3`), skipping `LLM 2` (32k LAN) for medium-long prompts that `LLM 2` handles cleanly.
3. Single-slot manual selection in `_send_chat()` updated the UI badge without explicitly calling `activate_llm_slot()`.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_backend.py`:
  - Added `estimate_request_context_tokens(prompt, is_cline=..., history_chars=...)` (~5,000 tokens for `"Hi"` in compact Cline mode -> fits 8,192-token LLM 1!).
  - Adjusted `select_auto_llm()` length threshold for Cloud escalation (`n >= 24000` or `_COMPLEX_PROMPT_RE`) so medium/8k-overflow prompts escalate `LLM 1 -> LLM 2` before `LLM 3`.
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Updated `_send_chat()` to pass `estimate_request_context_tokens(prompt, is_cline=(cli_agent == "Cline"))` to `select_auto_llm()`, and explicitly call `activate_llm_slot()` when a single slot is manually chosen.
- `C:\Development\IDE_Tools\bin\regression_cases.json` & `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Added 5 routing regression cases (16 golden cases total in `TEST-17`).
  - Added live Auto Select `"Hi" -> Slot 1` assertion inside `TEST-28`.
  - Added **`TEST-30`** spinning up 3 independent mock LLM HTTP servers (8k / 32k / 1M) and proving real HTTP chat dispatch across the full `LLM 1 -> LLM 2 -> LLM 3` routing ladder, offline fallback, privacy guard, and single-slot selection.

## 4. Verification Results
- `bin\test_dev_hub.py --tier all --offline-only`: **30/30 PASS (0 failed, exit 0)**.
- `bin\test_dev_hub.py --tier all`: **30/30 PASS (0 failed, exit 0)** (`TEST-17` 16 golden regression cases, `TEST-28` live 3-server chat + live Auto Select `"Hi" -> Slot 1`, `TEST-30` 3-server routing ladder `hits: L1=3, L2=5, L3=4`).
