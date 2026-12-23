# Task: Live LLM Inference Readiness, Centered Dialogs, Shared LocalLLM Picker & OOM Recovery

## 1. Goal / Symptom
1. Prevent LLM slots (including bundled LocalLLM) from showing **Active (Green)** until they return a real, non-error response from the model (eliminating false green states when `/v1/models` returns 200 OK while inference returns HTTP `500` / `"Model will not Load"`).
2. Ensure **all** error, warning, info, confirmation, and modal dialogs open cleanly **centered within the main application window** rather than top-left `(0, 0)`.
3. Embed the same hardware-matched Hugging Face / local `.gguf` LocalLLM Model Picker inside the LLM **`Setup`** form (`_change_console_llm_slot`) so users can switch or download models any time without leaving the app.
4. Automatically detect when the bundled LocalLLM model fails to load due to insufficient hardware memory (OOM / HTTP 500 load crash) and offer a centered dialog to jump directly into LLM **`Setup`** to pick or download a compatible model.

## 2. Root Cause / Design
- `probe_llm_slot()` previously skipped `/v1/chat/completions` when `deep_check=False`, and `local_llm_start_done` / `local_llm_toggle_done` immediately painted LocalLLM `"green"` before verifying the model could actually run.
- Native Win32 `tkinter.messagebox` calls and unpositioned `tk.Toplevel` windows ignored the parent window's center coordinates across DPI/multi-monitor setups.
- The hardware-adaptive LocalLLM model picker previously lived only inside First-Run Setup (`bin\hub_setup_ui.py`), not in the console LLM **`Setup`** panel.

## 3. Changes Made (strictly within `C:\Development\AI\AI Agents\AI Primer Agent`)
- **`bin\hub_backend.py`**:
  - Hardened `_probe_openai_inference()` to also reject JSON `"error"` payloads on HTTP 200.
  - Added `_LIVE_INFERENCE_CACHE`, `invalidate_slot_inference_cache()`, and `is_model_load_memory_error()`.
  - Updated `probe_llm_slot()` to verify a real 1-token inference handshake before marking any enabled slot `"green"`, caching verified `(slot_num, base_url, model)` results so steady 15s background polls remain fast and zero-cost.
- **`bin\hub_chat_ui.py`**:
  - Added `center_window_over_parent()`, `show_centered_dialog()`, and drop-in `centered_messagebox` (`.showerror`, `.showwarning`, `.showinfo`, `.askyesno`, `.askyesnocancel`).
- **`bin\hub_setup_ui.py`**:
  - Extracted reusable `LocalLLMModelPickerFrame` with live Hugging Face hardware-tier recommendations (`★ Best Match`), `↻ Refresh Live`, `Search HF`, URL/local `.gguf` input, `Browse Local...`, progress bar, and `Download & Activate`.
  - Switched `messagebox` to `hub_chat_ui.centered_messagebox`.
- **`bin\hub_console_setup_ui.py` & `bin\hub_enhancements_ui.py`**:
  - Switched `messagebox` to `hub_chat_ui.centered_messagebox`.
- **`bin\dev_hub.py`**:
  - Switched `messagebox` to `chat_ui.centered_messagebox` and centered `_confirm_llm_switch()` with `chat_ui.center_window_over_parent()`.
  - Embedded `LocalLLMModelPickerFrame` inside `_change_console_llm_slot()` for the bundled LocalLLM slot (`:11438`), invalidating the inference cache on `Apply`.
  - Updated `local_llm_start_done` / `local_llm_toggle_done` to set `("gray", "Verifying model...")` until real inference verification passes, and added `_maybe_offer_compatible_local_model()` to display a centered `"LocalLLM Model Could Not Load"` dialog with **`Choose a Compatible Model...`** -> opens LLM **`Setup`**.
- **`bin\hub_regression_llm_matrix.py` & `bin\test_dev_hub.py`**:
  - Added `do_POST` to `REG-WEB-04`'s mock OpenAI server so strict live inference verification passes cleanly.
  - Added automated tests verifying HTTP 500 `"Model will not load"` -> `"red"`, HTTP 200 -> `"green"` + cache reuse, `is_model_load_memory_error()`, `center_window_over_parent()`, and `_local_model_picker` inside LLM `Setup`.

## 4. Verification Results
- `Scripts\build_exe.ps1` exited **`0`** (all gates passed):
  - **15/15** `bin\test_dev_hub.py --offline-only` (`PASS`)
  - **10/10** `bin\test_llm_transport.py` (`PASS`)
  - **66-test** Silent Regression Pack (`PASS`, incl. `REG-WEB-04`)
  - **`TK-CALLBACK-GATE`**: `0` errors
  - Built **`AI_Primer_Agent.exe`** (`16.7 MB`) + both frozen clean-folder smoke tests (`SMOKE_OK` & `SETUP_SMOKE_OK`) **`PASS`**.
