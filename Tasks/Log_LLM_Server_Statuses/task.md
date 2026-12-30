# Task: Write LLM * Server Statuses to `Logs\cline_*.log`

## 1. Goal / Symptom
Enhance the application so the statuses of all configured `LLM *` servers (`LLM 1`, `LLM 2`, `LLM 3`) are written to the logs (`Logs\cline_*.log`).

## 2. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Updated `_audit_event()` so operational/LLM events default to `self._get_cline_logs_dir()` (`<Active Project>\Logs\cline_*.log`) and mirror to `<APP_ROOT>\Logs\cline_*.log` when different.
  - Added `_format_llm_statuses_summary()` and `_log_llm_statuses(trigger, prev_states=...)` recording deduplicated snapshots & state transitions (`slot`, `name`, `tier`, `model`, `enabled`, `health`, `color`, `status`, `changed`) across startup, health probes, start/stop toggles, and slot removal (zero spam on unchanged 30s polls).
  - Included `"llm_statuses"` in `_get_cline_capture_context()`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_embedded_cline.py`:
  - Added `LLM Status:` line directly under `Active LLM:` in the `cline_*.log` capture header.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added automated assertions in `TEST-11` verifying LLM status transition logging, deduplication, `Logs\cline_*.log` destination (zero `.jsonl`), and `LLM Status:` header formatting.

## 3. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
