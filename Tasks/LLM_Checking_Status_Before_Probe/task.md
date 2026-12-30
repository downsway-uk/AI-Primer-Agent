# Task: Show `Checking, please wait...` for Unchecked LLMs on Startup

## 1. Goal / Symptom
`LLM *` statuses were showing as `Offline` (red) on startup before their first health check had completed.

## 2. Root Cause
`_llm_slot_health_mode()` in `bin\dev_hub.py` returned `"server_offline"` whenever `slot_num not in self._llm_slot_states` (or when state was `("gray", "Checking...")`) in non-hidden mode, causing `_compute_llm_slot_display()`, `_sync_llm_in_use_badges()`, and `_style_llm_toggle_widget()` to render red `Offline` before the first probe returned.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added dedicated `"checking"` health mode in `_llm_slot_health_mode()` for enabled slots not yet probed or in `("gray", "Checking...")` state.
  - Updated `_compute_llm_slot_display()`, `_sync_llm_in_use_badges()`, `_style_llm_toggle_widget()`, `_evaluate_llm_readiness()`, `_format_active_llm_summary()`, `_format_llm_statuses_summary()`, `_log_llm_statuses()`, `_persist_llm_slot_enabled()`, `_apply_console_llm_change()`, `_refresh_context_strip()`, and the probe handler to show `Checking, please wait...` (neutral gray dot, `Checking...` toggle/composer badge — never `Offline`).
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added regression assertions in `TEST-11` verifying startup empty `_llm_slot_states` renders `"checking"` / `"Checking, please wait..."` (never `"Offline"`).

## 4. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen smoke tests) and `Scripts\sync_to_github.ps1`.