- **Verified zero modifications outside `C:\Development\AI\AI Agents\AI Primer Agent`.**

## 5. Follow-Up Fix: AMD Radeon RX 9060 XT & Multi-GPU Detection in Bundled LocalLLM Picker
- **Symptom:** The Bundled LocalLLM section of `LLM Setup` did not recognize the installed **AMD Radeon RX 9060 XT (15.9 GB VRAM)** GPU.
- **Root Causes:**
  1. `_detect_gpus_from_llama_server()` and `_detect_gpus_from_os()` in `bin\hub_portable_llm.py` spawned `llama-server.exe --list-devices` and `powershell.exe` without `_hp.isolated_child_dll_dir()`, `env=_hp.clean_subprocess_env()`, or `cwd=str(exe.parent)` — causing frozen PyInstaller `_MEIPASS` DLL/env interference to break AMD/Vulkan enumeration and fall back to `nvidia-smi` (NVIDIA-only).
  2. `detect_all_gpus()` previously short-circuited (`_detect_gpus_from_llama_server(...) or _detect_gpus_from_os()`), dropping AMD GPUs whenever `llama-server` only listed an NVIDIA GPU (e.g., over RDP).
  3. `LocalLLMModelPickerFrame` waited for Hugging Face HTTP requests before displaying detected hardware and lacked a `GPU Device:` selector for multi-GPU hosts.
- **Fixes Applied:**
  - **`bin\hub_portable_llm.py`**: Wrapped all GPU probe subprocesses in `_hp.isolated_child_dll_dir()` + `_hp.clean_subprocess_env()` + `cwd=str(exe.parent)`, added zero-subprocess pure-Python `winreg` 64-bit `HardwareInformation.qwMemorySize` reader (`_read_winreg_gpu_vram_map()`), and updated `detect_all_gpus()` to merge `llama-server --list-devices` with OS/registry GPUs so AMD/NVIDIA/Intel cards are never dropped.
  - **`bin\hub_setup_ui.py`**: Added instant hardware display (`hw_fast` queue event before HF HTTP calls) and a **`GPU Device:`** selector dropdown in `LocalLLMModelPickerFrame` (listing `AMD Radeon RX 9060 XT (15.9 GB VRAM)`, `Quadro P2000 (5.1 GB VRAM)`, `All GPUs (21.0 GB)`, `CPU Only`, persisted to `LocalLLM\manifest.json`).
  - **`bin\hub_regression_llm_matrix.py` & `bin\test_dev_hub.py`**: Added regression test verifying `detect_all_gpus()` merges OS-detected `AMD Radeon RX 9060 XT (15.9 GB)` even when `llama-server` only returns `Quadro P2000`, and updated `REG-S*-03/04` to handle external HTTP 402/429 quota/billing responses cleanly as `"Not Sure"`.
- **Re-verified:** `Scripts\build_exe.ps1` **15/15 PASS**, `AI_Primer_Agent.exe` (`16.7 MB`) rebuilt + both frozen clean-folder smoke tests **PASS**.

## 6. Follow-Up Enhancements: Multi-GPU Default Rule (Most Available VRAM + Prefer No Display) & Go / Rust Support
- **`bin\hub_portable_llm.py` & `bin\hub_setup_ui.py`**:
  - Added `_detect_display_connected_gpu_norms()` (Windows `EnumDisplayDevicesW` `DISPLAY_DEVICE_ATTACHED_TO_DESKTOP`, 0 subprocesses) and `pick_default_gpu()`, which chooses the GPU with the **most available VRAM (`vram_free_gb`)** and strongly **prefers a headless GPU (not connected to a display)** within 15% of the top available VRAM.
  - Updated `detect_all_gpus()`, `_detect_gpu()`, `detect_host_hardware()`, `build_gpu_selector_options()` (adding `, Display` vs `, Dedicated` indicator on multi-GPU hosts), `resolve_selected_gpu()`, `start_portable_llm()`, and `LocalLLMModelPickerFrame` (also fixing `hardware_for_gpu_option()` call in `hub_setup_ui.py`).
- **`bin\hub_projects.py`**:
  - Added **`Go`** (`Go (Golang)`) and **`Rust`** (`Rust (Cargo / rustc)`) to `PROJECT_TAXONOMY["Software Application"]`, `PROJECT_TYPE_CAPABILITY_CHOICES["Software Application"]`, and `detect_capability_software()` (with `mcp-live-debugging` / `mcp-debugger` support).
