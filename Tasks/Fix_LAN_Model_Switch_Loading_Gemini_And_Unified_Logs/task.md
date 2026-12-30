# Task: Fix LAN Model Lock/Switch Prompt, Loading-Model Status, Gemini WinError 6 & Unified `Logs\cline_*.log`

## 1. Goal / Symptom
1. LAN LLM servers must never have their running model changed by the app; instead ask the user if they want to switch to the currently running model (or choose among multiple running models).
2. Regression: LLM statuses were falsely reported as `Offline` / `unreachable` while the server was online and loading the model.
3. Regression: When LLM 1 (local LM Studio) was offline, LLM 3 (Google Gemini) failed with `Gemini Check Failed: [WinError 6] The handle is invalid`.
4. Enhancement: Consolidate all `Logs\` output into the active `cline_*.log` file (no separate `hub_events.jsonl`, `errors.jsonl`, `remote_actions.jsonl`, or `oi_actions.jsonl` files).

## 2. Root Causes
1. `probe_llm_slot()` and `hub_auto_router` sent `/chat/completions` probes for unloaded models to LAN servers (causing Ollama/LM Studio/llama-server to swap models), and `Setup` disabled LAN model selection instead of offering currently running models.
2. `probe_llm_slot()` called `fetch_openai_models()` before `get_model_load_state()`, `_llm_slot_health_mode()` / `_style_llm_toggle_widget()` / `_compute_llm_slot_display()` mapped Amber loading/starting states to `"model_unavailable"` / `"Offline"`, AND `_ensure_portable_llm_on_startup()` / `portable_llm_startup` / `_toggle_console_local_llm_server()` / `local_llm_toggle_done` did not increment `self._llm_probe_gen` — allowing the stale `t=0` pre-launch probe (`Offline: ... unreachable`) to match `probe_gen`, clear `_local_llm_toggle_busy = "verifying"`, and overwrite `"Starting LocalLLM..."` with `"Offline... unreachable"` while `llama-server.exe` was actively loading the model.
3. `_probe_gemini_live()` (and several other `subprocess.run`/`Popen` calls in `hub_backend.py` and `gemini_relay.py`) omitted `stdin=subprocess.DEVNULL`; inside `--windowed` `AI_Primer_Agent.exe`, inheriting an invalid `STD_INPUT_HANDLE` (especially during `AttachConsole`/`FreeConsole`) threw `[WinError 6]`.
4. `hub_logger.py`, `hub_remote_ops.py`, and `hub_open_interpreter.py` wrote separate `.jsonl` files under `Logs\` instead of appending to the active `cline_*.log`.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py` & `bin\gemini_relay.py`: Added `stdin=subprocess.DEVNULL` to all non-piped subprocess calls, hardened `_probe_gemini_live()` with bundled Node + `curl.exe` fallback, added read-only `get_running_models_on_server()`, protected LAN slots from forced model swaps, and checked loading state before model list checks.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py`: Blocked dispatching unloaded models to LAN slots and updated log reference to `Logs\cline_*.log`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Added first-class `"loading"` health mode (Amber `Loading...` + auto re-probe), LAN running-model selection in `Setup`, and interactive user switch prompt (`_maybe_offer_lan_running_model_switch` / `_choose_lan_running_model_dialog`).
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_logger.py`, `bin\hub_remote_ops.py`, `bin\hub_open_interpreter.py`, `bin\hub_embedded_cline.py`: Consolidated all `Logs\` writes into `Logs\cline_*.log` with `[EVENT]` preservation across screen-capture refreshes.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`: Added automated regression coverage for all 4 items.

## 4. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
