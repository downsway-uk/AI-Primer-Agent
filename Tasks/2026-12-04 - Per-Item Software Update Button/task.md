# Task: Per-Item Inline Update Button on Software Tab

## 1. Goal / Symptom
Provide a small inline **`Update`** button next to each individual software item on `System Administration -> Software` whenever a newer version is available, so users can upgrade a single component on demand without updating everything at once.

## 2. Findings / Root Cause
- Previously, update notifications only appeared in the top `Update All` banner and the item's blue `[Update: current->latest]` status label; individual rows only had an `Install` button (shown when missing).

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Added `self._update_btns` and `self._update_btn_widgets` dictionaries.
  - Added a compact DPI-scaled horizontal **`Update`** button (`54x22` px, pure greyscale matching `Install` / `Start` / `Stop` / `Models`) on every Software item row inside `_rebuild_software_grid()`, wired to `self._install_items([item], is_update=True)`.
  - Updated `_apply_updates()` and `_refresh_setup_status()` to show the per-item **`Update`** button (and set its version-specific hover tip) **only** when the component is installed and `has_update == True`, hiding it otherwise.
  - Updated `_sync_software_install_btn()` to disable per-item `Update` buttons while `_setup_busy` is active and re-enable cleanly once idle.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Allowed horizontal `"Update"` buttons on Tab 2 in `TEST-11`.
  - Added visibility & version-tooltip toggle assertions for per-item `Update` buttons in `TEST-24`.

## 4. Verification Results
- `Thonny\python.exe bin\test_dev_hub.py --tier unit --offline-only`: **4/4 PASS**
- `Thonny\python.exe bin\test_dev_hub.py --tier integration --offline-only`: **26/26 PASS**
- `Thonny\python.exe bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS** (`TEST-06` skipped offline)
- **Total:** **`35/35 PASS (0 failed)`**
