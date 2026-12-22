# Task: Automatic Context Archiving and Pruning

- **Date:** 2026-12-21
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
Prevent Local/LAN LLM context windows from ballooning to 80k–120k tokens (causing 8–10 minute cold prefill stalls on reopened sessions and `Plan -> Act` transitions) by automatically archiving and stripping older irrelevant context while preserving KV-cache warmth, active mode, edited files, prior plans, and lossless on-demand lookup.

## 2. Findings / Root Cause
- Previously, `AutoRouterServer` only ran `compact_payload_for_context()` on emergency overflow (`if not ladder and "exceeds" in reason`), never proactively on cold resume, `Plan <-> Act` mode flips, or mid-session watermarks.
- Stripped turns were discarded in memory rather than archived on disk, and older duplicate `read_files` tool outputs were not deduplicated.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_router_guards.py`:
  - Added `deduplicate_superseded_tool_reads()` to stub older duplicate file-read tool results while keeping `assistant(tool_calls)` / `tool(tool_call_id)` pairing intact.
  - Added `archive_compacted_messages()` writing secret-redacted Markdown archives to `<Active Task or Project>\History\context_archive_YYYYMMDD_HHMMSS_<id>.md`.
  - Updated `extract_folded_digest()` to preserve prior Plan summaries and include the exact on-disk archive path for lossless on-demand retrieval.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py`:
  - Updated `_fold_middle_messages()` and `compact_payload_for_context()` to deduplicate reads, archive original untrimmed folded slices before locking KV-cache anchors, and report the archive filename in Activity status.
  - Added `archive_dir_provider` and `_maybe_proactive_compact_for_slot()` triggering cleanly at three KV-cache-friendly boundaries on Local/LAN slots: (1) cold session resume (`> max(18k, 45% ctx)`), (2) `Plan <-> Act` mode switch (`> 20k`), and (3) sticky 72% chunk watermark (locking the folded prefix for warm follow-up turns).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added `_active_context_archive_dir()` and wired `archive_dir_provider` into `start_auto_router()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_llm_transport.py`:
  - Added `TRANSPORT-06` (`test_proactive_context_archiving_and_pruning`) verifying read deduplication, secret-redacted disk archiving, digest archive pointer, warm KV-cache anchor reuse, and `Plan -> Act` archiving.
- `C:\Development\AI\AI Agents\AI Primer Agent\AI_Primer_Agent.exe`:
  - Rebuilt via `Scripts\build_exe.ps1` with full enforced pre-release gate and frozen smoke tests.

## 4. Verification Results
- `bin\test_llm_transport.py`: **7/7 passed** (`TRANSPORT-01`..`TRANSPORT-07`, including zero switch popups on >40k history with 32k Local + 1M Cloud online, and guaranteed `ok=False` failure emission).
- `Scripts\build_exe.ps1` (enforced full gate): `bin\test_dev_hub.py --offline-only` **15/15 passed (0 failed)**, **0** unhandled Tkinter callback errors, compiled `AI_Primer_Agent.exe` (16.56 MB), and passed both frozen smoke tests (`SMOKE_OK frozen=True`, `SETUP_SMOKE_OK frozen=True`).

## 5. Follow-Up Fix (Pre-Routing Archiving & Failure Logging)
- **Root Cause:** `build_failover_ladder()` previously ran on the raw uncompacted 123k–136k-token payload *before* proactive archiving, excluding `LLM 1` (32k) and popping up the switch dialog every single turn; additionally, no-ladder (`503`), declined switch (`409`), failover-exhausted (`502`), and failed `auto_route_exchange` events were not written to `Logs\hub_events.jsonl` / `Logs\errors.jsonl`.
- **Fix:** Moved proactive Local archiving/compaction **before** `build_failover_ladder()` in `bin\hub_auto_router.py`, emitted `on_exchange(..., ok=False)` on all routing/switch/failover failures, mirrored failed `auto_route_exchange` events to `Logs\hub_events.jsonl` + `Logs\errors.jsonl` and audited every `llm_switch_prompt` decision (with unredacted integer `ctx_len`) in `bin\dev_hub.py`, added `TRANSPORT-07` in `bin\test_llm_transport.py`, and rebuilt `AI_Primer_Agent.exe`.

## 6. No-Repeat Pop-Ups & Actionable Options
- Added per-session `_declined_switches` memory in `bin\hub_auto_router.py` so declining a switch once is remembered for the conversation (never nagging again), and returned a clean HTTP 200 SSE guidance reply on declined streaming Cline turns so Cline's 4xx auto-retry loop cannot re-trigger the popup.
- Upgraded `bin\dev_hub.py::_confirm_auto_router_switch()` to offer genuine working alternatives when staying on the current LLM will not work (`Switch to <Backup>`, `Archive & Compact` when applicable, `New Cline Session`, `Cancel Request`), and updated `StreamLoopGuard.snooze()` in `bin\hub_router_guards.py` to suppress repeat thinking-loop popups for the rest of the turn.
- Verified with `TRANSPORT-08` (8/8 PASS), full `bin\test_dev_hub.py --offline-only` (15/15 PASS), and rebuilt `AI_Primer_Agent.exe` (16.57 MB, both frozen smoke tests PASS).

## 7. Pre-Launch `.messages.json` Context Archive & Trim
- Added `archive_and_trim_cline_session_file()` in `bin\hub_router_guards.py` (re-exported via `bin\hub_backend.py`) with `< 1 ms` size bailout, strict Anthropic `tool_use`/`tool_result` + alternating-role alignment, secret-redacted `History\session_archive_*.md` + `History\session_backup_*.json`, and atomic `.tmp -> replace` write.
- Added `_preflight_trim_cline_session()` in `bin\dev_hub.py` invoked right before `cline_embed.start(...)` on app startup, Project open, and Task switch, logging `prelaunch_session_archive` to `Logs\hub_events.jsonl`.
- Added `TRANSPORT-09` in `bin\test_llm_transport.py` (9/9 PASS), ran full `Scripts\build_exe.ps1` gate (15/15 PASS, 0 Tk callback errors, 66-test regression pack `57P/9NS/0NA/0F`), and rebuilt `AI_Primer_Agent.exe` (16.57 MB, both frozen smoke tests PASS).



