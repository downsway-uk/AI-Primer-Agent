# Task: Two-Edition Split — Ai Agent Assistant (Lite) & Ai Agent Assistant Pro

- **Date:** 2026-12-05
- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools\Projects\Ai Agent Assistant`)
- **Platform:** Python
- **Status:** Completed

## 1. Goal
Generate two separate editions:
1. **`Ai Agent Assistant`** (**Lite**): Minimal single-tab `Console` app connecting User, bundled Cline / Direct Chat, single LLM, and single Target across all 7 Platforms/Templates & Skills, with Web Search ON/OFF and ZERO SQLite database, Multi-User, Multi-LLM, Multi-Target, Projects/Tasks/Testing, or System Admin overhead.
2. **`Ai Agent Assistant Pro`** (**Pro**): Full 3-tab SMB/Team suite with SQLite DB, Multi-LLM Auto-Router, Multi-Target/Services, Projects/Tasks/Playbooks/Testing, System Admin, and Multi-User RBAC.

## 2. Changes Made
- `C:\Development\IDE_Tools\bin\ai_agent_lite.py` (new): Clean zero-DB single-tab Lite application (`AiAgentLiteApp`, inline LLM/Target/Quick Setup Wizard panels, Embedded Cline + Direct Chat, DPAPI API key storage, `Data\lite_config.json`, `--smoke-test`).
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Updated Pro window title to `Ai Agent Assistant Pro - Console, Projects, Tasks & Testing, System Admin`.
- `C:\Development\IDE_Tools\Ai_Agent_Assistant_Pro.bat` (new): Root Pro launcher.
- `C:\Development\IDE_Tools\build_exe.ps1` & `build_full_bundle.ps1`: Added `-Edition Both|Lite|Pro` (default `Both`), compiling and smoke-testing both standalone EXEs (`Releases\Ai_Agent_Assistant.exe` & `Releases\Ai_Agent_Assistant_Pro.exe`) and packaging both paired setups (`Releases\Ai_Agent_Assistant_Setup.exe` [zero DB] & `Releases\Ai_Agent_Assistant_Pro_Setup.exe` [clean empty `Data\hub.db`]).
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`, `Specifications.md`, `Testing.md`: Added `SPEC-40` & `TEST-40`.

## 3. Verification Results
- `TEST-40`, `ai_agent_lite.py --smoke-test`, PowerShell 5.1 AST/ASCII checks, and fresh `Releases\` builds verified below.
