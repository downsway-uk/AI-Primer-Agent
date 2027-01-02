# Task: Unified Web Search (ON/OFF Air-Gap) & Silent Bundled-Software Regression Runner

- **Date:** 2026-12-04
- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools\Projects\Ai Agent Assistant`)
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
1. Make **Web Search** work reliably across ANY configured LLM server (`llama-server`, LAN Ollama, Cloud Gemini) when **ON**, and remain strictly air-gapped when **OFF**.
2. Extend the Regression Test Pack with tests for **Web Search ON/OFF** AND strictly **silent, non-destructive** checks for **every bundled 3rd-party portable software item**.
3. Add a **`Run Regress.`** button on `System Administration -> System Health & Logs` that runs the full silent, non-destructive regression suite and streams each test live into the `System Health & Sanitized Logs` pane with RAG-colored text verdicts (**`[PASS]`** Green / **`[NOT SURE]`** Amber / **`[FAIL]`** Red).

## 2. Findings / Root Causes
- Portable `duckduckgo-mcp-server` returned `HTTP 202` / `0` results due to missing `curl-cffi`, while LAN SearXNG (`http://192.168.0.16:8081/search?format=json`) was live (`HTTP 200`, 41 results) but unregistered.
- `hub_debug_tools.register_portable_debug_mcps()` defaulted `chrome-devtools.disabled` to `False`, causing an air-gap leak when `Web Search` was OFF.
- `_toggle_web_search()` updated `cline_mcp_settings.json` without restarting a running Embedded Cline TUI session.
- `Direct Chat` ignored the `Web Search` toggle, and `probe_llm_slot()` did not verify live search-backend reachability.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_web_search.py` (new): Pure-stdlib AV-safe search engine (LAN SearXNG first, `System32\curl.exe --ssl-no-revoke` DuckDuckGo Lite + Wikipedia OpenSearch fallback, privacy guardrail) + standalone JSON-RPC 2.0 MCP stdio server (`--mcp`) exposing `web_search` and `fetch_url`.
- `C:\Development\IDE_Tools\bin\hub_regression_llm_matrix.py` (new): LLM Routing Ladder, Clean Unavailability & Fallback Matrix (individual or all servers offline), Missing Model / HTTP 500 Clean Error Handling, Web Search ON/OFF/Privacy/Mismatch Probes, and a dynamic **5-test per-deployed LLM Server & Model Matrix** (`REG-S<n>-01..05`: Health, Clean Unavailability, Web Search OFF, Web Search ON, Bundled Cline CLI & Portable MCP Tools).
- `C:\Development\IDE_Tools\bin\hub_regression_runner.py` (new): Comprehensive **57-test** strictly silent (`CREATE_NO_WINDOW`, `stdin=DEVNULL`, zero popups) and non-destructive regression runner across all 8 application domains (`REG-CORE-01..05`, `REG-DB-01..06`, `REG-PROJ-01..05`, `REG-LLM-01..06`, `REG-WEB-01..04`, `REG-S1..S3-01..05`, `REG-SW-01..13`, `REG-OPS-01..03`).
- `C:\Development\IDE_Tools\SysOps\bin\sysops_backend.py`: Added `"web-search"` to `_WEB_MCP_SEARCH` / `_WEB_MCP_ALL`; ON activates `"web-search"` (keeping broken `duckduckgo` disabled); OFF disables all 5 web/browser MCPs.
- `C:\Development\IDE_Tools\bin\hub_debug_tools.py`: Initialized `chrome-devtools.disabled = not web_on` on fresh registration to enforce strict air-gap defaults.
- `C:\Development\IDE_Tools\bin\hub_backend.py`: Registered `web-search` MCP in `bootstrap_portable_cline_config()`, wired `probe_web_search_backend()` into `probe_llm_slot()`, added `web_search_enabled` live search context injection into `send_direct_chat_message()`, and re-exported `hub_web_search` and `hub_regression_runner` APIs.
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Reloaded running Embedded Cline on `_toggle_web_search()`, passed `web_on` (captured safely on the main thread) into `Direct Chat`, added **`Run Regress.`** button + RAG text tags (`rag_pass` `#1e7a46`, `rag_not_sure` `#b45309`, `rag_fail` `#c62828`) + live streaming handlers in `System Administration -> System Health & Logs`.
- `C:\Development\IDE_Tools\build_exe.ps1`: Added `hub_web_search` and `hub_regression_runner` to `$hidden_imports` and `hub_web_search.py` to `$data_pairs`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Projects\Ai Agent Assistant\Specifications.md`, `Projects\Ai Agent Assistant\Testing.md`: Added `SPEC-37` / `TEST-37`.

## 4. Verification Results
- Silent & Non-Destructive Regression Pack (`bk.run_regression_pack()`): **57/57 PASS (0 Not Sure, 0 Fail)** across all 8 functional domains and all 3 deployed LLM servers (`Qwen3.8-27B-Q4_K_M`, `qwen3.8-flash-next:ud-q4_k_xl`, `gemini-4-neon`), with zero popups and zero workspace mutations.
- PowerShell 5.1 AST & ASCII check (`build_exe.ps1`): `0 AST errors`, `0 non-ASCII`.
- Full 3-Tier Suite (`bin\test_dev_hub.py --offline-only`): **37/37 PASS (0 failed)** (`TEST-01`–`TEST-37`, including `57/57` inside `TEST-37` and live Slot 1 & Slot 2 chat in `TEST-28`).
