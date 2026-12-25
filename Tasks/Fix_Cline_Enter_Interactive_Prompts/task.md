# Task: Fix Cline Enter Key Override on Interactive Confirmation & Question Prompts

## 1. Goal / Symptom
When Embedded Cline asks the user to confirm or answer an interactive prompt by pressing Enter (for example, the folder trust prompt `* Do you trust the files in this folder?` / `> Yes, I trust this folder` / `↑/↓ to navigate • Enter: confirm`, tool approvals, or option pickers), pressing the Enter key was intercepted by `WH_KEYBOARD_LL` and converted into a newline (`0x0A`) instead of confirming the prompt. Plain Enter must only be converted to a newline while the user is typing an instruction in Cline's main composer.

## 2. Findings / Root Cause
- `bin\hub_embedded_cline.py` (`decide_embedded_key_action` and `_install_clipboard_key_hook`) converted every plain `VK_RETURN` keypress to `WM_CHAR 0x0A` unconditionally whenever `self._enter_inserts_newline` was `True`, without checking whether Cline's terminal viewport was actually showing the main instruction composer or an interactive confirmation/question prompt.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_embedded_cline.py`:
  - Added pure screen-state classifiers `is_cline_awaiting_enter_response()` and `is_cline_in_instruction_composer()` enforcing a strict positive composer check (`Plan ... Act (Tab)` / `Auto-approve all ... (Shift+Tab)` + composer divider/`❯`) combined with an interactive-prompt guard (`Enter: confirm`, `Enter to confirm/select/save/continue/...`, `↑/↓ to navigate`, `Esc to cancel/go back`, `Press Enter`, folder trust, `[Y/n]`), while ignoring older chat text scrolled above the composer box divider.
  - Added module-level `_CONSOLE_ATTACH_LOCK` across all `AttachConsole`/`FreeConsole` calls and a fast `<1 ms` visible-viewport tail reader `capture_console_visible_tail()` with cached console client PID.
  - Added a background composer-state poller (`_start_composer_state_poller` / `_stop_composer_state_poller`) updating `self._cline_in_instruction_composer` (defaulting safely to `False` on startup).
  - Updated `decide_embedded_key_action(..., in_instruction_composer=True)` and `_install_clipboard_key_hook()` with paired `swallowed_enter_down` tracking so `VK_RETURN` passes straight through untouched whenever Cline is awaiting an Enter response.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`:
  - Added unit and live `cline.exe` assertions in `TEST-11` covering the exact folder-trust prompt, tool approvals, `ask_question`, update prompts, normal Plan/Act composer (with earlier chat text above the divider), and `capture_console_visible_tail()`.
- `c:\Development\AI\AI Agents\AI Primer Agent\Specifications.md`, `Testing.md`:
  - Documented the context-aware Enter handling under `SPEC-64` and recorded verification.

## 4. Verification Results
- `Scripts\build_exe.ps1` (runs `bin\test_dev_hub.py --offline-only` 15/15 PASS + frozen `--smoke-test` and `--setup --smoke-test`) & `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
