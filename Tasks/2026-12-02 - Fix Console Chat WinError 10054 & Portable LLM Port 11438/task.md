# Task: Fix Console Chat WinError 10054 & Portable LLM Port 11438

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
Chatting on the **Console** tab with the local Portable LLM (`Qwen3.8-27B-Q4_K_M` on `http://127.0.0.1:8088/v1`) failed with `[WinError 10054] An existing connection was forcibly closed by the remote host` (and `ECONNRESET` in Cline CLI), while PowerShell `Invoke-RestMethod` to the same endpoint succeeded.

## 2. Findings / Root Cause
1. **Kaspersky Web Anti-Virus Monitors Port `8088`:** Port `8088` is in Kaspersky's default monitored HTTP proxy/web port list (unlike `:1337` or `:11434`). As a result, Kaspersky reset HTTP `POST` connections to `127.0.0.1:8088` from both `pythonw.exe` (`WinError 10054`) and `cline.exe` / Bun (`ECONNRESET`), while ports `11438`, `18088`, and `1338` succeeded cleanly with `200 OK` from `pythonw.exe` and `cline.exe`.
2. **No AV-Safe HTTP Fallback in `hub_backend.py` / `sysops_backend.py`:** Direct Chat, deep 1-token health probes, Auto-Diagnosis, live context probing, and `fetch_models()` relied strictly on `urllib.request.urlopen()` without falling back to Microsoft-signed `C:\Windows\System32\curl.exe` on `WinError 10054` / TLS resets.
3. **4× KV Cache Overhead on `llama-server`:** Without `--parallel 1`, `llama-server` defaulted to 4 concurrent slots (`n_slots = 4`), allocating 4× KV cache VRAM on single-user desktop GPUs.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_backend.py`:
  - Added `_find_system_curl_bin()`, `_should_curl_fallback()`, `_curl_json_request()` (passes POST bodies via stdin and secret headers via ephemeral `-K` config files so zero prompts/keys appear in CLI args), and `_http_json_request()`.
  - Wired `_http_json_request()` into `send_direct_chat_message()`, `_probe_openai_inference()`, `_call_slot_for_diagnosis()`, `_classify_complexity_with_local_llm()`, and `detect_server_context_window()`.
  - Updated `_SOFTWARE_LLM_DEFAULTS`, `_LOCAL_DISCOVERY_PORTS`, `_LAN_DISCOVERY_PORTS`, `_server_friendly_name()`, and `_probe_http_llm_endpoint()` to prefer AV-safe port `11438` (retaining `8088` recognition for compatibility).
- `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py`:
  - Added AV-safe `System32\curl.exe` fallback on `WinError 10054` / TLS errors in `fetch_models()`.
- `C:\Development\IDE_Tools\bin\hub_portable_llm.py` & `C:\Development\IDE_Tools\bin\hub_installer.py`:
  - Changed `DEFAULT_PORT` from `8088` to `11438` with automatic `8088 -> 11438` migration in `load_manifest()`.
  - Added `--parallel 1` to `start_portable_llm()` and `set_autostart()` to cut single-user KV cache VRAM usage by 4×.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Added simulated `ConnectionResetError(10054)` -> `curl.exe` fallback tests in `TEST-27`, isolated `TEST-23`'s temp port, and tuned `TEST-28` for live 27B reasoning models.
- Migrated running `PortableLLM` server & Slot 1 to `http://127.0.0.1:11438/v1` and rebuilt `C:\Development\IDE_Tools\Releases\AI_DevOps_Agent.exe`.

## 4. Verification Results
- Live `pythonw.exe` deep probe & Direct Chat against running `Qwen3.8-27B-Q4_K_M`: **PASS** (`ok=True`, `'Hello there friend'`).
- `bin\test_dev_hub.py --tier unit`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration`: **24/24 PASS (0 failed)** (including updated `TEST-23` & `TEST-27`)
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)** — **`TEST-28` LIVE PASS** on Slot 1 `http://127.0.0.1:11438/v1` (`Qwen3.8-27B-Q4_K_M`: Direct Chat + Non-Actionable Caption + 2-turn Cline CLI `pwd`/`ls`).
- Rebuilt `Releases\AI_DevOps_Agent.exe` + clean-folder `--smoke-test` **PASS**.
