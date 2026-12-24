# Fast LocalLLM Turn-1 Context, Frozen Flag Fix & Cline UI De-Bloat

## 1. Goal / Symptom
- User reported a regression where **"Reading Context"** was still far too slow and appeared stuck on the first user input sent to LocalLLM (observed `231.08s` for `"hi"` in `Logs\cline_20261223_220620.log`).
- User disliked the added composer input box (`ClineComposerBar`) underneath the Embedded Cline UI window and requested a thorough code review to remove bloat, improve efficiency, and verify smooth user-input response times via automated tests.

## 2. Findings / Root Cause
1. **Frozen `--noconsole` `WinError 6` dropped ALL `llama-server` optimization flags:** In `bin\hub_portable_llm.py`, `_detect_llama_server_flags()` called `subprocess.run([exe, "--help"], capture_output=True)` without `stdin=subprocess.DEVNULL`. Inside the frozen PyInstaller `--noconsole` executable (`AI_Primer_Agent.exe`), inheriting an invalid `stdin` handle threw `WinError 6`, silently swallowed by `except Exception: pass`. As verified on live `llama-server.exe` (PID 20672), it launched without `--flash-attn on`, `-ctk q8_0 -ctv q8_0`, `--fit on`, `--load-mode none`, `--no-reasoning-preserve`, or `--models-preset`, causing `mmap` thrashing and `31.3 tok/s` prompt evaluation.
2. **Oversized Turn-1 payloads & missing `cache_prompt`:** Cline sent `6,988` tokens (`16.6 KB` system + `7` verbose tool schemas + history) even for a 2-character `"hi"` greeting, and real LocalLLM requests never passed `"cache_prompt": True` for Slot-0 KV prefix reuse.
3. **Hybrid GPU model auto-selection:** `pick_best_local_model()` selected the largest RAM-fitting model (`33.75 GB` MoE spilling 18+ GB onto CPU RAM) over a smaller hybrid spillover (`15.66 GB` on 16 GB VRAM).
4. **UI & code bloat:** `ClineComposerBar` (~190 lines in `hub_chat_ui.py`), its `dev_hub.py` plumbing (~90 lines), and `block_enter_submit` hook code (~30 lines in `hub_embedded_cline.py`) cluttered the Cline UI.

## 3. Changes Made
- `bin\hub_portable_llm.py`: Added `stdin=subprocess.DEVNULL` to `_detect_llama_server_flags()` and 7 other `subprocess.run()` calls; refined `pick_best_local_model()` to prefer minimal hybrid GPU spillover on `>= 6 GB` GPUs.
- `bin\hub_installer.py`: Updated `set_autostart()` to include `--models-preset` / GPU optimization flags.
- `bin\hub_open_interpreter.py`, `bin\hub_remote_ops.py`, `bin\hub_vault.py`, `bin\hub_github.py`, `bin\hub_template_engine.py`: Added `stdin=subprocess.DEVNULL` on captured subprocess calls for frozen `--noconsole` safety.
- `bin\hub_router_guards.py`: Added `compact_local_conversational_payload()` (fast-paths greetings/check-ins on bloated Local payloads to ~180 tokens + `enable_thinking: False`) and `compact_local_tool_schemas()` (trims verbose multi-paragraph tool descriptions while keeping 100% of names/params/enums/required intact).
- `bin\hub_auto_router.py`: Wired local conversational fast-path, local tool-schema compaction, `"cache_prompt": True` on localhost OpenAI requests, and live `prefill` progress updates during `_open_upstream_with_keepalive()`.
- `bin\hub_chat_ui.py`, `bin\dev_hub.py`, `bin\hub_embedded_cline.py`: Completely removed `ClineComposerBar`, its focus/submit plumbing, and `block_enter_submit` (~310 lines deleted), restoring the clean full-height Embedded Cline UI while keeping `NativeChatUIFrame` (Chat UI) `Enter = new line` + `Send ➤` intact. Added `llama_flags=<N>` reporting to `--smoke-test`.
- `bin\test_dev_hub.py`: Updated `TEST-11` to verify clean Cline UI (no `cline_composer`), end-to-end Turn-1 greeting & Turn-2 coding simulation through `AutoRouterServer`, and `stdin=subprocess.DEVNULL` in `_detect_llama_server_flags`.

## 4. Verification Results
- **Pre-release automated test suite (`bin\test_dev_hub.py --offline-only` via `Scripts\build_exe.ps1`):** **15/15 PASS (0 failed)** including the 66-test silent Regression Pack (`58P/8NS/0NA/0F`) and the new `TEST-11` end-to-end Turn-1 greeting + Turn-2 actionable coding simulation through `AutoRouterServer`.
- **Live LocalLLM `:11438` benchmark (full 7,000-token Cline payload + `"hi"`):** Dropped from **231.08s** (`3m 51s`) down to **5.57s** total (`~1.2s` to first token, `reasoning=0 chars`) even before restarting `llama-server` with the restored GPU/memory flags.
- **Frozen `--noconsole` `AI_Primer_Agent.exe` (`16.77 MB`) verification:**
  - Clean-folder smoke tests: `SMOKE_OK frozen=True` and `SETUP_SMOKE_OK frozen=True` both **PASS**.
  - Workspace-root frozen smoke test: `EXIT=0 | SMOKE_OK frozen=True ... gpus=2 primary_gpu=AMD Radeon RX 9060 XT(15.9GB) llama_flags=7` — confirms all 7 `llama-server` optimization flags are detected inside the frozen executable.
