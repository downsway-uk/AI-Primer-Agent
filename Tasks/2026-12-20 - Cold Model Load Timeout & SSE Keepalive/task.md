# Task: Cold Model Load Timeout Separation & SSE Keepalive Heartbeat

## 1) Goal / Symptom
Cline timed out too aggressively when waiting for large local/LAN models that were verified available on an online LLM server (`llama-server`, Ollama, LM Studio) but not yet loaded into VRAM/RAM. Cold model loading was being treated the same as a stalled server or a mid-inference thinking loop.

## 2) Findings / Root Cause
1. `AutoRouterServer` (`bin\hub_auto_router.py`) waited for upstream `conn.getresponse()` before sending HTTP `200 OK` headers to Cline, leaving Cline's HTTP/AI-SDK client silent during 60–240s+ cold model loads.
2. When backup slots existed, `bin\hub_auto_router.py` clamped `eff_timeout` to `60.0s` even when the primary server was online and actively loading an available model.
3. `StreamLoopGuard` (`bin\hub_router_guards.py`) initialized its reasoning checkpoint clock before token #1 arrived, allowing load/prefill time to eat into reasoning checkpoints.

## 3) Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`: Added `get_model_load_state()` (plus `_model_id_matches`, `_probe_ollama_load_state`, `_probe_llama_health_loading`) detecting `{online, available, state: 'loaded'|'loading'|'unloaded'|'unknown', backend}` across Ollama (`/api/ps` + `/api/tags`), `llama-server` (`/v1/models` `status.value` + `/health` 503), LM Studio (`/v1/models` + `/api/v0/models`), and Cloud fast-path.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py`: Added `model_load_timeout=480.0`, `sse_keepalive_sec=5.0`, `_compute_slot_wait_budget()` (never clamping confirmed cold loads to 60s), `_open_upstream_with_keepalive()` (flushing `: loading model\n\n` SSE comment heartbeats while waiting for upstream headers), non-blocking `socket.timeout` keepalive loop during `resp.readline()`, and clean post-header SSE error fallback.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_router_guards.py`: Added `StreamLoopGuard.start_clock(now=...)` invoked on first real model chunk so cold load & prefill never count against thought-loop checkpoints.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Added `phase == "loading"` UI status (`Loading <model>... (<N>s)`) with amber pulse and busy-turn guard.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`: Added automated tests in `TEST-10` verifying Ollama/`llama-server`/Cloud load-state probing, 480s un-clamped cold-load budget, `StreamLoopGuard.start_clock()`, `: loading model` SSE keepalives, and `phase == "loading"` events.
- `C:\Development\AI\AI Agents\AI Primer Agent\Specifications.md`, `Testing.md`, and `Projects\AI Primer Agent\` mirrors.

## 4) Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)**; `TEST-14` silent Regression Pack `58P/5NS/3NA/0F`.
- `Scripts\build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` with `SMOKE_OK` and `SETUP_SMOKE_OK`.
- `Scripts\sync_to_github.ps1`: Clean sync to `C:\Development\GitHub\AI-Primer-Agent` (`Audit PASS`, 0 secrets, 0 files >50 MB).
