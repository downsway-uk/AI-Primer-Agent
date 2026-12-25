# Task: First Setup Blue Progress Bar & Console `+ Add LLM` (Max 3) with Auto-Sized Panel Height

## 1. Goal / Symptom
1. On the First Setup form (`SetupWizardApp`), change the colour of the moving part of the progress bar to blue.
2. On the Cline UI (`Active Project` panel), add a button for adding a new LLM Server / Model.
3. Enforce a maximum of 3 LLM Servers / Models listed at one time.
4. Automatically size the vertical height of the panel listing the LLM Servers / Models according to how many are being displayed (1, 2, or 3).

## 2. Findings / Root Cause
- `bin\hub_setup_ui.py` created `ttk.Progressbar` with the default `clam` style (grey moving indicator).
- `bin\dev_hub.py` had no `+ Add LLM` action in the Console `Active Project` header bar; `_change_console_llm_slot()` also returned early if a slot did not already exist in `self._llm_slots` (which occurs after First-Run Setup when only LLM 1 exists) and passed an invalid `scan_lan=False` kwarg to `discover_active_llm_servers()`.
- `_autosize_ctx_box()` enforced a 3-row floor (`min_btn_h = chrome_h + self._px(72)`), hardcoded `ctx_canvas` height at `self._px(84)`, and was only invoked once during startup instead of whenever LLM rows were added, removed, or toggled.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_setup_ui.py`:
  - Added `PROGRESS_BAR_STYLE = "Blue.Horizontal.TProgressbar"`, `PROGRESS_BAR_BLUE = "#2563eb"`, and `_configure_blue_progressbar_style()`, applied to `SetupWizardApp.progress` and `LocalLLMModelPickerFrame.progress`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_db.py` & `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_backend.py`:
  - Added and exported `delete_llm_slot(slot, db_path=...)` so removed Console LLM slots stay removed cleanly across restarts.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\dev_hub.py`:
  - Added `MAX_LISTED_LLMS = 3`, `_add_llm_btn` (`"+ Add LLM"`) in `ctx_hdr_r`, `_get_listed_llm_slots()`, `_next_available_llm_slot()`, `_sync_add_llm_button()`, and `_add_console_llm_slot()`.
  - Extended `_change_console_llm_slot(..., is_new=False)` to create new LLM slots cleanly, validate model presence and the 3-slot cap, and pass valid kwargs to `discover_active_llm_servers()`.
  - Updated `_remove_console_llm_slot()` to delete the removed slot cleanly and re-sync the list, `+ Add LLM` button state, and panel height.
  - Refactored `_autosize_ctx_box()` to size `ctx_canvas` and `ctx_box` precisely to the displayed row count (1..3 LLMs or Tasks) and invoked it on every strip rebuild and expand.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`:
  - Added automated assertions in `TEST-11` (`+ Add LLM` add/remove/max-3 cap/mode visibility + strict monotonic vertical height scaling for 1/2/3 LLMs) and `TEST-15` (blue progress bar style & fill check).
- `c:\Development\AI\AI Agents\AI Primer Agent\Specifications.md`, `Testing.md`, `Project.md`:
  - Added `SPEC-64` and recorded verification results.

## 4. Verification Results
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 passed (0 failed)**; 66-test silent Regression Pack **61P/5NS/0NA/0F**.
- `Scripts\build_exe.ps1`: Verified clean standalone `AI_Primer_Agent.exe` rebuild and frozen `--smoke-test` + `--setup --smoke-test`.
