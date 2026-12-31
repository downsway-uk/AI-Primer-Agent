# Refactoring Milestone 2 & Milestone 1B-1: Move Tests to `tests/`, Unify MCP Stdio & Schema Proxy into `bin/mcp.py`, Retire `hub_db_v3.py`

## 1. Goal
Execute Milestone 2 (move all test/regression files out of `bin/` into `tests/`, deduplicate the 5 copy-pasted JSON-RPC 2.0 MCP stdio servers and absorb `hub_mcp_schema_proxy.py` into a single typed `bin/mcp.py`) and Milestone 1B-1 (fold `bin/hub_db_v3.py` schema DDL, migrations, conformance, and path relocation into `bin/storage.py` and delete `bin/hub_db_v3.py`).

## 2. Changes Made
- **Moved 6 test/regression files `bin/` → `tests/`:**
  - `tests/test_dev_hub.py`, `tests/hub_regression_runner.py`, `tests/hub_regression_llm_matrix.py`, `tests/test_llm_transport.py`, `tests/hub_test_profiler.py`, `tests/regression_cases.json`
  - Added `get_tests_dir()` in `bin/hub_paths.py`, updated `bin/hub_backend.py`, `bin/hub_self_repair.py`, `bin/hub_playbooks.py`, `bin/hub_db.py`, `tests/test_dev_hub.py`, `tests/hub_regression_runner.py`, and `Scripts/build_exe.ps1` (`--paths tests`, `--add-data tests\regression_cases.json;tests`).
- **Created `bin/mcp.py` + `tests/test_mcp.py` and retired `bin/hub_mcp_schema_proxy.py`:**
  - Implemented pure `normalize_json_schema()`, `normalize_mcp_response_line()`, `handle_rpc_request()`, single `serve_stdio()`, `run_schema_proxy()`, and `--mode docs|web|remote|oi|self-repair` CLI dispatch.
  - Replaced duplicated JSON-RPC stdio loops across `bin/hub_docs_mcp.py`, `bin/hub_web_search.py`, `bin/hub_remote_ops.py`, `bin/hub_open_interpreter.py`, and `bin/hub_self_repair.py` with `mcp.serve_stdio(...)`.
  - Migrated `bin/hub_auto_router.py`, `tests/test_dev_hub.py`, `bin/hub_db.py`, `Scripts/build_exe.ps1`, and `Scripts/build_child_exe.ps1` onto `mcp` and deleted `bin/hub_mcp_schema_proxy.py`.
- **Folded `bin/hub_db_v3.py` into `bin/storage.py` and retired `bin/hub_db_v3.py`:**
  - Migrated the 6-table DDL, schema constants, v2→v3 migration, additive column checks, schema conformance, `ensure_default_localhost_workspace()`, and `relocate_db_paths()` cleanly into `bin/storage.py`.
  - Updated `bin/hub_db.py`, `bin/hub_db_targets.py`, `tests/hub_regression_runner.py`, `tests/regression_cases.json`, `Scripts/build_exe.ps1`, `Scripts/build_child_exe.ps1`, `Scripts/build_full_bundle.ps1`, `Scripts/relocate_suite.ps1`, and `pyproject.toml`; deleted `bin/hub_db_v3.py`.
- **Build Gate Hardening (`Scripts/build_exe.ps1`):**
  - Added mandatory `ruff check` + `mypy` + `pytest` gate prior to `tests/test_dev_hub.py --offline-only`.
  - Added idempotent `pydantic` check/install into the isolated PyInstaller `build_venv` + `--hidden-import pydantic` so frozen `.exe` builds always bundle `pydantic` cleanly.

## 3. Verification Results
- `ruff check bin/models.py bin/storage.py bin/mcp.py tests/test_storage.py tests/test_mcp.py`: **All checks passed!**
- `mypy`: **Success: no issues found in 5 source files**
- `pytest tests/test_storage.py tests/test_mcp.py`: **18 passed in 0.42s**
- `tests/test_dev_hub.py --offline-only`: **15/15 PASS** (including 27/27 golden+learned regression cases and 68-test Regression Pack `54P/12NS/2NA/0F`)
- `Scripts/build_exe.ps1`: Rebuilt `AI_Primer_Agent.exe` (22.03 MB) + **SMOKE_OK** + **SETUP_SMOKE_OK** (frozen=True)
- Live `Data\hub.db`: Untouched (5 active projects, LLM slots 1–3 intact).
