# Task: Projects Concept and RAG Console Captions

- **Topic:** Python
- **Updated:** 2026-11-29T10:19:22

## Task Transcript

### Agent

# 2026-11-29 — Projects Concept, Multi-Folder Panel & RAG Console Captions

## 1. Goal
Supersede loose local folders and standalone `New Session` chats with a first-class **Projects** workflow in the Unified Dev & SysOps Hub (`C:\Development\IDE_Tools\dev_hub.py`):
- Replace `New Session` on the Console tab with **`Open Project`** and **`New Project`** square buttons.
- When creating a **New Project**, (i) open a folder browse dialog to capture the Project folder location, then (ii) prompt for the **Project Topic** and scaffold topic-appropriate `Project.md` (Context Restoration Prompt, Active Folders, Active Targets, Specifications), `.clinerules`, and `.clineignore`, keeping them continuously updated as information/folders/targets change.
- Support multiple active folders in the `Active Folders & Computers` panel with the **Project Folder always first** and compact inline **`Browse`** (and **`Remove`**) buttons.
- Synchronize the background color of the Console tab caption and `Active Folders & Computers` caption bar with the aggregate **RAG** status (`Red > Amber > Green`) of indicators in `Active Folders & Computers`.

## 2. Design & Findings
- Separating Hub-managed fenced sections (`<!-- HUB:META:START/END -->`, `<!-- HUB:FOLDERS:START/END -->`, `<!-- HUB:TARGETS:START/END -->`) from user/AI-maintained prose (`## Context Restoration Prompt`, `## Specifications`) lets the Hub automatically sync folders, targets, topic, and WordPress stack changes into `Project.md` without overwriting user or AI edits.
- Subclassing `ColoredTabs` as `DynamicColoredTabs` in `dev_hub.py` enables live RAG caption color updates without modifying standalone `SysOps\sysops_hub.py`.
- Zero passwords, API keys, or DPAPI files are stored in `Project.md`; remote targets load into `Computers` slots as `Not Logged In` (Amber) until connected.

## 3. Changes Made
- **Created `C:\Development\IDE_Tools\hub_bin\hub_projects.py`:** Topic templates (`SysOps`, `WordPress & Websites`, `Python`, `Excel VBA`, `C# / VB.NET`), non-destructive `create_project()` (including legacy `Specifications.md` import), prose-preserving `sync_project_md()`, `load_project()` parser, `normalize_folders()`, and `%LOCALAPPDATA%\DevHub\state.json` last-project persistence.
- **Updated `C:\Development\IDE_Tools\hub_bin\hub_backend.py`:** Re-exported project helpers and extended `build_session_context()` with Project Name, `Project.md` maintenance directive, primary Project Folder, and additional Active Folders.
- **Updated `C:\Development\IDE_Tools\dev_hub.py`:**
  - Added `RAG_COLORS`, `DynamicColoredTabs`, and `ProjectTopicDialog`.
  - Updated Console toolbar to 4 square buttons (`Switch LLM`, `Snap <Agent> UI`, `Open Project`, `New Project`).
  - Upgraded Pane 1 to `Active Folders & Computers` with RAG caption bar (`self.ctx_hdr`), scrollable multi-folder list (Project Folder strictly first), inline `Browse` / `Remove` buttons, and square `Check Targets` / `Add Folder` buttons.
  - Wired automatic `Project.md` sync on folder, target, topic, and WordPress stack updates, plus automatic Console tab & Pane 1 RAG color updates.
- **Updated Contracts & Tests:** `C:\Development\IDE_Tools\Specifications.md` (`SPEC-01`, `SPEC-13`), `C:\Development\IDE_Tools\Testing.md` (`TEST-01`, `TEST-11`, `TEST-13`), `C:\Development\IDE_Tools\README.md`, and `C:\Development\IDE_Tools\hub_bin\test_dev_hub.py`.

## 4. Follow-Up Enhancements Completed (Same Session)
- **Floating `Show Agent` (`dev_hub.py`, `hub_bin/hub_backend.py`):** Replaced `Snap <Agent> UI` with **`Show Agent`**, opening the active Agent UI in a free-floating window (`open_native_ui`) with no forced snapping or coupled resizing.
- **Project Tasks (`hub_bin/hub_projects.py`, `dev_hub.py`):** Auto-created `<Project Folder>\Tasks\` during project creation, added `create_task()`, `save_task()`, `list_tasks()`, and `load_task()` (`task.md` + `task.json`), added an inline `Task:` row with **`New`**, **`Load`**, and **`Save`** buttons inside `Active Folders & Computers`, enabled auto-save after completed agent turns, and retired the term "Chat" in favor of "Tasks".
- **Untruncated Target Computer Host Names (`SysOps/bin/sysops_backend.py`, `dev_hub.py`):** Removed the 10-character length cap in `sanitize_alias()` and `generate_alias()`, and relabeled `Short Name (<=10):` to **`Target Name:`** in `ComputerSlotFrame`.
- **Isolated Relay Testing (`hub_bin/gemini_relay.py`, `dev_hub.py`, `hub_bin/test_dev_hub.py`):** Fixed the `ECONNREFUSED 127.0.0.1:<port>` race condition by running `TEST-06` in an isolated `--data-dir`, skipping live relay mutations during hidden test runs, and reusing any already-live loopback relay in `ensure_gemini_relay()`.
- **Hub Project Files, 8 Converted Tasks, Dynamic Task `Load`/`ReLoad`/`Save`, Clean Cancel & DPAPI Credential Vault:**
  - Created `C:\Development\IDE_Tools\Project.md` for this Hub project, updated `.clinerules` and `.clineignore`, and converted all 8 subfolders under `C:\Development\IDE_Tools\Tasks\` to compatible `task.md` + `task.json` files (redacting personal usernames and sample test passwords).
  - Placed square **`New Task`** button next to **`Check Targets`** and **`Add Folder`**, moved **Tasks** beneath **Targets** (one row per Task), and implemented the exact activity-driven **`Load` / `ReLoad` + `Save`** state machine (dirty tracking, discard warning + Cancel on `ReLoad`, disabled when busy or clean).
  - Enforced clean **`Cancel`** handling across all modal dialogs (`ProjectTopicDialog`, `LlmSwitchDialog`, `<Escape>`, `WM_DELETE_WINDOW`), file pickers, and dirty-Task guards (`askyesnocancel`).
  - Added per-user Windows DPAPI confidential credential vault (`C:\Development\IDE_Tools\hub_bin\hub_vault.py` -> `%LOCALAPPDATA%\DevHub\vault.dpapi`), removed plaintext usernames from `Project.md`, added secret redaction on Task saves, removed plaintext `.bak` copies of `secrets.json`/`providers.json`, and tightened user-only ACLs.

## 5. Verification Results
- **Full Pre-Release Suite (`hub_bin\test_dev_hub.py`):** **14/14 PASS (0 failed, exit 0)** — including isolated `--data-dir` live `gemini-4-neon` relay (`TEST-06`), floating `Show Agent` (`TEST-09`), untruncated `Target Name:` (`TEST-10`), 48 zero-clipping GUI button geometry/shape checks (`TEST-11`), Tasks under Targets + `Load`/`ReLoad`/`Save` + Cancel + RAG captions (`TEST-13`), and DPAPI vault + zero-user `Project.md` + secret redaction + 8 converted Hub Tasks (`TEST-14`).
- **Offline Clean-Machine Mode (`hub_bin\test_dev_hub.py --offline-only`):** **14/14 PASS (`TEST-06` cleanly skipped, 0 failed, exit 0)**.
