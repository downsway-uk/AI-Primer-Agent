---
name: self-repair-ops
description: Self-diagnose AI Primer Agent errors and Issues, propose permission-gated remedial actions (including source code changes), automatically update internal regression test packs for fixed errors, verify fixes, and rebuild when approved by the System Administrator.
---

# Self-Repair & Auto-Regression Operations (`AI_Primer_Agent.exe`)

Use this skill whenever investigating an **Issue**, **Error Report**, crash, failed task, LLM/MCP error, or runtime malfunction in **AI Primer Agent**.

## Non-Negotiable Guardrails
1. **Plan First, Always:** Start strictly read-only in **Plan** mode. Never modify source code, configuration files, databases, regression packs, or rebuild `AI_Primer_Agent.exe` until the System Administrator explicitly approves (switches to **Act** mode / confirms permission).
2. **Never Leak Secrets:** Never read, print, log, or embed passwords, API keys, private keys, or DPAPI blobs in proposals, regression cases, or Issue resolutions.
3. **Every Fixed Error Must Become a Regression Test:** Never close a repaired Issue without first adding a validated regression test case via `self_repair_add_regression_case` (and targeted unit assertions in `bin\test_dev_hub.py` when editing Python source) and confirming the internal test pack passes.

## Mandatory 5-Stage Protocol

### Stage 1 — Read-Only Self-Diagnosis (Plan Mode)
1. Call `self_repair_list_issues` (or `self_repair_inspect_issue` with the active Issue ID / folder) to read:
   - The Issue's `task.md` & `task.json` (triggering Project, Task, Error Source, Timestamp).
   - Sanitized log tails from both the Issue folder and Project `Logs\cline_*.log`.
   - Extracted stack-trace file/line hints and `workspace_mode` (`source_editable` vs `frozen_runtime`).
2. Call `self_repair_diagnose_environment` to check Python, Node, Cline, SQLite `PRAGMA integrity_check`, DPAPI vault health, LLM slots, LocalLLM status, and recent error events.
3. Inspect the referenced source/config files read-only to isolate the exact root cause.

### Stage 2 — Propose Remedial Plan & Request System Administrator Permission
1. Call `self_repair_propose_fix` (when approved) or present in Plan Mode:
   - **Root Cause:** Exact file, function, condition, or configuration fault.
   - **Remedial Actions:** Exact code edits (`bin\*.py`, `Scripts\*.ps1`, templates) or runtime/config/DB/MCP fixes, plus rollback steps.
     - *If `workspace_mode == "frozen_runtime"`* and a Python code change inside `AI_Primer_Agent.exe` is required, perform any safe runtime/config mitigation AND save an upstream code-fix brief in the Issue folder instead of attempting in-place `.exe` patching.
   - **Proposed Regression Test Case:** Exact declarative regression test spec (e.g., `callable_assert`, `regex_file_assert`, `format_cli_error`, `sanitize_text`, `auto_select`, `issue_redaction`, `ast_syntax`) that reproduces and guards against this exact error.
2. **STOP and wait** for explicit System Administrator approval to switch to **Act** mode.

### Stage 3 — Implement Approved Repair (Act Mode Only)
1. Apply clean, minimal, surgical edits (or approved configuration/runtime repair steps) strictly conforming to `.clinerules` and the `python-pro` skill (pure/I-O separation, ≤40-line flat functions, specific exceptions, `logging`, zero dead code, and behavior-focused tests without private `_attr` coupling).
2. If editing `.ps1` files, validate PowerShell 5.1 AST syntax; if editing `.py` files, validate with `ruff`, `mypy` (on typed modules), and clean AST compilation.

### Stage 4 — Automatically Update Internal Test Packs
1. Call `self_repair_add_regression_case` with a unique `case_id` (e.g., `reg_fix_<slug>`), linked `issue_id`, `kind`, `title`, and `spec`.
   - The tool scrubs secrets, **immediately executes the new test case**, refuses to save if it fails, and writes it to `bin\regression_cases.json` (source workspace) and/or `Data\self_repair_regressions.json` (runtime/frozen installs) so `hub_regression_runner.py` (`REG-REPAIR-01`) and `test_dev_hub.py` (`TEST-02`) run it permanently on every future test & build gate.
2. When source code in `bin\*.py` was modified, also add/update a targeted unit test in `bin\test_dev_hub.py` where appropriate.

### Stage 5 — Verify, Close Issue & Optional Rebuild
1. Call `self_repair_run_tests` (`scope="regression"` and, in source workspaces, `scope="core"`) and confirm **0 failures** and that the newly added regression case **PASSED**.
2. Call `self_repair_resolve_issue` with `issue_id`, `resolution_summary`, `files_changed`, `regression_case_id`, and `verified_test_output` to mark the Issue `Closed` across both Project DB and master `<EXE_ROOT>\Data\hub.db` and append the resolution record to `<issue_dir>\task.md`.
3. In a source workspace after code edits, ask the System Administrator if they want to run `self_repair_rebuild_exe(confirm_admin_approved=True)` to rebuild `AI_Primer_Agent.exe` through the full pre-release gate.
