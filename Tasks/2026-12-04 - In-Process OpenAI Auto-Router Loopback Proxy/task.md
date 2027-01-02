# Task: In-Process OpenAI-Compatible Auto-Router Loopback Proxy

- **Date:** 2026-12-04
- **Project:** Ai Agent Assistant (`C:\Development\IDE_Tools\Projects\Ai Agent Assistant`)
- **Platform:** Python
- **Status:** Completed

## 1. Goal / Symptom
Enable **true per-turn Auto Routing** (`LLM 1 -> LLM 2 -> LLM 3`) while using Embedded `Cline` (not only `Direct Chat`) without requiring a separate router LLM or heavy external gateway.

## 2. Root Cause
Embedded `Cline` launched once against a single fixed slot (`LLM 1`), so prompts typed directly inside the interactive Cline TUI bypassed the Hub's `select_auto_llm()` logic.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_auto_router.py` (new): Pure-stdlib threaded loopback proxy (`127.0.0.1:<ephemeral-port>/v1`, `<5 MB` RAM) supporting `GET /v1/models`, `GET /health`, and `POST /v1/chat/completions` (streaming SSE + non-streaming JSON + Gemini loopback relay) with deterministic routing (`<1 ms`), circuit-breaker cooldown (`30s`), hard full-payload privacy Cloud-block, exact `messages[] + tools[]` token context escalation, optional inline hints (`@llm1..3`/`@local`/`@lan`/`@cloud`), and transparent mid-request failover on connection errors / HTTP `5xx` / `429` / context overflow.
- `C:\Development\IDE_Tools\bin\hub_backend.py`: Added `AUTO_ROUTER_MODEL_ID`, `start_auto_router()`, `get_auto_router()`, `stop_auto_router()`, and `activate_auto_router_for_cline()`.
- `C:\Development\IDE_Tools\bin\dev_hub.py`: Started/stopped Auto-Router cleanly on startup/shutdown, wired Embedded `Cline` to `auto-router` when `Auto Select` is active with >=2 enabled slots (keeping direct slot routing on manual single-slot selection), and handled live `auto_route_hit` events to update Console `Active Model` badge, status bar, and sanitized audit logs.
- `C:\Development\IDE_Tools\bin\hub_regression_llm_matrix.py`, `bin\test_dev_hub.py`, `build_exe.ps1`, `Projects\Ai Agent Assistant\Specifications.md`, `Testing.md`: Added `REG-LLM-07` (58th silent regression test), `SPEC-38`, `TEST-38`, and `hub_auto_router` PyInstaller hidden import.

## 4. Verification Results
- `REG-LLM-07` (58th silent non-destructive regression test): **PASS** (`Per-turn L1/L2/L3 routing, privacy Cloud-block, >8k context escalation, SSE & HTTP 500 failover OK`).
- PowerShell 5.1 AST & ASCII check (`build_exe.ps1`): `0 AST errors`, `0 non-ASCII`.
- Full 3-Tier Suite (`bin\test_dev_hub.py --offline-only`): **38/38 PASS (0 failed)** (`4/4` unit, `29/29` integration including `TEST-37` 58-test pack `0 failed` & `TEST-38`, `5/5` system).
