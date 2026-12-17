# Task: Sort Software Tab Alphabetically

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
List software components in alphabetical order on the **Software** tab of the AI DevOps Agent Hub.

## 2. Findings / Root Cause
- `C:\Development\IDE_Tools\bin\dev_hub.py` (`_rebuild_software_grid`) rendered each category pane (`Core Components`, `Mandatory Tools & AI`) in raw `hub_installer.CATALOG` definition order without sorting (`[x for x in items if x["cat"] == cat]`).
- `C:\Development\IDE_Tools\bin\hub_installer.py` defined `Core Components` as `Python 3`, `Node.js LTS`, `Git / Git Bash`, `OpenSSH Client (ssh/scp)` and `Mandatory Tools & AI` as `Portable LLM + DDG Search...`, `Thonny`, `XAMPP...`, `Cline CLI (npm)`.
- Sorting each category alphabetically while keeping `Core Components` ahead of `Mandatory Tools & AI` preserves prerequisite install order for `Install All` (`Node.js LTS` and `Python 3` remain installed before `Cline CLI` and `Portable LLM`).

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_installer.py` — Ordered `CATALOG` entries alphabetically (case-insensitive by `name`) within both `Core Components` (`Git / Git Bash`, `Node.js LTS`, `OpenSSH Client (ssh/scp)`, `Python 3`) and `Mandatory Tools & AI` (`Cline CLI (npm)`, `Portable LLM + DDG Search (llama-server :8088, Portable Only)`, `Thonny`, `XAMPP (Apache / PHP / MariaDB)`).
- `C:\Development\IDE_Tools\bin\dev_hub.py` — Updated `_rebuild_software_grid()` to sort `cat_items` alphabetically (`key=lambda x: x["name"].lower()`) so future catalog additions also render in alphabetical order automatically.
- `C:\Development\IDE_Tools\bin\hub_testing.py` — Added alphabetical ordering assertion per category in `_verify_sw_catalog_and_retirement()`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` — Added live Software Tab GUI assertions in `TEST-24` verifying that rendered labels inside each `app.soft_grid` category pane appear in strict alphabetical order.
- `C:\Development\IDE_Tools\Projects\AI DevOps Agent\Project.md`, `Specifications.md`, `Testing.md` — Updated `SPEC-32`, `REQ-011`, `TEST-24`, and latest verification run details.

## 4. Verification Results
- `bin\test_dev_hub.py --tier unit`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration`: **24/24 PASS (0 failed)** (including updated `TEST-24` & `TC-REG-002`)
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)**
