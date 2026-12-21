# Task: Chat UI Toggle Between Cline and Simple Python Chat UI

## 1) Goal / Symptom
Enhance the `Chat UI` buttons on Active Project LLM rows so they toggle directly between Embedded **Cline** and a lightweight, fast, streaming Python **Chat UI** (conversation history, `/clear`, `/exit`, live streaming tokens) connected to the clicked LLM server.

## 2) Findings / Root Cause
Previously, `Chat UI ↗` pills only appeared on LLM servers exposing a browser Web UI URL (`resolve_llm_chat_url()`) and launched an external browser window, leaving API-only servers (e.g. LM Studio `:1234`, Ollama, custom OpenAI endpoints) without an in-app lightweight chat toggle.

## 3) Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`: Added `_read_openai_sse_stream()` and `stream_simple_chat_turn()` (pure-stdlib OpenAI SSE token-by-token streaming + Gemini support, `temperature=0.7`, cold-load `480s` timeout awareness, cancellation, and `Show Thinking` filtering).
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_chat_ui.py`: Created `NativeChatUIFrame` using `customtkinter` (`CTkFrame`, `CTkScrollableFrame`, `CTkTextbox`, `CTkButton`, `CTkLabel`) — zero Microsoft Edge, zero subprocesses, rounded dark Cline-matched cards, live token streaming, collapsible Thinking panel, fenced Markdown code blocks with 1-click Copy buttons, optional `Web UI ↗` button, and decoupled `Enter` / `Send` / `Stop` / `/clear` / `/exit` handling.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`: Mounted `chat_ui_panel` directly inside the Console pane; every enabled, online LLM row displays a `Chat UI` ↔ `Cline UI` toggle pill that swaps instantaneously while keeping Cline alive in the background.
- `C:\Development\AI\AI Agents\AI Primer Agent\Scripts\build_exe.ps1`: Added `hub_chat_ui`, `customtkinter`, and `--collect-data customtkinter`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`: Updated `TEST-11` with end-to-end tests covering `Chat UI` ↔ `Cline UI` toggling, typing into `input_box`, pressing `Send` and `Enter`, live SSE streaming + collapsible Thinking + Markdown code block rendering, `/clear`, and `/exit`.
- `C:\Development\AI\AI Agents\AI Primer Agent\Specifications.md` (`SPEC-58`), `Testing.md`, and `Projects\AI Primer Agent\` mirrors.

## 4) Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)**; `TEST-14` silent Regression Pack `56P/10NS/0NA/0F`.
- `Scripts\build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` with `SMOKE_OK` and `SETUP_SMOKE_OK`.
- `Scripts\sync_to_github.ps1`: Clean sync to `C:\Development\GitHub\AI-Primer-Agent` (`Audit PASS`, 0 secrets, 0 files >50 MB).
