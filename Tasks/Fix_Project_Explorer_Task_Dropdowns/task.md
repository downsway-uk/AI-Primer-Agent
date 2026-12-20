# Task: Fix Project Explorer Task Form Dropdowns Reverting Selections

- **Date:** 2026-12-19
- **Status:** Completed

## 1. Goal / Symptom
Dropdown menus on the **Project Explorer** `Task / Error / Enhancement Details` form (e.g., changing Task `Status`, `Priority`, `Item Type`, `Application Area`, `UI Element`) appeared to reject user selections and immediately snapped back to their previous values.

## 2. Findings / Root Cause
1. Every Task form `StringVar` (`t_status_v`, `t_type_v`, `t_prio_v`, `t_area_v`, `t_elem_v`, `tt_v`, `tf_v`) triggered `_mark_dirty("task")` → `_update_gate_state()` → `refresh_hierarchy_tree()`.
2. `refresh_hierarchy_tree()` wiped and rebuilt `hierarchy_tree`, then called `select_node(cur_sel, load_form=False)`, which ran `hierarchy_tree.selection_set(node_id)`.
3. In Tk, `ttk.Treeview.selection_set()` queues `<<TreeviewSelect>>` asynchronously on idle; on the next event-loop tick `_on_tree_select()` fired and called `select_node(sel[0], load_form=True)` → `_load_task_record_into_form(t_rec)`, immediately reverting every unsaved dropdown selection back to the old saved record.
4. Additionally, `select_node()` unconditionally called `card.pack_forget()` / `card.pack()` even when the same card was already visible, and `_set_subtree_enabled()` unconditionally re-configured widget `state` even when unchanged.

## 3. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_console_setup_ui.py`:
  - Added `_suppress_tree_select`, `_ignore_tree_select_iid`, and `_visible_card_key` guards.
  - Wrapped tree node rebuild inside `refresh_hierarchy_tree()` with `_suppress_tree_select = True` (`_populate_hierarchy_tree_nodes()`).
  - Recorded `_ignore_tree_select_iid` before programmatic `selection_set()` / `selection_remove()` in `select_node()` and prevented `_on_tree_select()` from reloading the already-active task node.
  - Avoided unpacking/repacking an already-visible detail card (`_visible_card_key != card_key`) and skipped redundant `configure(state=...)` calls in `_set_subtree_enabled()`.
  - Cleared `t_elem_v` cleanly in `_sync_task_ui_elements_for_area()` when `Application Area` is cleared.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py` (`TEST-13`): Added live Tk `app.update()` regression test verifying all Task dropdown selections persist, save via `_verify_save_task()`, and reload after switching tree nodes.
- `C:\Development\AI\AI Agents\AI Primer Agent\Testing.md`: Updated latest verification run.

## 4. Verification Results
- Standalone Tkinter reproduction: `BEFORE: Open Medium Task` → `AFTER_IDLE: In Progress High Error Report` (`REPRO_FIXED_OK`).
- Full Pre-Release Test Gate (`Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`): **15/15 PASSED (0 failed)**; `TEST-14` 66-test silent Regression Pack: **53P/12NS/1NA/0F**.
