# Task: System Admin Tab, Sanitized Logging & 3-Tier Automated Testing

## 1. Goal / Symptom
Add privacy-safe structured usage/error logging, a 3-tier automated test pyramid (`unit`, `integration`, `system`) with golden regression replay, and a dedicated 6th **`System Admin`** tab inside the Hub to administer system health, sanitized logs, and automated testing directly from the UI.

## 2. Findings / Root Cause
- Previously, `bin/test_dev_hub.py` ran all 16 checks sequentially as a single pass, and `TEST-06` omitted explicit `-P gemini -m <model>` flags when invoking isolated `cline --plan`, allowing a local `planModeApiProvider` in `globalState.json` to hijack the isolated Gemini relay test.
- Operational diagnostics and unhandled Tk/CLI errors had no rotating, secret-redacted local log or UI-accessible test/log console.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_logger.py` *(created)*: Rotating JSONL logger (`%LOCALAPPDATA%\DevHub\logs\hub_events.jsonl`, user-only ACL, 5 MB x 3 rotation) with strict pre-write redaction of usernames, home paths, passwords, API keys, Bearer tokens, and credential keys, plus `export_regression_cases()`.
- `C:\Development\IDE_Tools\bin\regression_cases.json` *(created)*: Seeded golden regression suite (8 cases covering `Auto Select` routing & privacy block, untruncated aliases, CLI error formatting, and log redaction).
- `C:\Development\IDE_Tools\bin\hub_backend.py`: Exported logger helpers (`log_event`, `log_error`, `read_recent_logs`, `clear_logs`, `export_regression_cases`, `register_sensitive_usernames`).
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Added equal-size 6th **`System Admin`** tab (`Test Tier` selector, `Offline Only` toggle, `Log Filter`, square `Run Tests` / `Export Regress.` / `Refresh Logs` / `Clear Logs` buttons, live background test runner output + System Health summary, and sanitized log viewer), Tk callback exception capture, UI stall heartbeat, and sanitized event hooks.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`: Added `--tier {unit,integration,system,all}`, `TEST-17` (sanitized logging + rotation + `regression_cases.json` replay), `TEST-18` (`System Admin` tab viewer/filter), 6-tab geometry checks in `TEST-11`, and explicit `-P gemini -m <model>` in isolated `TEST-06`.
- `C:\Development\IDE_Tools\Specifications.md`, `C:\Development\IDE_Tools\Testing.md`, `C:\Development\IDE_Tools\Project.md`: Documented `SPEC-17`, `TEST-17`, `TEST-18`, and the 3-tier test pyramid.

## 4. Verification Results
- `--tier unit`: **4/4 PASS** (0 failed, < 1s).
- `--tier integration`: **11/11 PASS** (0 failed).
- `--tier system`: **3/3 PASS** (0 failed, including live isolated Gemini relay `reply='READY'` and 6-tab geometry `98` button checks).
- `--tier all` (full online gate) & `--offline-only`: **18/18 PASS** (0 failed, exit 0).
