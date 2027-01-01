# Task: Local/LAN LLM Timeout, SSE Finish-Reason Bug & Strict Auto-Select-OFF Pinning

- **Date:** 2027-01-01
- **Project:** AI Primer Agent (`C:\Development\AI\AI Agents\AI Primer Agent`)
- **Status:** Completed

## 1. Goal / Symptom
- Locally hosted LLM sessions (especially LAN Ollama `qwen3.8-flash-next:q8_0` on Dell-XEON and LocalLLM) were timing out repeatedly at 300s (`WinError 10054` / `timed out`), spiraling into 4x 5-minute retry storms, wedging Ollama even for fresh 6.6k-token prompts, and ending with `Error: Response stream ended without a finish reason.` in Cline.
- Additionally, when **Auto Select** is disabled in the Cline UI, the application must never automatically switch or fall back to another LLM under any circumstance, and must instead provide an informative message so the user can make an informed decision.

## 2. Findings / Root Cause
1. **Corrupted SSE Stream on Timeout (`bin\llm.py`):** `_open_upstream_with_keepalive()` sent `HTTP 200 text/event-stream` + `: keepalive\n\n` after 2s and set a local `sse_headers_sent = True`. When the upstream timed out at 300s, `raise box["err"]` prevented returning `sse_headers_sent` to `_handle_chat()`, which fell through to `handler._send_json(502, ...)`—writing raw `HTTP/1.1 502` headers into an already-open HTTP 200 SSE body and closing the socket without `finish_reason` or `data: [DONE]`. Cline reported `Error: Response stream ended without a finish reason.` and auto-retried 4x (20 minutes), piling zombie prefill jobs onto Ollama.
2. **Ollama 262,144 Live Context Override (`bin\workspace.py`):** `probe_llm_slot()` cached Dell-XEON `/api/ps` `context_length = 262144` directly in `_LIVE_CTX_CACHE[2]`, overriding `hub.db` `context_window = 32768` and pushing the 72% proactive compaction watermark to ~188.7k tokens so 93k–155k token prompts never compacted.
3. **Oversized Single Tool Results & `len(msgs) <= 8` Compaction Blind Spot (`bin\llm.py`):** Models calling `read_files` without `end_line` injected 100k–356k characters (+65k–119k tokens) in a single tool result, and `_maybe_proactive_compact_for_slot()` skipped any session with `len(msgs) <= 8`.
4. **Silent Auto-Select Revert & Failover When Auto Select Is OFF (`bin\app.py`, `bin\llm.py`):** `get_selected_llm_slots()` fell back to `active_nums`, `selected_slots_provider` converted `[]` to `None`, `_refresh_llm_dropdown()` popped offline checked slots from `_llm_sel_vars`, `_update_llm_choice_caption()` silently flipped `_llm_auto_var` back to `True`, and `AutoRouterServer._handle_chat()` fell back to `or all_slots`.
5. **Dell-XEON Hardware Observation (Read-Only `/api/ps`):** `qwen3.8-flash-next:q8_0` (176.9B / 188.2 GB) had 25.9 GB in GPU VRAM and ~54.5 GB in CPU RAM with a 262k context length, limiting practical 5-minute prefill capacity to ~25k–35k tokens.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\workspace.py`: Clamped passive `probe_llm_slot()` `_LIVE_CTX_CACHE` updates to `min(live_ctx, cfg_ctx)` when `context_window > 0` (preserving downward clamping when a server exposes a smaller context).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\llm.py`:
  - Added `trim_oversized_local_tool_outputs()`, `_list_other_online_slots()`, `_format_manual_slot_unavailable_message()`, and `_format_manual_slot_failure_message()`.
  - Updated `_maybe_proactive_compact_for_slot()` to trim oversized `role == "tool"` messages and compact whenever `est_tok > watermark_thresh` (even when `len(msgs) <= 8`).
  - Added mutable `sse_sent_ref` propagation in `_open_upstream_with_keepalive()` and `_handle_chat()` so timeouts/disconnects after early keepalive headers always emit a valid SSE chunk with `"finish_reason": "stop"` + `data: [DONE]`.
  - Extended pre-ladder proactive compaction to `LAN` slots and enforced strict single-slot pinning with informative `[Auto Select is OFF]` messages (zero automatic switching or failover) whenever `Auto Select` is disabled.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`:
  - Preserved manually checked slots in `_llm_sel_vars`, `get_selected_llm_slots()`, `_refresh_llm_dropdown()`, and `_update_llm_choice_caption()` when a chosen LLM goes offline/loading/disabled (showing `[Offline]` / `[Loading]` / `[Disabled]` instead of snapping back to `Auto Select`).
  - Removed `or None` fallback in `selected_slots_provider` and gated `select_auto_llm` / `allow_auto_failover` strictly on `self._llm_auto_var.get()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_llm_transport.py`: Added `TRANSPORT-11` (SSE keepalive timeout + strict `Auto Select` OFF zero-switch verification) and `TRANSPORT-12` (Ollama 262k probe clamping + short-session oversized tool output trim).
- `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_dev_hub.py`: Added UI test assertion in `TEST-11` verifying manual slot pinning survives slot offline transitions without reverting to `Auto Select`.
- `C:\Development\AI\AI Agents\AI Primer Agent\Testing.md`: Recorded the 2027-01-01 verification run.
- **Follow-up Enhancement (Tolerant Auto-Issue Deduplication & Issue List Cleanup):**
  - `C:\Development\AI\AI Agents\AI Primer Agent\bin\workspace.py`: Added `IssueSignature`, `IssueMatchResult`, `extract_issue_signature()`, `compare_issue_signatures()`, `find_matching_open_issue()`, `_update_issue_recurrence_files()`, `_record_issue_recurrence()`, and `deduplicate_project_issues()`, and integrated persistent tolerant deduplication into `record_auto_issue()`.
  - `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`: Updated `_record_auto_issue_safe()` to use a 10s normalized-signature burst guard and distinguish new vs. recurring Issues in the activity status caption.
  - `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_issue_dedup.py` & `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_dev_hub.py`: Added 12 parametrized pytest cases + `TEST-11` integration assertions covering tolerant matching, anti-false-merge vetoes, reopen-after-fix lifecycle, and existing duplicate consolidation.
  - `C:\Development\AI\AI Agents\AI Primer Agent\Data\hub.db` & `Projects\AI Primer Agent\Tasks\`: Ran `deduplicate_project_issues()`, consolidating 24 open duplicate Issues into 3 canonical Issues (`#106` [17x], `#109` [3x], `#117` [4x]) with full `Recurrence History` and removing 21 duplicate issue folders.
