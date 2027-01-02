# Task: Post-Error Deep LLM Health Check, Sanitized Logging & Auto-Diagnosis

## 1. Goal / Symptom
When a local LLM such as Jan (`Qwen3_8-27B-UD-Q4_K_M`) returns an inference/VRAM error (`failed to allocate Vulkan1 buffer of size 924368640`) in the Console `Response` pane while `/v1/models` still responds HTTP 200, automatically run a deep LLM health check, log all sanitized error/health details, and use an online healthy LLM to diagnose the error automatically.

## 2. Findings / Root Cause
- Jan's `jan-llama-worker.exe` ran with `--models-max 2 --slot-cache-mib 8192` and `router.preset.ini` configured `device = Vulkan1` and `fit = off`; when VRAM was tight, `llama.cpp` failed to allocate an 882 MiB `Vulkan1` buffer even though `GET /v1/models` still returned HTTP 200.
- `probe_llm_slot()` previously checked only TCP + `/v1/models`, and `chat_err` did not automatically re-probe slots or invoke an online LLM diagnostician.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_backend.py`: Added `_probe_openai_inference()`, `_probe_gemini_live()`, `deep_check=True` option on `probe_llm_slot()`, `_call_llm_diagnostician()`, and `diagnose_error_with_available_llms()` (strictly sanitized + Cloud privacy guardrail).
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Enabled `deep_check=True` on `LLMs` tab `Test`, added guarded `_trigger_post_error_health_and_diagnosis()`, logged `error.console_chat_err` / `llm.error_health_check` / `llm.error_diagnosis` to `hub_events.jsonl`, and appended formatted **`Auto-Diagnosis (<LLM>):`** blocks to the Console `Response` pane.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`: Added `TEST-19` with a local mock Jan HTTP server returning HTTP 200 on `/v1/models` and HTTP 500 `Vulkan1` on `/v1/chat/completions`, verifying `deep_check=True` -> RED, privacy block, sanitized logging, and `Auto-Diagnosis` rendering.
- `C:\Development\IDE_Tools\Specifications.md`, `C:\Development\IDE_Tools\Testing.md`, `C:\Development\IDE_Tools\Project.md`: Documented `SPEC-18` and `TEST-19`.

## 4. Verification Results
- `bin\test_dev_hub.py --tier all`: **19/19 PASS (0 failed, exit 0)**.
