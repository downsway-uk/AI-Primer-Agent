# Task: Console Cancel/Clear Button, Monochrome Greyscale & Button Availability (SPEC-27)

- **Date:** 2026-12-01
- **Project:** AI DevOps Agent
- **Status:** Completed
- **BRAG:** Green

## 1. Goal / Symptom
1. Enhance the Console `Activity` panel `Stop` button into a dual-purpose **`Cancel`** / **`Clear`** button (never caption `Stop`): cancels processing when busy, clears both `Response` and `Send` panels when idle and non-empty, and disables when idle and both panels are empty.
2. Refine the monochrome palette with subtle greyscale shades for clean visual hierarchy, remove ALL BRAG backgrounds from panels/panes/tabs/headers/buttons, and keep all text strictly black except explicit status words (`Green`, `Amber`, `Red`, `Completed` in blue) and status dots.
3. Ensure buttons across all tabs are disabled whenever their functionality is unavailable and enabled whenever available.

## 2. Findings / Root Cause
- `Stop` button previously had no idle Clear mode and used caption `Stop`.
- Several panes/tabs/buttons (`Console` tab, `ctx_hdr`, `Send`, LLM toggle buttons, `EntityPropertiesDialog` lock banner) still painted BRAG background fills, and `pm_tree` tinted entire Project/Task rows instead of keeping non-status columns black.
- Several action buttons (`Show Agent` under Direct Chat, `Open in Console` / `History` / filter `Clear` on Projects & Tasks, Router `Save` on LLMs, `Disconnect` on disconnected Computers, `Install / Update` on Software with zero checked items, `Edit`/`Delete`/filter `Clear` on Database Admin, `Clear Logs` on System Admin, `Draft from Rec`/`Clear Recs`/`Export Report` on Test Admin) remained enabled when their actions had nothing to operate on.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - Added layered greyscale constants (`UI_BG`, `UI_CARD_BG`, `UI_HDR_BG`, `UI_BAR_BG`, `UI_TAB_BAR`, `UI_TAB_ACT`, `UI_TAB_IDLE`, `UI_SASH_BG`, `BTN_EN_BG`, `BTN_EN_ACT`, `BTN_DIS_BG`, `BTN_DIS_FG`) and `status_word_fg()`.
  - Implemented `_sync_cancel_clear_btn()` and `_on_cancel_or_clear()` for the Console Activity dual `Cancel`/`Clear` button.
  - Removed all BRAG panel/tab/header/button backgrounds; kept `pm_tree` row text strictly black on zebra white/light-grey rows with crisp 10x10 BRAG dot icons + Details `Status`/`BRAG` badges.
  - Enforced button availability across Console, Projects & Tasks, LLMs, Computers, Software, and System Admin.
- `C:\Development\IDE_Tools\bin\hub_db_admin_ui.py` & `C:\Development\IDE_Tools\bin\hub_test_admin_ui.py`:
  - Applied monochrome greyscale tabs/sashes/banners and strict black non-status text; synced `Add`/`Edit`/`Delete`/filter `Clear` and `Draft from Rec`/`Clear Recs`/`Export Report` button states.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`:
  - Added `TEST-29` (`SPEC-27`) and updated theme assertions cleanly.

## 4. Verification Results
- `bin\test_dev_hub.py --tier all --offline-only`: **29/29 PASS (0 failed, exit 0)**.
- `bin\test_dev_hub.py --tier all`: **29/29 PASS (0 failed, exit 0)** (including live chat across all 3 LLM servers in `TEST-28`).