- **GitHub Sync (`Scripts\sync_to_github.ps1`):** Synced 16 files to `C:\Development\GitHub\AI-Primer-Agent`; pre-push audit **PASS** (`498 files scanned, 0 secrets, 0 files >50 MB`).

## 5. Follow-Up Regression Fixes
1. **False startup "Model Could Not Load / Too Big" dialog (`bin\hub_backend.py`, `bin\hub_portable_llm.py`, `bin\dev_hub.py`):**
   - Root cause verified in `LocalLLM\llama-server.log`: `Qwen4-35B-A3B-UD-Q4_K_XL` loaded cleanly in **58.4s**, while `probe_llm_slot()` timed out at **35s**, wrapped the timeout in `"Model failed to load: timed out"`, and matched `_MODEL_LOAD_MEM_RE`.
   - Fixed `is_model_load_memory_error()` to exclude timeouts/still-loading messages, added `get_model_load_state()` `"loading"` detection (returning Amber `"Loading model..."`), raised local inference probe timeout (`35s -> 180s`) and startup/model-load waits (`90s/120s -> 240s`), guarded `_maybe_offer_compatible_local_model()` against firing during loading/verifying, and throttled re-probes to 2s intervals while verifying.
2. **Restored `Send ➤` button in Embedded Cline UI (`bin\dev_hub.py`):**
   - Added a prominent LLM-readiness-gated `Send ➤` button (`self.cline_send_btn`) directly on the Embedded Cline control bar (`split_ctrl_bar`, next to `Clear Cline` — zero extra input box) that calls `self.cline_embed.submit_current_input()`.
3. **True `Enter = new line` inside Embedded Cline (`bin\hub_embedded_cline.py`):**
   - Verified directly against the installed `cline.exe` OpenTUI bundle and live Windows `conhost.exe` (`ENABLE_VIRTUAL_TERMINAL_INPUT`) that `WM_CHAR 0x0A` (`linefeed`) inserts a newline in Cline's prompt textarea (`minHeight: 1, maxHeight: 5`) and selects in menus, while `WM_KEYDOWN VK_RETURN` (`\r`) submits.
   - Added `enter_inserts_newline=True` on `cline_embed` (kept `False` on `workspace_embed` so PowerShell/Bash still run commands on `Enter`): plain `Enter` posts `WM_CHAR 0x0A` (newline), while clicking `Send ➤` or pressing `Ctrl+Enter` sends real `VK_RETURN` (`\r`) to submit.
- **Re-verified:** `Scripts\build_exe.ps1` **15/15 PASS (0 failed)**, rebuilt `AI_Primer_Agent.exe` (`16.77 MB`), clean-folder + workspace-root frozen smoke tests **PASS**, and `Scripts\sync_to_github.ps1` audit **PASS**.

## 6. Dedicated Hook Thread, Bottom `Send ➤` Footer Bar & Dev-Only Execution Profiler
1. **Dedicated Win32 Keyboard-Hook Thread & Clean Process-Tree Teardown (`bin\hub_embedded_cline.py`):**
   - Moved `WH_KEYBOARD_LL` onto its own dedicated `GetMessageW` daemon thread (`cline-kbd-hook`, proper `GetModuleHandleW(None)`, zero Tcl/Tk calls inside `_proc`) so Windows `LowLevelHooksTimeout` can never evict the `Enter = New line` hook during UI work.
   - Extracted pure testable `decide_embedded_key_action()` (`Enter` → `"newline"` via `WM_CHAR 0x0A`, `Ctrl+Enter` → `"submit"` via `VK_RETURN`, `Ctrl+C/V` → copy/paste).
   - Fixed `stop()` (`stdin=subprocess.DEVNULL` on `taskkill /F /T /PID` + descendant PID enumeration) so frozen `--noconsole` mode leaves zero orphaned `cline.exe` processes on exit.
2. **Prominent Bottom `Send ➤` Action Bar (`bin\dev_hub.py`):**
   - Removed the top-left `Send ➤` button from `split_ctrl_bar` and mounted a slim bottom action bar (`self.cline_footer_bar`, zero extra text box) directly underneath Embedded Cline with inline hint (`Enter = New line  •  Ctrl+Enter or Send = Submit`) and prominent right-aligned `Send ➤` button (`Send (Loading...)` while loading so `"Send"` never disappears).
3. **Zero-Bloat Dev/Test-Only Profiler (`bin\hub_test_profiler.py`, `bin\test_dev_hub.py`, `Scripts\build_exe.ps1`):**
   - Installed `pyinstrument 5.1.4` into dev Python (`Software\Thonny\python.exe`), added re-entrant `ProfileSession` (auto-fallback to stdlib `cProfile`), `--profile` CLI flag (`Logs\test_profile.html`), and `Project Explorer` `<2.5s` profiled budget guard.
   - Excluded `pyinstrument` and `hub_test_profiler` in `Scripts\build_exe.ps1` (verified `0` bytes in `AI_Primer_Agent.exe` and `0` runtime imports).
   - Added real live `conhost.exe` + `cline.exe` automated test in `TEST-11` verifying `ALPHA1` + `WM_CHAR 0x0A` + `BETA2` renders on separate lines and `stop()` leaves `0` orphaned `cline.exe` child processes.
- **Final Verification:** `Scripts\build_exe.ps1` **15/15 PASS**, `AI_Primer_Agent.exe` (`16.78 MB`) clean-folder + workspace-root (`llama_flags=7`) frozen smoke tests **PASS**, `0` `pyinstrument`/`hub_test_profiler` hits in `.exe`, `0` orphaned `cline.exe` processes, and `Scripts\sync_to_github.ps1` audit **PASS**.
