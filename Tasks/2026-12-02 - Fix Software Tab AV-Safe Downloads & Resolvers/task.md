# Task: Fix Software Tab AV-Safe Downloads & Resolvers

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
Clicking `Install` on the Software Tab failed for `Portable LLM + DDG Search`, `XAMPP`, and `Thonny`:
- `Portable LLM`: `<urlopen error [WinError 10054] An existing connection was forcibly closed by the remote host>`
- `XAMPP`: `<urlopen error [WinError 10054] An existing connection was forcibly closed by the remote host>`
- `Thonny`: `No release asset matching '^thonny-.*-windows-portable(?:-x64)?\.zip$' in thonny/thonny.`
- `Check Updates` silently reported everything up to date because `fetch_latest_version()` swallowed `WinError 10054`.

## 2. Findings / Root Cause
1. **Kaspersky TLS Reset on Python `urllib` / `pip` (`WinError 10054`):** Direct outbound HTTPS connections from `python.exe` and `pythonw.exe` are forcibly reset by Kaspersky (`WinError 10054`). This broke `Portable LLM`, `XAMPP`, `Check Updates`, `pip install duckduckgo-mcp-server`, AND `Thonny` (`resolve_github_release_asset()` caught the `10054` exception inside `except Exception: continue` and threw a misleading regex mismatch error even though `thonny-5.0.1-windows-portable-x64.zip` matched cleanly).
2. **XAMPP SourceForge Download URL & User-Agent:** `https://sourceforge.net/projects/xampp/files/.../download` returns `HTTP 403` / HTML with browser User-Agents, whereas `https://downloads.sourceforge.net/project/xampp/XAMPP%20Windows/<ver>/<file>.zip` with `curl.exe`'s native User-Agent redirects (`302 -> 200/206`) directly to the binary ZIP (`PK\x03\x04`, 226.4 MB).
3. **Antivirus-Safe Native Transport:** Microsoft-signed Windows Schannel `C:\Windows\System32\curl.exe --ssl-no-revoke` succeeds 100% cleanly from `pythonw.exe` across all external HTTPS hosts without modifying antivirus settings.

## 3. Changes Made
- `C:\Development\IDE_Tools\SysOps\bin\sysops_installer.py`:
  - Added shared AV-safe HTTP helpers (`_find_system_curl`, `_is_external_https`, `_curl_base_args`, `_curl_get_bytes`, `http_get_bytes`, `http_get_text`, `http_get_json`, `http_get_final_url`, `_probe_content_length`, `_curl_download_file`) using `C:\Windows\System32\curl.exe --ssl-no-revoke` on Windows external HTTPS with automatic `urllib` fallback and progress/cancellation support.
  - Updated `_download_file_stream()`, `resolve_github_release_asset()`, `_resolve_dynamic_installer()`, and `fetch_latest_version()` to use the AV-safe transport; `resolve_github_release_asset()` now surfaces real network errors instead of masking them as regex mismatches.
  - Kept binary download requests on `curl`'s native User-Agent (no forced Chrome UA) so SourceForge mirrors serve direct binary ZIPs cleanly.
- `C:\Development\IDE_Tools\bin\hub_installer.py`:
  - Routed `_resolve_python_embed_zip()`, `_resolve_nodejs_lts_zip()`, `_resolve_xampp_portable_zip()`, and `fetch_latest_version()` through `si.http_get_*`.
  - Updated `_resolve_xampp_portable_zip()` to emit `https://downloads.sourceforge.net/project/xampp/XAMPP%20Windows/{ver}/{fname}`.
  - Updated `fetch_latest_version()` for `portable_llm` to use `pllm.resolve_llama_release_asset()`.
- `C:\Development\IDE_Tools\bin\hub_portable_llm.py`:
  - Routed `resolve_llama_release_asset()` and `_download_file()` (used for both `llama-server` ZIPs and Hugging Face GGUF models) through the AV-safe `curl.exe --ssl-no-revoke` transport with progress and cancellation support.
  - Added loopback-only (`127.0.0.1`) PEP 503 PyPI relay `_CurledPyPIRelay` + `_pip_install_via_av_safe_transport()` so `pip install duckduckgo-mcp-server` succeeds cleanly alongside Kaspersky.
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Fixed `kind == "health"` queue handler to split string payloads by line (`payload.splitlines()`) instead of iterating character-by-character over `str` (eliminating vertical 1-char-per-line `[HEALTH]` output in Setup Log).
  - Suppressed hover health log dumps while an installation is actively running (`not self._setup_busy`) so install logs stay clean.
  - Packed right-side status/action buttons before `name_lbl` on each Software row so long item names never clip `Models`, `Start`, `Stop`, or `Install` buttons.
- `C:\Development\IDE_Tools\bin\hub_installer.py`:
  - Upgraded `_safe_extract_zip()` with `_extract_zip_fast()` using Windows built-in `tar.exe -xf` (matching `AI_Dev_Setup.ps1`'s `Expand-ZipSafe`) + same-volume staging + ZipSlip header validation + `zipfile` fallback, making large archive installs (`Thonny`, `XAMPP`, `Node.js`) fast while preserving `htdocs\` and `mysql\data\` on XAMPP updates.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` (`TEST-24`), `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Specifications.md`, `Testing.md`:
  - Added automated assertions for AV-safe curl args, XAMPP direct mirror URL, GitHub error surfacing, `_CurledPyPIRelay` link rewriting, and multi-line `health` queue rendering, and updated documentation.

## 4. Verification Results
- Live `pythonw.exe` check across all 8 Software items: **8/8 resolved & version-checked** (`Portable LLM b12927` 38.1 MB, `XAMPP 8.2.12` 226.4 MB, `Thonny 5.0.1` 46.2 MB, `OpenSSH 10.4.0` 6.0 MB, `Git 2.56.1` 69.6 MB, `Node.js 26.14.0` 41.1 MB, `Python 3.14.10` 12.6 MB, `Cline 3.0.76`).
- Live sandbox portable install of OpenSSH via `inst.install_item()` extracted cleanly (`ssh.exe` verified) and live `_CurledPyPIRelay` resolved `duckduckgo-mcp-server (0.7.0)` via `pip` with exit `0`.
- `bin\test_dev_hub.py --tier unit`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration`: **24/24 PASS (0 failed)**
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)**
