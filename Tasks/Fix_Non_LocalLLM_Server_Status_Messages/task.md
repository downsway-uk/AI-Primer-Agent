# Task: Fix Cosmetic Status Messages Assuming Local Server Is Always 'LocalLLM'

## 1. Goal / Symptom
Application status messages (context-ready progress badge, offline readiness hints, Auto-Router unavailability messages, and toggle tooltips) assumed any local LLM server was the bundled managed `LocalLLM`, even when another local server such as LM Studio (`:1234`) or Strata was configured and running.

## 2. Findings / Root Cause
1. `bin\hub_portable_llm.py::is_portable_llm_slot()` matched the generic substring `"local llm"` before checking the port, causing external servers named `"Local LLM (:1234)"` (created by First-Run Setup for LM Studio) to be misclassified as managed `LocalLLM`.
2. `bin\dev_hub.py` (`_update_thinking_progress` `phase == "warm_ready"`, `_evaluate_llm_readiness`, `_update_llm_choice_caption`, `_update_send_state`) and `bin\hub_auto_router.py` (`build_failover_ladder`, `prewarm_local_context`, unavailability/context-overflow hints) hardcoded `"LocalLLM"` instead of reading the configured slot's actual server name.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_portable_llm.py`: Tightened `is_portable_llm_slot()` to exclude external server markers (`lm studio`, `strata`, `ollama`, `jan`, `vllm`, etc.) and reject localhost URLs on non-LocalLLM ports (e.g., `:1234`, `:11434`, `:1337`).
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_setup_ui.py`: Preserved detected server names / known localhost port labels (`LM Studio (:1234)`, `Ollama (:11434)`, `Jan (:1337)`) in `build_llm1_config()`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Added `_slot_display_server_name()` and `_offline_llm_action_hint()` and updated `warm_ready`, `_evaluate_llm_readiness`, `_update_llm_choice_caption`, and `_update_send_state` to display the actual configured server name.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py`: Added `_describe_primary_server_hint()`, included `"server"` in `warming`/`warm_ready` progress events, and replaced hardcoded `"LocalLLM"` strings with the actual server name.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`: Added regression tests for LM Studio / Strata / `Local LLM (:1234)` and updated docs.

## 4. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
