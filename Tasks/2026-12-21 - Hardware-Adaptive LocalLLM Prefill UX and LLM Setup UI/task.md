# Task: Hardware-Adaptive LocalLLM Prefill UX and LLM Setup UI

- **Date:** 2026-12-21
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
- Initial prompts on LocalLLM (e.g. Qwen4-35B-A3B on 16 GB VRAM or smaller models on low-end laptops) showed a silent `"Thinking..."` spinner for minutes during cold prompt prefill, eroding first-time user confidence.
- Technical tuning (`ctx-size`, hybrid CPU+GPU offload `--load-mode none`, full-VRAM model selection) must be handled **automatically** across low-end to high-end hardware, while giving advanced users simple, uncluttered optional controls in the LLM server configuration form.
- Replace the `"Change"` button caption on Console LLM rows with a clearer, friendlier caption (`"Setup"`).

## 2. Findings / Root Cause
1. `LocalLLM\llama-server.log` confirmed >92% of the multi-minute initial-turn wait was cold prompt prefill (e.g., 511.8 s for 82k tokens @ 160 tok/s) while actual generation was only ~37 s.
2. `bin\hub_portable_llm.py` previously:
   - Measured only Shard 1 of split GGUF models (`mpath.stat().st_size`), overestimating VRAM fit.
   - Forced `max(DEFAULT_CTX_SIZE, hw_init_ctx)` (overriding low-end `16384` up to `32768`).
   - Permanently ratcheted temporary auto-expanded `ctx_size` (e.g., `131072`) in `LocalLLM\manifest.json`.
   - Did not automatically emit `load-mode = none` / `--no-mmap` on hybrid CPU+GPU offload.
3. `bin\hub_skills.py::supplement_project_connectors()` pruned `.hub_managed_skill` skills listed in `app_profile.json` (like `bash-scripting` on Windows).

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_portable_llm.py`:
  - Added `_measure_model_total_bytes()` summing all split GGUF shards for `pick_best_local_model()` (full-VRAM-first preference) and `start_portable_llm()`.
  - Updated `compute_local_ctx_limits()` for VRAM-aware low-end (`16k`), hybrid (`32k` startup, up to `131k` on demand), and high-VRAM (`65k` startup) defaults, and respected `ctx_override` separately from ephemeral `ctx_size` so startup never ratchets permanently.
  - Added `resolve_effective_load_mode()` and `--load-mode` / `--no-mmap` flag detection, auto-enabling `load-mode = none` on hybrid CPU+GPU offload (with optional `auto`/`none`/`mmap` user override).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py` & `bin\dev_hub.py`:
  - Added `_read_local_prefill_progress()` and `phase="prefill"` live progress display (`Reading context... XX% (~YYs left · Z tok/s)`) in the Console progress badge.
  - Renamed Console LLM row `"Change"` button to **`"Setup"`** and form title to **`"LLM N Setup — Server & Model"`**.
  - Added one compact optional **`Context / Load:`** row (defaulting to `Auto (Recommended)`) in the LLM Setup form; `Load:` displays only for LocalLLM slots and restarts LocalLLM automatically when changed.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_skills.py`:
  - Preserved `app_profile.json` skills during `supplement_project_connectors()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_llm_transport.py` & `bin\test_dev_hub.py`:
  - Added tests for low-end/hybrid/high-VRAM ctx limits, automatic hybrid load mode, `app_profile.json` skill preservation, live `prefill` badge formatting, `"Setup"` caption, and `Context / Load` override parsing.
- `C:\Development\AI\AI Agents\AI Primer Agent\AI_Primer_Agent.exe`:
  - Rebuilt via `Scripts\build_exe.ps1` (running mandatory pre-release test gate + frozen smoke tests).

## 4. Verification Results
- `Scripts\build_exe.ps1` executed `bin\test_dev_hub.py --offline-only`: **15/15 passed (0 failed)**, **0** unhandled Tkinter callback errors, **5/5** HTTP/1.1 transport & hardware-tuning contract checks passed.
- Rebuilt `AI_Primer_Agent.exe` (16.55 MB); both `SMOKE_OK frozen=True` and `SETUP_SMOKE_OK frozen=True` passed.
