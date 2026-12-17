# Task: Portable LLM (llama-server) and DuckDuckGo MCP

## 1. Goal / Symptom
Add a strictly **portable-only** local LLM server option to the **AI DevOps Agent** `Software` tab combining **`llama-server` (`ggml-org/llama.cpp`)** and **`duckduckgo-mcp-server`** (`nickclyde/duckduckgo-mcp-server`), complete with pure-stdlib hardware detection (RAM/GPU/VRAM), hardware-aware GGUF model management, Start/Stop lifecycle, LLM Slot 1 integration, and seamless non-destructive alignment with the existing Console `Web Search` ON/OFF toggle.

## 2. Findings / Root Cause
- Live GitHub API inspection of `ggml-org/llama.cpp` revealed that `/releases/latest` (`v1.1.0`) contains only `nightly-tag.txt` with no binary archives; Windows Vulkan (`~38 MB`) and CPU (`~24 MB`) portable zips are published under rolling `bNNNNN` releases (e.g., `b12867`). Scanning `/releases?per_page=12` for matching binary assets prevents broken downloads.
- Live Hugging Face API inspection confirmed exact single-file `Q4_K_M` GGUF paths (avoiding multi-shard `00001-of-00003` splits on 32B models by using `bartowski/Qwen2.5-Coder-32B-Instruct-GGUF` and `unsloth/Qwen3-*`).
- `SysOps\bin\sysops_backend.py` and `bin\hub_backend.py` already toggle and RAG-probe `"duckduckgo"` inside `cline_mcp_settings.json`, so wiring the portable `duckduckgo-mcp-server` venv executable while preserving `disabled` integrates cleanly with zero API keys and zero security regression.

## 3. Changes Made
- Created `C:\Development\IDE_Tools\bin\hub_portable_llm.py` — stdlib-only portable LLM & DDG MCP backend (`detect_host_hardware`, `evaluate_model_fit`, `get_compatible_models`, `resolve_llama_release_asset`, `install_portable_llm_bundle`, `register_portable_ddg_mcp`, `download_gguf_model`, `start_portable_llm`, `stop_portable_llm`, `get_portable_llm_status`, `get_portable_llm_health`, `check_portable_llm_update`).
- Created `C:\Development\IDE_Tools\bin\hub_portable_llm_ui.py` — `PortableModelManagerDialog` (hardware summary, 1.2x headroom filter toggle, Vulkan/CPU backend selector, streaming GGUF download with progress & cancel, `Set Active & Start`, `Stop Server`, `Assign to LLM Slot 1`, `Delete Model`).
- Updated `C:\Development\IDE_Tools\bin\hub_installer.py` — added `portable_llm` (`Portable LLM + DDG Search (llama-server :8088, Portable Only)`) under `Local LLM Servers` across all 5 topics with strict portable-only enforcement, `stop_server`, Auto-Start, health diagnostics, and update checks.
- Updated `C:\Development\IDE_Tools\bin\dev_hub.py` — added inline `Models` and `Stop` controls on the Software tab for `portable_llm`, 1-click Slot 1 assignment callback, and clean `llama-server` teardown on Hub exit (when `Auto-Start` is unchecked).
- Updated `C:\Development\IDE_Tools\bin\hub_backend.py` & `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py` — added `Portable llama-server (Local :8088)` friendly name and preset.
- Updated `C:\Development\IDE_Tools\bin\test_dev_hub.py` — added `hub_portable_llm.py` / `hub_portable_llm_ui.py` to `TEST-01` and added **`TEST-23`** (`SPEC-22`).
- Updated `Project.md`, `Specifications.md` (`SPEC-22`), and `Testing.md` (`TEST-23`) in both root and `Projects\AI DevOps Agent\`.

## 4. Verification Results
- Executed `C:\Development\IDE_Tools\Thonny\python.exe C:\Development\IDE_Tools\bin\test_dev_hub.py --tier all` -> **23/23 PASS (0 failed, exit 0)**.
- Executed `C:\Development\IDE_Tools\Thonny\python.exe C:\Development\IDE_Tools\bin\test_dev_hub.py --tier all --offline-only` -> **23/23 PASS (`TEST-06` skipped, 0 failed, exit 0)**.
