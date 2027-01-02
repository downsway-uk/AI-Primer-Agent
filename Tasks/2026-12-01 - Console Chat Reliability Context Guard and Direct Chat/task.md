# Task: Console Chat Reliability, Context Guard & Direct Chat Mode (SPEC-26)

- **Date:** 2026-12-01
- **Project:** AI DevOps Agent
- **Status:** Completed
- **BRAG:** Green

## 1. Goal / Symptom
Resolve Console tab LLM communication failures:
1. `"JSON output mode requires a prompt argument or piped stdin (interactive mode is unsupported)"` returned by `cline` CLI on Console send, and Turn 1 prompt truncation where Cline only received line 1 (`Active Project: AI DevOps Agent`).
2. Context-window overflow failures: `request (14979 tokens) exceeds the available context size (8192 tokens)` and `request (1897064 tokens) exceeds the available context size (8192 tokens)`.

## 2. Findings / Root Cause
1. **`cline CLI v3.0.76` rejects `--id <session-id>` combined with `--json`:** Passing `--id` alongside `--json` ALWAYS fails in Cline CLI v3.0.76 with `"JSON output mode requires a prompt argument or piped stdin (interactive mode is unsupported)"`, regardless of argument order or piped stdin.
2. **`cline CLI v3.0.76` rejects bare single-word prompts (no whitespace):** Sending `"Hi"` or `"Continue"` as a positional argument fails with `"Unknown command or unquoted prompt: Hi"`.
3. **`cline.cmd` Windows batch truncation & pipe corruption:** Passing multiline prompts containing `\n` and `|` through `npm\cline.cmd` (`%*`) truncated arguments at the first newline.
4. **Inherited `--cline-hub-daemon` pipe handles hanging stdout/stderr:** After `cline.exe` emitted `{"type": "run_result"}`, a spawned background `--cline-hub-daemon` held inherited stdout/stderr pipe handles open, causing `for raw in proc.stdout:` / `proc.stderr.read()` / `subprocess.run()` to hang until timeout.
5. **8,192-token local/LAN server limit vs Cline CLI's ~15k agent harness (and 1.9M-token stale Cloud sessions):** Local Jan (`:1337`) had `ctx_len = 8192` while Cline's default prompt was ~14,979 tokens; overriding with `-s` (`build_cline_compact_system_prompt()`) reduced Cline's Turn 1 prompt to ~3,331 tokens (fitting cleanly inside 8,192).

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_backend.py`:
  - Added `resolve_cline_invocation()` (`[node.exe, .../node_modules/cline/bin/cline]`), `detect_server_context_window()` + `_jan_local_context_window()`, `estimate_session_tokens()`, `should_reset_oversized_session()`, `parse_context_overflow_error()`, `build_cline_compact_system_prompt()`, and enhanced `format_cli_error()` + context-aware `select_auto_llm()`.
  - Added `"Direct Chat"` to `get_installed_agents()` plus `build_direct_chat_system_prompt()`, `_trim_direct_chat_messages()`, `_direct_chat_gemini()`, and `send_direct_chat_message()`.
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Updated `_build_cline_cmd()` to bypass `cline.cmd`, **never pass `--id` with `--json`**, wrap bare single-word prompts (`User request: <word>`), and pass `-s <compact_system>` for `<24,576`-token servers.
  - Updated `_send_chat()` (`run_once()`) to break immediately upon `run_result` (preventing inherited daemon pipe hangs), prefer clean `content_end` assistant text over generic `Submission recorded` summaries, retry once with `-s` on unexpected overflow, failover in Auto mode, and kill the Windows process tree (`taskkill /F /T`) in `_stop_chat()`.
  - Added `_send_direct_chat()` for compact 8k-friendly HTTP JSON chat.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` & `C:\Development\IDE_Tools\bin\regression_cases.json`:
  - Added 3 new golden regression cases (11 total in `TEST-17`), updated `TEST-06` / `TEST-12`, added `TEST-27` (unit/integration chat & context guard), and added **`TEST-28`** (`system` tier live end-to-end chat against **all 3 configured LLM servers** — Local Jan, LAN Dell-XEON Ollama, and Cloud Gemini).

## 4. Verification Results
- `bin\test_dev_hub.py --tier all`: **28/28 PASS (0 failed, exit 0)** — `TEST-28` verified real live chat on all 3 servers:
  - Slot 1 (`Qwen3_8-27B-UD-Q4_K_M`, Local Jan 8k): `DirectChat + Cline (2-turn) = OK`
  - Slot 2 (`qwen3.8-flash-next:ud-q4_k_xl`, LAN Dell-XEON Ollama): `DirectChat = OK`
  - Slot 3 (`gemini-4-neon`, Cloud Google Gemini): `DirectChat + Cline (2-turn) = OK`
- `bin\test_dev_hub.py --tier all --offline-only`: **28/28 PASS (0 failed, exit 0)** (`TEST-28` verified live chat on Slot 1 & Slot 2).
