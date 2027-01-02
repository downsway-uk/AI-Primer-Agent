# Task: Console Toolbar — Remove Show Agent, Reorder New/Open Project & Center Vertically

## 1. Goal / Symptom
Adjust the `Console` tab Row 2 action toolbar:
1. Remove the `Show Agent` button.
2. Place `New Project` to the left of `Open Project`.
3. Vertically center the toolbar button group (and row controls) within their pane instead of top-aligning.

## 2. Changes Made
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Removed `Show\nAgent` from `console_toolbar_btns` (guarded `_update_snap_btn_label` cleanly).
  - Reordered buttons to: `New Project`, `Open Project`, `Close Project`, `New Task`, `Playbook`, `Clear History`.
  - Changed `top.pack(fill="both", expand=True)`, packed `self.console_right_btns` with `side="right", anchor="center"`, each button wrapper with `anchor="center"`, and `left_ctrl` with `anchor="center"`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Updated `TEST-11` to verify the exact new 6-button order, removal of `show_agent_btn`, and `anchor="center"` vertical alignment.
  - Updated `TEST-29` to assert `show_agent_btn` remains removed while verifying `Direct Chat` / `Cline` view switching.

## 3. Verification Results
- `bin\test_dev_hub.py --tier unit --offline-only`: **4/4 PASS**
- `bin\test_dev_hub.py --tier integration --offline-only`: **27/27 PASS**
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS** (`TEST-06` skipped offline)
- **Total:** **`36/36 PASS (0 failed)`**
