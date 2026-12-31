# Task: Fix UI Freeze on LLM 2 Timeout Modal, Scaled LAN Prefill Budget & LocalLLM Thinking Cap

## 1. Goal / Symptom
When running `LLM 2: LAN Server (Dell-XEON)` (`qwen3.8-flash-next:q8_0`), Exchange #2 (`~10,878 tok`) timed out at `120,047ms`, after which `AI_Primer_Agent.exe` froze and had to be terminated via Windows Task Manager. Separately, `LLM 1` (`Qwen4-35B-A3B`) ran for a long time without completing its analysis.

## 2. Findings / Root Cause
1. **UI Freeze (`bin\dev_hub.py`):** On timeout at `17:34:53`, Auto-Router's background HTTP thread invoked `_confirm_auto_router_switch()` which called non-thread-safe `self.after(0, _ask)` and `self._audit_event()` (reading `self.topic_dir_var.get()` off the Tk thread), created a `Toplevel` with `grab_set()` + `wait_window()` without `lift()`/`-topmost` over embedded `conhost.exe`, and timed out at `17:36:53` (`120.0s` later) **without releasing `grab_set()` or destroying `dlg`** — leaving the main window permanently locked out of all input and `[X]` close.
2. **Premature `120s` Timeout (`bin\hub_auto_router.py`):** `_compute_slot_wait_budget()` hard-clamped loaded Local/LAN slots to `120.0s` whenever a backup LLM (`LLM 3: Gemini`) was online, aborting Dell-XEON Ollama mid-prefill on `~10.9k` tokens even though the server was confirmed online and loaded.
3. **Duplicate `HTTP 409` Auto-Issue (`bin\dev_hub.py`):** User-declined switches (`status == 409`) were also spawning a duplicate `auto_route_failure` Issue right after the upstream timeout Issue.
4. **Runaway Non-Repetitive Thinking (`bin\hub_router_guards.py`):** `StreamLoopGuard` defined `max_think_chars` but never enforced it in `feed()`, allowing models exploring long non-repetitive tangents to spin indefinitely without prompting the user.

## 3. Changes Made
- `bin\dev_hub.py`: Added `_open_threadsafe_modal_dialog()`, `_show_auto_router_switch_dialog()`, and `_show_thinking_loop_dialog()`; routed `_confirm_auto_router_switch()` and `_confirm_thinking_loop_stop()` (plus `audit_event` and `new_cline_session`) strictly through `self._q` onto the Tk main thread; eliminated nested `wait_window()` and cross-thread `self.after()`; added reliable lift + temporary `-topmost`, synchronized Tk-side auto-timeout dismissal + `grab_release()`, `_on_close()` active modal cleanup, and skipped duplicate `auto_route_failure` Issues for `HTTP 409`.
- `bin\hub_auto_router.py`: Scaled `_compute_slot_wait_budget()` for confirmed-online Local/LAN servers from `120s` (`<=4k` tok) up to `300s` (`>=8k` tok) based on `est_tokens=estimate_payload_tokens(fwd_body)`.
- `bin\hub_router_guards.py`: Set `max_think_chars` defaults (`64,000` Local/LAN, `28,000` Cloud) and enforced `max_think_chars` in `StreamLoopGuard.feed()` when no tool call or answer has been emitted yet.
- `bin\test_dev_hub.py` & `bin\regression_cases.json`: Added live background-thread modal timeout zero-grab/zero-freeze test, `HTTP 409` non-duplication check, LAN `300s` prefill scaling check, `StreamLoopGuard` `max_think_chars` check, and 2 permanent `regex_file_assert` regression cases (`reg_fix_modal_switch_dialog_no_freeze`, `reg_fix_lan_prefill_wait_budget_and_think_cap`).

## 4. Verification Results
- `Scripts\build_exe.ps1`: **15/15 Core Suite PASSED (0 failed)** (`TEST-02` **25/25** golden+learned regression cases PASS; `TEST-10` & `TEST-11` PASS; `TEST-14` **68-test silent Regression Pack `0F`**), rebuilt `AI_Primer_Agent.exe` (`17 MB`) + `AI_Primer_Agent.lnk`, both frozen smoke tests PASS.
- `Scripts\sync_to_github.ps1`: Synced cleanly to `C:\Development\GitHub\AI-Primer-Agent` with clean secret & size audit.
