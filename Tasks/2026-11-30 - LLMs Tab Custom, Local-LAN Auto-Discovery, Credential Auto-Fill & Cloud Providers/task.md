# Task: LLMs Tab Custom Option, Localhost & LAN Auto-Discovery, Registered DPAPI Credential Auto-Fill & Cloud Providers Table

## 1. Goal / Symptom
1. Add `Custom` as a permanent option on the LLMs tab `Name:` dropdown so users can manually enter new Local, LAN/Network, or Cloud-hosted LLM servers.
2. Auto-discover active LLM server hosts on the user's local machine and local network (LAN).
3. Automatically populate saved credentials (from the Windows DPAPI vault) when selecting an already-registered LLM server.
4. Add a SQLite `cloud_llm_providers` table populated with the most popular Cloud LLM providers (Google Gemini, OpenAI/ChatGPT, OpenRouter, Anthropic/Claude, DeepSeek, Groq, Mistral AI, xAI/Grok, Perplexity AI, Together AI, Fireworks AI, Cohere) where the user manually enters their API key.

## 2. Findings / Root Cause
- Previously, `discover_active_llm_servers()` only checked the 3 Software Tab local apps plus previously saved `llm_servers`; it did not scan localhost/LAN for running LLM servers (such as Ollama, LM Studio, llama.cpp, vLLM), did not provide a `Custom` entry or a SQLite table of popular Cloud LLM providers, and cleared `key_v` even for already-registered servers.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_db.py` — Added `cloud_llm_providers` table, `DEFAULT_CLOUD_LLM_PROVIDERS` (12 popular Cloud LLM providers, zero API keys in SQLite), non-destructive `_seed_cloud_llm_providers()` in `init_db()`, `list_cloud_llm_providers()`, and `upsert_cloud_llm_provider()`.
- `C:\Development\IDE_Tools\bin\hub_backend.py` — Added `get_registered_server_api_key()`, `_probe_http_llm_endpoint()` (validates JSON `/v1/models` & `/api/tags`, rejects HTML web servers), `_discover_lan_arp_hosts()`, `auto_discover_local_and_lan_llm_servers()` (parallel localhost + LAN ARP neighbor scan), and updated `discover_active_llm_servers()` to merge active Software Tab local servers, active registered LAN/Cloud servers, auto-discovered localhost/LAN servers, and the SQLite `cloud_llm_providers` catalog.
- `C:\Development\IDE_Tools\bin\dev_hub.py` — Added `Scan LAN` toolbar button on LLMs tab, appended `Custom` to all `Name:` dropdowns, auto-populated saved DPAPI credentials when selecting a registered server, kept `API Key` blank and focused when selecting an unregistered Cloud provider preset, cleared fields on `Custom`, and added `self._vault_path` test-isolation hook.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`, `Projects\AI DevOps Agent\Specifications.md`, `Projects\AI DevOps Agent\Testing.md` — Added `SPEC-24` and `TEST-25`.

## 4. Verification Results
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all` -> **25/25 PASS (0 failed)**
- `& 'C:\Development\IDE_Tools\Thonny\python.exe' 'C:\Development\IDE_Tools\bin\test_dev_hub.py' --tier all --offline-only` -> **25/25 PASS (0 failed)**
