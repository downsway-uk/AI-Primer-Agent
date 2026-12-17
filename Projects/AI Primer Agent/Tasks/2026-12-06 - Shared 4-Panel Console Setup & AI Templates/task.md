# Task: Shared 4-Panel Console Setup, AI Templates & Project.md Open Workflow

- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools`)
- **Project Type:** Python
- **Workspace:** localhost (`127.0.0.1`, Windows 11)
- **Date:** 2026-12-06
- **Spec / Test:** `SPEC-42`, `REQ-017`, `ADR-009` / `TEST-11`, `TEST-40`

## Objective
Maintain and evolve the two-edition portable Ai Agent Assistant (Lite & Pro) desktop suite with shared 4-panel Console Setup, sequential pane locking & enabled/disabled shading, OS-aware & AI-generated templates, bundled Portable LLM auto-start (`:11438`), and `Project.md`-anchored `Open Project`.

## Acceptance Criteria
- `Thonny\python.exe bin\test_dev_hub.py --tier all --offline-only` passes 40/40 (0 failed).
- Both standalone EXEs (`Ai_Agent_Assistant.exe`, `Ai_Agent_Assistant_Pro.exe`) pass clean-folder smoke tests and are synced with paired offline Setup installers into `Releases\` and `C:\Development\IDE_Tools\`.
- Living contracts (`Project.md`, `Specifications.md`, `Testing.md`, `Tasks.md`, `README.md`) remain current.

## Latest Update (Console Toolbar Refinement, 4-State Red/Amber/Green LLM Switches & Side-by-Side Projects/Testing Layout)
- **Console Toolbar & `Open in Cline` (`bin\dev_hub.py`, `bin\ai_agent_lite.py`, `bin\hub_console_setup_ui.py`):**
  - Removed the visible **`Agent`** dropdown and **`Check Status`** button across Console tabs.
  - Merged `Open Project` and `Close Project` into a single toggle button (**`Close Project`** when a project is open, **`Open Project`** when closed).
  - Made all Console toolbar buttons the exact same uniform size sized comfortably for **`Open in Cline`** (`New Project`, `Open Project`/`Close Project`, `Open in Cline`/`Project Setup`, plus Cline-only `New Task`, `Clear History`, and `Hide Panel`/`Show Panel`).
  - Made **`Open in Cline`** always available whenever at least one LLM is online, and restricted **`New Task`**, **`Clear History`**, and **`Hide Panel`** to be visible ONLY when the Cline Console panel is visible (hidden while `Project Setup` is visible).
- **Accurate 4-State LLM Toggle Switches (`bin\hub_backend.py`, `bin\dev_hub.py`, `bin\ai_agent_lite.py`):**
  - Fixed live Console toggle switch updates after background LLM probing and distinguished all 4 states cleanly: **Red `Offline`** (server unreachable), **Amber `Offline`** (server online, model unavailable), **Green `Active`** (online & enabled), and **Grey `Off`** (online & disabled).
- **Side-by-Side Master-Detail Template in `Projects, Tasks & Testing` (`bin\hub_projects_ui.py`, `bin\hub_test_admin_ui.py`):**
  - Refactored **`By-Project Workspace`** to horizontal side-by-side layout matching Console `Project Setup` (left **`Project Structure`** tree with `[+ Project] [+ Workspace] [+ Service] [+ Folder] [+ Task] [+ Test] [Remove]` toolbar + right scrollable **`Selected Item Details`** / inline editor) and aligned **`Test Packs & Recordings`** to the same horizontal split (`Test Cases` + `Activity Recordings` left, `Test Run History & Report` right).
- **Verification:** `Thonny\python.exe bin\test_dev_hub.py --tier all --offline-only` **40/40 PASS (0 failed)** (including 170 button checks, Red/Amber/Green/Off LLM switch assertions, and 64-test silent regression pack); rebuilt and synced both standalone EXEs and paired Setup installers.
