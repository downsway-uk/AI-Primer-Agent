# Task: LLM * Setup Form — LocalLLM Folder Row & Structured LLM Server Dropdown

## 1. Goal
1. On the `LLM * Setup` form and for `LocalLLM` server only, display and allow browsing the folder containing the `LocalLLM` server.
2. Upgrade the `LLM Server:` dropdown to allow the user to:
   - (i) deploy LocalLLM,
   - (ii) manually enter details for locally hosted (localhost and/or LAN) LLM servers,
   - (iii) select from a short curated sub-list of major Internet Hosted LLM Providers, and
   - (iv) manually enter Internet hosted LLM Provider credentials.

## 2. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_portable_llm.py`:
  - Added `set_local_llm_dir_override()` so browsing to a custom deployment target folder persists cleanly before `llama-server.exe` is installed.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added `LLM_SRV_OPT_DEPLOY_LOCAL`, `LLM_SRV_OPT_MANUAL_LOCAL_LAN`, `LLM_SRV_OPT_MAJOR_CLOUD`, `LLM_SRV_OPT_MANUAL_CLOUD`, and curated `MAJOR_INTERNET_LLM_PROVIDERS` (OpenAI, Anthropic (Claude), Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI (Grok)).
  - Upgraded `_change_console_llm_slot()` with a LocalLLM-only `LocalLLM Folder:` row (`Entry` + `Browse...` + `Deploy LocalLLM` button), contextual `Major Provider:` sub-list combobox, contextual `Server Name:` manual entry with auto Local/LAN tier detection, and DPAPI `API Key (Credentials):` handling.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added full automated assertions in `TEST-11` covering the LocalLLM-only folder browse row and all 4 structured dropdown modes.

## 3. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen smoke tests) and `Scripts\sync_to_github.ps1`.
