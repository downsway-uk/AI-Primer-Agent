# Task: Fix LocalLLM Exit Shutdown Prompt Regression

## 1. Goal / Symptom
After the latest changes (`278638e`), closing **AI Primer Agent** no longer prompted the user whether to shut down the running **LocalLLM** (`llama-server.exe`) server before exiting.

## 2. Findings / Root Cause
Inspecting `Logs\hub_events.jsonl`, the live `llama-server.exe` process, `LocalLLM\manifest.json`, `bin\dev_hub.py`, and `bin\hub_portable_llm.py` revealed three linked causes:
1. **Prompt gated strictly on in-memory `_started_portable_llm` (`bin\dev_hub.py:546,628`):** `_prompt_local_llm_shutdown_on_close()` returned `"not_started_by_app"` whenever `self._started_portable_llm` was `False`. Whenever managed `LocalLLM\llama\llama-server.exe` was already running at startup (`code == "already_running"` — e.g., left running from a prior "No" answer, restarted app, First-Run Setup handoff, or an unkilled server), `_started_portable_llm` stayed `False` and every subsequent exit skipped the prompt.
2. **Unreliable `stop_portable_llm()` + premature `server.pid` deletion (`bin\hub_portable_llm.py:1706-1773`):** `stop_portable_llm()` ran `taskkill` / `powershell.exe` without `clean_subprocess_env()` or `isolated_child_dll_dir()`, had no direct Win32 `TerminateProcess` fallback, and deleted `LocalLLM\server.pid` even when `llama-server.exe` remained running. Once `llama-server.exe` survived a "Yes" shutdown without `server.pid`, every subsequent launch hit `already_running` and never prompted again.
3. **Early-close race & frozen `--help` flag probe (`bin\hub_portable_llm.py:1256-1275,1687-1703`):** `on_spawned` only fired after `start_portable_llm()`'s 4-second TCP wait loop, and `_detect_llama_server_flags()` ran `llama-server --help` without `isolated_child_dll_dir()` / `clean_subprocess_env()` and cached empty results on failure.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_portable_llm.py`
  - Added pure-Win32 `ctypes` helpers `_win32_find_pids_by_exe()`, `_win32_terminate_pid()`, `find_managed_llama_pids()`, and `is_managed_portable_llm_running()` (scoped to this workspace's `LocalLLM\llama\llama-server.exe` and port).
  - Upgraded `is_portable_llm_process_alive()` to use fast `_hp._is_pid_alive()`.
  - Hardened `stop_portable_llm()` with `isolated_child_dll_dir()`, `clean_subprocess_env()`, direct Win32 `TerminateProcess` fallback, and verified post-stop `server.pid` removal (only unlinking `server.pid` once the process is confirmed dead).
  - Added `on_spawned` callback to `start_portable_llm()` immediately after writing `server.pid` and wired it through `ensure_portable_llm_running_on_startup()`.
  - Wrapped `_detect_llama_server_flags()` in `isolated_child_dll_dir()` + `clean_subprocess_env()` (timeout 10s) and prevented caching empty sets on probe failure.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`
  - Updated `_prompt_local_llm_shutdown_on_close()` to prompt whenever either `self._started_portable_llm` is `True` OR `pllm.is_managed_portable_llm_running(root, port=port)` is `True` (still skipping when no managed LocalLLM is running), tailoring the message and auditing verified `"stopped"` state.
  - Updated `_ensure_portable_llm_on_startup()` to mark `_started_portable_llm = True` when `code == "already_running"` and our managed `LocalLLM` is running.
  - Passed `on_spawned` into `pllm.start_portable_llm()` in `_toggle_console_local_llm_server()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`
  - Expanded `TEST-11` with Case C covering already-running managed `LocalLLM` (`_started_portable_llm = False` + `is_managed_portable_llm_running = True`) for both **No** (`kept_running`) and **Yes** (`stopped`) close decisions.

## 4. Verification Results
- Live probe verified `find_managed_llama_pids()` detected the running managed `llama-server.exe` on `:11438` in `19.8 ms` (even with `server.pid` absent), returned `[]` for unrelated `:8080`, and `_detect_llama_server_flags()` detected all 6 flags (`--models-preset`, `--flash-attn`, etc.).
- Full automated pre-release gate (`Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`): **15/15 PASSED (0 failed)**, including **66-test silent Regression Pack (`56P/10NS/0NA/0F`)**.
- Rebuilt `Releases\AI_Primer_Agent.exe` (and synced root `AI_Primer_Agent.exe`) via `build_exe.ps1` with smoke tests passing.
