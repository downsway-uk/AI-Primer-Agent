# Task: Standardize `<Enter>` to Send and `<Shift>+<Enter>` for Newline in Cline UI & Chat UI

## 1. Goal / Symptom
Replace `<Enter>` inserting a newline with `<Shift>+<Enter>` inserting a newline in both the Cline UI and Chat UI while typing an instruction. Plain `<Enter>` and the `Send` button must both submit the instruction to the LLM per standard Cline functionality, with no other functionality changes.

## 2. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_embedded_cline.py`:
  - Updated `decide_embedded_key_action()` so plain `VK_RETURN` always passes through untouched to Cline (sending the instruction or confirming prompts) and `<Shift>+<Enter>` (`shift=True`, `not ctrl`, `not alt`, while `in_instruction_composer=True`) inserts a newline (`WM_CHAR 0x0A`).
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_chat_ui.py`:
  - Bound `<Return>` and `<KP_Enter>` on `input_box._textbox` to `_on_return_key()` (sends via `send_message()` and returns `"break"` on plain Enter; returns `None` to insert newline on Shift+Enter), bound `<Shift-Return>` / `<Shift-KP_Enter>` to newline passthrough, and updated `_default_hint`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Bound `<Return>` / `<KP_Enter>` on `chat_in` to `_on_chat_in_return()` (plain Enter sends, Shift+Enter inserts newline) and updated Cline footer hint & `Send ➤` hover tooltip to `"Enter / Send ➤: submit · Shift+Enter: new line"`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Updated `TEST-11` key-routing and Chat UI assertions and living docs.

## 3. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
