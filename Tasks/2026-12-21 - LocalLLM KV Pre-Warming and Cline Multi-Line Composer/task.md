# Task: LocalLLM KV-Cache Pre-Warming & VS-Code-Style Multi-Line Cline Composer

## 1. Goal / Symptom
1. **Eliminate first-turn LocalLLM cold-prefill wait:** Speculatively pre-warm `LocalLLM`'s KV cache in the background as soon as `LocalLLM` comes online or a Project/Task is opened, while aborting instantly if a real user prompt arrives.
2. **Make the Embedded Cline window much more user-friendly:** Provide a modern dark VS-Code/Chat-UI-style multi-line composer bar below Embedded Cline where `Enter` creates a new line (making multi-paragraph and bullet-list prompts effortless), `Ctrl+Enter` or a blue right-arrow `➤` Send button submits, and a `📎` Attach File button lets users attach/upload files cleanly into their prompt.

## 2. Findings / Root Cause
- `llama-server` LCP KV-cache matching requires byte-for-byte identical leading `(system_prompt, tools[])`, whereas Cline's `.messages.json` stores `system_prompt` and Anthropic-block `messages[]` but not `tools[]`. Persisting the redacted `(system, pruned_tools)` prefix per mode (`plan`/`act`) on Local turns allows future startups/Project opens to replay the exact prefix (`max_tokens: 1`, `cache_prompt: true`) and warm Slot 0 in the background.
- Embedded Cline (`conhost.exe` CLI) interprets raw `Enter` (and pasted `\n`) as immediate prompt submission, making multi-paragraph or bullet-list authoring awkward and offering no file picker.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_router_guards.py`: Added `save_kv_prefix_snapshot()`, `load_kv_prefix_snapshot()`, and `build_prewarm_openai_messages()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_auto_router.py`: Captured per-mode `(system, pruned_tools)` snapshots on Local turns; added strictly localhost-only `AutoRouterServer.prewarm_local_context()` (`max_tokens: 1`, `stream: False`, `cache_prompt: True`, live prefill progress) and `cancel_prewarm()` invoked at the top of `_handle_chat()` and `stop()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_chat_ui.py`: Added `ClineComposerBar` (dark GitHub/VS-Code aesthetic matching `NativeChatUIFrame`, multi-line `CTkTextbox` with `Enter = newline` and `Ctrl+Enter` / blue `➤` Send button, `📎` multi-file picker with removable pill chips, and `on_layout_change` callback to resnap the Win32 Cline overlay); updated `NativeChatUIFrame`'s send button to `Send ➤`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Mounted `self.cline_composer` beneath Embedded Cline (hidden in Chat UI / Project Explorer, cleanly destroyed on shutdown), added `_submit_from_cline_composer()` (writes multi-line prompts + attached file paths to `<Project/Task>\History\user_prompt_*.md` to preserve exact paragraph/list formatting without `conhost.exe` Enter splitting), added `_schedule_local_kv_prewarm()` wired to LocalLLM ready / Project open / Task switch, and added `Warming context...` / `Context ready (LocalLLM)` states to `_update_thinking_progress()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_llm_transport.py`, `bin\test_dev_hub.py`, `Testing.md`: Added `TRANSPORT-10` and `TEST-11` verification for `ClineComposerBar` and `warming`/`warm_ready` states.

## 4. Verification Results
- Verified via `Scripts\build_exe.ps1` (enforcing `bin\test_dev_hub.py --offline-only`, `bin\test_llm_transport.py` 10/10, `TK-CALLBACK-GATE` 0 errors, PyInstaller build of `AI_Primer_Agent.exe`, and frozen smoke tests).
