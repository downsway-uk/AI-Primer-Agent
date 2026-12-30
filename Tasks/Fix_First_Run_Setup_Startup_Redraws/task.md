# Task: Fix First-Run Setup Form Multiple Startup Control Redraws

## 1. Goal / Symptom
When the First-Run Setup form (`SetupWizardApp`) first appeared on screen, its controls visibly redrew / flickered multiple times in rapid succession.

## 2. Root Cause
- `SetupWizardApp.__init__` in `bin\hub_setup_ui.py` only called `self.withdraw()` when `start_hidden=True`, leaving the live window visible during construction.
- `_apply_fit_minsize()` then ran a 4×4 (16-iteration) nested loop switching `project_type_var` and `llm_mode_var`, calling `pack_forget()`/`pack()`, `_sync_step_gating()` (which recursively toggled widget states and rescanned disk 16 times), and `self.update_idletasks()` on every iteration — visibly repainting the controls 16+ times after the window appeared, and even side-effect-checking `portable_llm`.
- `__init__` also invoked redundant duplicate `_refresh_installed_states()`, `_sync_step3_ui()`, and `_sync_step_gating()` calls already performed inside `apply_project_type()`.

## 3. Changes Made
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\hub_setup_ui.py`:
  - Kept `SetupWizardApp` unconditionally hidden (`withdraw()` + `-alpha 0.0`) throughout `__init__` and revealed the finished, centered frame atomically once (`deiconify()` + `update()` + `-alpha 1.0`) when `not self._start_hidden`.
  - Added `self._measuring_layout` guard around `_apply_fit_minsize()` (skipping `_sync_step_gating()` and checkbox mutations while measuring), flattened the measurement from 16 to 7 independent passes, and avoided unnecessary `pack_forget()`/`pack()` on already-mounted frames in `_sync_step3_ui()` and `_sync_llm_mode_ui()`.
  - Removed redundant duplicate initialization calls in `__init__`.
- `c:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py` (`TEST-15`):
  - Added regression assertions confirming `_measuring_layout` resets cleanly and `_apply_fit_minsize()` does not side-effect-check `portable_llm`.

## 4. Verification Results
- `Scripts\build_exe.ps1` (15/15 Core Suite PASS + 66-test Regression Pack 0F + frozen `--smoke-test` & `--setup --smoke-test`) and `Scripts\sync_to_github.ps1` (0 secrets, 0 files >50 MB).
