# Task: Multi-GPU Selection & In-Place Models Panel

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
1. On a dual-GPU workstation (NVIDIA Quadro P2000 5 GB + AMD Radeon RX 9060 XT 16 GB), the Portable LLM `Models` form only listed the NVIDIA GPU and offered no way to pick which GPU `llama.cpp` should use.
2. Clicking `Models` on the Software tab opened a floating `tk.Toplevel` popup window instead of replacing the Software tab panels in-place underneath the main tab row (`Console`, `Projects & Tasks`, `LLMs`, `Computers`, `Software`, etc.).

## 2. Findings / Root Cause
- `bin\hub_portable_llm.py` (`_detect_gpu()`) returned immediately after querying `nvidia-smi`, never enumerating additional GPUs (such as AMD Radeon RX 9060 XT), and Windows `Win32_VideoController.AdapterRAM` is capped at 32-bit 4 GB.
- `llama-server.exe --list-devices` reports all active Vulkan devices and live VRAM directly (`Vulkan0: Quadro P2000 (5223 MiB, 4468 MiB free)`, `Vulkan1: AMD Radeon RX 9060 XT (16304 MiB, 15445 MiB free)`) and supports `--device <dev1,dev2,...>` and `--split-mode layer`.
- `bin\dev_hub.py` (`_open_portable_models()`) instantiated a floating `PortableModelManagerDialog(tk.Toplevel)`.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_portable_llm.py`:
  - Added `parse_llama_list_devices()`, `_detect_gpus_from_llama_server()`, `_detect_gpus_from_os()` (combining `nvidia-smi` + active `Win32_VideoController` + 64-bit registry `HardwareInformation.qwMemorySize`), and `detect_all_gpus()`.
  - Added `build_gpu_selector_options()`, `resolve_selected_gpu()` (defaults to highest-VRAM GPU), `hardware_for_gpu_option()`, `build_llama_device_args()`, and `set_gpu_device()` persisting `gpu_device`/`gpu_label` in `PortableLLM\manifest.json`.
  - Updated `start_portable_llm()` and `get_portable_llm_health()` to apply `--device` flags and report all GPUs + selected GPU.
- `C:\Development\IDE_Tools\bin\hub_installer.py`:
  - Updated `set_autostart()` for `portable_llm` to include `pllm.build_llama_device_args(...)` so Windows Auto-Start launches `llama-server` on the selected GPU.
- `C:\Development\IDE_Tools\bin\hub_portable_llm_ui.py`:
  - Refactored the Models view into an embedded **`PortableModelManagerPanel(ttk.Frame)`** with a **`GPU for llama.cpp:`** combobox (individual GPUs, `All GPUs`, `CPU Only`), live hardware-fit recalculation when GPU selection changes, and **`Back to Software`** buttons (keeping `PortableModelManagerDialog` as a thin compatibility wrapper).
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Wrapped Software tab content inside `self._sw_main_panel` under `self._sw_tab`; `_open_portable_models()` replaces `self._sw_main_panel` in-place with `PortableModelManagerPanel` directly underneath the visible top tab row, and `_close_portable_models()` restores `self._sw_main_panel` cleanly.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` (`TEST-23`), `Project.md`, `Specifications.md`, `Testing.md`:
  - Added automated multi-GPU, `--device` CLI flag, dynamic model-fit, and zero-floating-window in-place panel tests and updated living docs.

## 4. Verification Results
- Live workstation check: detected both GPUs (`Vulkan0 — Quadro P2000 (5.1 GB VRAM, 4.4 GB free)` and `Vulkan1 — AMD Radeon RX 9060 XT (15.9 GB VRAM, 15.1 GB free)`), plus `All GPUs (21.0 GB combined VRAM)` and `CPU Only`, defaulting to `Vulkan1` (`['--device', 'Vulkan1', '-ngl', 'auto']`).
- `bin\test_dev_hub.py --tier unit`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration`: **24/24 PASS (0 failed)** (including updated `TEST-23`)
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)**