- **Follow-up Enhancement (Zero-Restart Mid-Session LLM Switching & 1-Click Cloud Plan Verification):**
  - `C:\Development\AI\AI Agents\AI Primer Agent\bin\app.py`: Tracked `_cline_started_with_router` so switching LLMs in the Active Project dropdown hot-switches the loopback Auto-Router with zero Embedded Cline restart (and syncs `_conv_id` from `sessions.db` before any fallback restart). Added the Plan-mode **"Verify Plan (Cloud)"** toolbar button (`verify_plan_cloud_btn`), background verification worker (`_verify_plan_with_cloud`), and inline review card (`_show_cloud_plan_review_card`) with **Send Critique to Cline**, **Approve -> Switch to Act**, and **Close** actions.
  - `C:\Development\AI\AI Agents\AI Primer Agent\bin\llm.py`: Added `extract_latest_plan_outline()`, `build_cloud_plan_verification_prompt()`, and `verify_plan_with_cloud_slot()` (secret-redacted, strict-secret blocked, low-token Cloud verification without the 15k tool harness).
  - `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_llm_transport.py` & `C:\Development\AI\AI Agents\AI Primer Agent\tests\test_dev_hub.py`: Added `TRANSPORT-13` (live mid-session hot-switch + Cloud plan verification) and `TEST-11` UI assertions (zero-restart verification + Plan-mode button gating).

## 4. Verification Results
- `Software\Thonny\python.exe -m mypy bin/workspace.py bin/llm.py bin/app.py`: **0 issues**
- `Software\Thonny\python.exe -m pytest -q tests\test_storage.py tests\test_mcp.py`: **19/19 PASSED**
- `Software\Thonny\python.exe -u tests\test_llm_transport.py` (`PYTHONPATH=bin`): **12/12 PASSED** (`TRANSPORT-01`–`TRANSPORT-12`)
- `Software\Thonny\python.exe -u tests\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (including `TEST-14` 68-test Regression Pack `55P/10NS/3NA/0F`)
