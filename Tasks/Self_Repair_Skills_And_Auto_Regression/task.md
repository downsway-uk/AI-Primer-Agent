# Task: Self-Diagnosis, Permission-Gated Self-Repair & Auto-Regression Pack Expansion

## 1. Goal / Symptom
Equip `AI_Primer_Agent.exe` with both an open-standard Agent Skill and a portable MCP toolset so it can self-diagnose errors & `Issue` records, propose and (with System Administrator permission) implement remedial actions — including source code changes in editable workspaces or runtime/config mitigations in frozen installs — and automatically update internal regression test packs so every fixed error is permanently guarded against regression.

## 2. Findings / Design
- `AI_Primer_Agent.exe` already captured automatic `Issue` work items (`record_auto_issue`), bundled portable MCP servers (`hub_remote_ops.py`, `hub_docs_mcp.py`), and maintained `bin\regression_cases.json` + `bin\hub_regression_runner.py`, but lacked:
  1. A dedicated self-repair skill & MCP server exposing read-only Issue/log/environment diagnostics and permission-gated repair/test-pack/closure/rebuild tools.
  2. Live execution of every golden (`bin\regression_cases.json`) and learned fixed-error (`Data\self_repair_regressions.json`) declarative regression case in `hub_regression_runner.py` and `test_dev_hub.py`.
  3. One-click `Diagnose & Repair` UX in Project Explorer forcing Plan Mode with the self-repair workflow prompt for `Issue` / `Error Report` items.

## 3. Changes Made
- `Skills\self-repair-ops\SKILL.md` — Created open-standard 5-stage self-diagnosis, permission-gated repair, auto-regression-update & verification skill.
- `bin\hub_skills.py` — Added `"self-repair-ops"` to `BASE_DEFAULT_SKILLS`.
- `bin\hub_self_repair.py` — Implemented declarative regression pack engine (`load_all_regression_cases`, `evaluate_regression_case`, `run_declarative_regression_cases`, `add_regression_case`), Issue lifecycle helpers (`list_issues`, `inspect_issue`, `diagnose_environment`, `propose_fix`, `resolve_issue`, `run_internal_tests`, `rebuild_exe_guarded`), and 8-tool portable stdio MCP server (`register_portable_self_repair_mcp`, `autoApprove` strictly read-only).
- `bin\hub_backend.py` — Re-exported `register_portable_self_repair_mcp`, `run_declarative_regression_cases`, `add_self_repair_regression_case`, and `sanitize_alias`.
- `bin\dev_hub.py` — Auto-registered `self-repair` MCP during `_apply_startup_defaults()`.
- `bin\hub_console_setup_ui.py` — Dynamically switched `Send to Cline` button label to `Diagnose & Repair` for `Issue` / `Error Report` items (measured in uniform button sizing).
- `bin\hub_db.py` — Enriched `export_work_item_for_cline()` with `task_dir` and self-repair Plan-mode instructions/prompt for `Issue` / `Error Report` items.
- `bin\hub_regression_runner.py` — Added `REG-REPAIR-01` (live replay of all golden + learned regression cases) and `REG-REPAIR-02` (skill, read-only MCP guard, validated `add_regression_case`, regression-gated `resolve_issue`, admin-gated rebuild).
- `bin\test_dev_hub.py` — Wired live declarative regression replay into `TEST-02` and live `self-repair` MCP stdio + lifecycle assertions into `TEST-10`.
- `Scripts\build_exe.ps1` — Added `hub_self_repair` to `$hidden_mods` and `bin\hub_self_repair.py;bin` to `$data_pairs`.
- `Specifications.md`, `Testing.md` (+ `Projects\AI Primer Agent\` mirrors) — Documented `SPEC-67` and updated 68-test Regression Pack coverage.

## 4. Verification Results
- **Pre-Release Test Gate & Build (`Scripts\build_exe.ps1`):** **15/15 Core Suite PASSED (0 failed)** (`TEST-02` live 21/21 declarative regression replay PASS; `TEST-10` live `self-repair` MCP stdio 8-tool handshake, strict read-only `autoApprove`, secret-redacted `inspect_issue`, reject-on-fail / persist-on-pass `add_regression_case`, regression-gated `resolve_issue`, admin-gated `rebuild_exe_guarded`, and self-repair Plan-mode Cline export PASS; `TEST-14` **68-test silent Regression Pack (`0F`)** including `REG-REPAIR-01` & `REG-REPAIR-02`).
- **Frozen Build & Smoke Tests:** `AI_Primer_Agent.exe` (`16.99 MB`) + `AI_Primer_Agent.lnk` built cleanly; both frozen smoke tests (`SMOKE_OK` & `SETUP_SMOKE_OK`) PASSED.
- **GitHub Sync (`Scripts\sync_to_github.ps1`):** Synced to `C:\Development\GitHub\AI-Primer-Agent` with clean secret & file-size audit.