- **`bin\test_dev_hub.py`**:
  - Added automated assertions verifying `pick_default_gpu()` (headless preference + large-VRAM override) and `Go`/`Rust` capability detection & taxonomy entries.
- **Re-verified:** `Scripts\build_exe.ps1` **15/15 PASS**, `AI_Primer_Agent.exe` (`16.7 MB`) rebuilt + both frozen clean-folder smoke tests **PASS**.

## 7. Root-Cause Fix: Frozen `AI_Primer_Agent.exe` (`runw.exe`) GPU Detection via Pure-`ctypes` DXGI + `stdin=DEVNULL`
- **Root Cause:** In frozen PyInstaller `--noconsole` (`runw.exe`), launching `subprocess.run(..., capture_output=True)` without `stdin=subprocess.DEVNULL` can raise `OSError: [WinError 6] The handle is invalid` (or stall `powershell.exe` on stdin), causing subprocess-based GPU probes to silently return `[]` inside the built `.exe` even though unfrozen `python.exe` succeeded.
- **Fixes Applied:**
  - **`bin\hub_portable_llm.py`**:
    - Added zero-subprocess pure-`ctypes` **`_detect_gpus_from_dxgi()`** (`dxgi.dll` `CreateDXGIFactory1` -> `EnumAdapters1` -> `GetDesc1` + `EnumOutputs(0)`), detecting every physical GPU with accurate 64-bit `DedicatedVideoMemory` and real monitor attachment (`has_display=True` on `Quadro P2000`, `has_display=False` on `AMD Radeon RX 9060 XT`) in ~1 ms across frozen `runw.exe`, Console, and RDP.
    - Added `stdin=subprocess.DEVNULL` (and `-InputFormat None` on `powershell.exe`) to `_detect_gpus_from_llama_server()` and `_detect_gpus_from_os()`.
    - Merged DXGI `has_display` onto `llama-server` Vulkan entries so `GPU Device:` shows `Vulkan0 — Quadro P2000 (5.1 GB VRAM, 4.4 GB free, Display)` and `Vulkan1 — AMD Radeon RX 9060 XT (15.9 GB VRAM, 15.1 GB free, Dedicated)` with `Vulkan1` selected by default.
  - **`bin\dev_hub.py`**: Added `gpus=` and `primary_gpu=` telemetry to `--smoke-test` so `Scripts\build_exe.ps1` verifies live GPU detection directly inside the frozen `AI_Primer_Agent.exe`.
- **Verified Directly Inside Frozen `AI_Primer_Agent.exe`:**
  - `[PASS] Smoke test (Main): SMOKE_OK frozen=True ... gpus=2 primary_gpu=AMD Radeon RX 9060 XT(15.9GB)`
  - `Scripts\build_exe.ps1`: **15/15 PASS**, `AI_Primer_Agent.exe` (`16.71 MB`) rebuilt + both frozen smoke tests **PASS**.

## 8. Project Hierarchy TreeView: Clean Task Name + Runtime `Date Created` Prefix, `Show/Hide Closed` Toggle & Conditional `Delete Forever`
- **`bin\hub_db.py` & `bin\hub_backend.py`**:
  - Added `split_task_date_prefix()` and `clean_task_titles_db()` (automatically invoked during `init_db()`), plus automatic date-prefix stripping inside `upsert_task()` and `update_task_fields()` while preserving any extracted date in `created_date`.
  - Cleaned **71** existing Task rows in `Data\hub.db` and **8** `Tasks\*\task.json` files so stored Task Names contain no baked-in `YYYY-MM-DD - ` prefixes.
- **`bin\hub_console_setup_ui.py`**:
  - Updated `_insert_one_task_node()` to concatenate `<Date Created> - <Clean Task Name>` dynamically at runtime in the Project Hierarchy TreeView while keeping only `<Clean Task Name>` in the Details editor (`tt_v`) and on save (`_verify_save_task()`).
  - Added **`Show Closed` / `Hide Closed`** toggle button (`self.tree_closed_btn`, default hidden for `Closed`/`Completed` items) in the left-pane toolbar.
  - Made **`Delete Forever`** (`self.tree_perm_del_btn`) visible **only** when Removed/Hidden items are displayed (`_show_hidden == True`), hidden via `.grid_remove()` otherwise.
- **`bin\test_dev_hub.py`**:
  - Added automated assertions verifying date-prefix stripping, runtime TreeView concatenation, `Show Closed` / `Hide Closed` filtering, and conditional `Delete Forever` visibility.
- **Re-verified:** `Scripts\build_exe.ps1` **15/15 PASS**, rebuilt **`AI_Primer_Agent.exe` (`16.71 MB`)** + both frozen smoke tests **PASS**.



