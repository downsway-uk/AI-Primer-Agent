# Task: Project Explorer, Inline Enhancements, Software Folder & Bug Fixes

## 1. Goal / Symptoms
1. Regression: Active Workspace header showed `Active LLM: None (Offline)` when LLM 1 and LLM 3 were Active.
2. Bug: `Project Details` `Verify / Save` appeared to do nothing and gave no validation feedback on missing/invalid fields.
3. Enhancement: Dispense with the `Enhancements` tab, move Error/Enhancement tracking below the Details form (auto-attached to active Project/Workspace/Task), and remove the `Cline` tab strip to recover vertical space.
4. Enhancement: Remove the `Project Structure` caption pane and rename `Project Setup` (max 3 words, no `setup`) -> `Project Explorer`.
5. Bug: `+ Task` button stayed disabled; must allow adding Tasks to any Project, Workspace, and/or existing Task.
6. Enhancement: Show removed/hidden items in their original tree position under `Show Hidden` (no count in caption), make all buttons in the left pane identical sizes, and allow permanently deleting hidden items.
7. Enhancement: Declutter root by moving all 3rd-party software (excluding `LocalLLM`) into `Software\`.
8. Enhancement: Mirror every datetime-stamped Cline log into the root `Logs\` folder as well as the active project `Logs\` folder.

## 2. Root Causes & Changes Made
- `bin\dev_hub.py`: Removed `DynamicColoredTabs` tab bar (`app.nb = None`), added `_refresh_ctx_header_summary()` on `llm_slots_probe` / `_sync_llm_ready_from_slot_states()` + `[Checking...]` pre-probe label, renamed toolbar button to `Project Explorer`, wired `on_permanent_delete`, `parent_task_id`, multi-task loading, and `root_logs_dir_provider`.
- `bin\hub_console_setup_ui.py`: Renamed to `Project Explorer`, removed `Project Structure` LabelFrame, embedded `InlineEnhancementsPanel` below Details in vertical `PanedWindow`, fixed `_sync_panel_locks()` overwriting red validation errors (`_panel_errors`), implemented uniform 2-row grid buttons (`uniform="treebtn"`), removed count from `Show Hidden`/`Hide Hidden`, rendered hidden items in-place in original parent positions, added `Delete Forever`, enabled `+ Task` on Project/Workspace/Task (and fixed dirty-trace clobbering of in-progress subtask titles).
- `bin\hub_enhancements_ui.py`: Refactored into `InlineEnhancementsPanel` auto-bound to active Project/Workspace/Task parent.
- `bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_backend.py`: Added additive `tasks.parent_task_id`, `hard_delete_entity()`, and parent-scoped `list_enhancements()`.
- `bin\hub_embedded_cline.py`: Added `_mirror_log_to_root()` so every Cline log writes identically to both `<Project>\Logs\` and `<APP_ROOT>\Logs\`.
- `bin\hub_paths.py`, `bin\hub_installer.py`, `bin\hub_debug_tools.py`, `SysOps\bin\sysops_backend.py`, `build_exe.ps1`, `build_full_bundle.ps1`, `relocate_suite.ps1`, `dev_hub.ps1`: Added `Software\` resolution (`resolve_software_path()` with legacy fallback), moved 9 unlocked 3rd-party folders + mirrored active `Cline` into `Software\`, updated XAMPP configs (`php.ini`, `httpd.conf`, `httpd-xampp.conf`, `my.ini`), and kept `LocalLLM\` at root.

## 3. Verification

## 4. Follow-Up UAT Fixes & Enhancements (2026-12-13 — Part 2)
### Goals / Symptoms
1. Enhancement: Remove the redundant `Active LLM` text from the `Active Project` header; display `<Project Name> [<Project Type>]` plus either `<Service>:<Port>` or `<URL>` (for `WordPress & Websites`), and reinstate the `Project:` title + root folder row (`+ Browse` button) directly above `LLM 1`, `LLM 2`, etc.
2. Enhancement: Rename `Errors & Enhancements` -> `Errors and Enhancements` (replace `&` with `and`) and make its action buttons (`New Item`, `Save Item`, `Mark Closed`, `Delete Item`, `Export for Cline`) uniform fixed size that never stretch on window resize.
3. Error: Multi-tool Cline sessions failed with `* Error: Bad Request`, suffered slow thinking/response times, and produced incomplete Cline log files missing the final screen lines and the HTTP `400` cause / payload details.

### Root Causes & Fixes
- **`* Error: Bad Request` (`bin\hub_auto_router.py`):** When Cline sessions exceeded 32,768 tokens (LLM 1/LLM 2 limit) and escalated to Gemini (`LLM 3`, `/v1beta/openai`), standard OpenAI/JSON-Schema fields (`stream_options`, `additionalProperties`, `$schema`, `default`, `store`, etc.) caused HTTP `400 Bad Request`, and Auto-Router returned `400` directly without failing over or logging the error body. Added recursive `sanitize_payload_for_provider()`, universal HTTP `4xx`/`5xx` failover across remaining ladder slots, and `on_exchange` diagnostic callbacks.
- **Slow Thinking/Response (`bin\hub_auto_router.py`):** Mid-session routing previously switched from `Local` (Turn 1) to `LAN` (`83.85 GB` model on Turn 2+), discarding the local GPU KV cache and forcing a full 20k+ token re-prefill. Changed `build_failover_ladder()` to KV-cache sticky Local-first (`("Local", "LAN", "Cloud")`), escalating only on real context limits, errors, or explicit `@lan`/`@cloud` tags.
- **Incomplete Cline Logs (`bin\hub_embedded_cline.py`, `bin\dev_hub.py`):** Expanded console scrollback capture from `500` to `2,500` lines, increased watcher idle tolerance (`25` ticks) + added post-turn/post-error paint-settle flush, and wired `AutoRouterServer.on_exchange` -> `EmbeddedClineHost.record_llm_exchange()` so every mirrored `cline_YYYYMMDD_HHMMSS.log` (both `<Project>\Logs\` and `<APP_ROOT>\Logs\`) includes a complete secret-redacted `Cline <-> LLM Exchange & Debug Log` with full `ERROR BODY` + `REQUEST PAYLOAD DIAGNOSTIC` JSON on failures.
- **UI Refinements (`bin\dev_hub.py`, `bin\hub_enhancements_ui.py`, `bin\hub_db.py`):** Updated `Active Project` header, reinstated `"local"` Project root row + `Browse` above LLMs (updated in-place with zero flicker), replaced `&` with `and` in `Errors and Enhancements`, and wrapped all 5 buttons in fixed `114x26 px` (`pack_propagate(False)`) frames.

### Verification
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (including 65-test silent regression pack `63P/1NS/1NA/0F`).

- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (incl. 65-test silent regression pack, 0 failed).

## 5. Follow-Up Log Diagnosis & Gemini `thought_signature` / Context / TTFB Fixes (2026-12-13 — Part 3)
### Root Cause from `Logs\cline_20261213_175421.log`
- Exchange #1: `32,871` tokens exceeded `LLM 1` (`32,768`) by 103 tokens (`chars/4` underestimated `~32,125`).
- Exchange #2: `LLM 2` (`83.85 GB` LAN model) stalled for `300s` before failing over.
- Exchange #3: `LLM 3` (`gemini-4-neon`) succeeded in `5.2s` (`HTTP 200`), emitting tool calls with `extra_content.google.thought_signature`.
- Exchange #4: Cline CLI (OpenAI-compatible mode) stripped `extra_content`, so Gemini rejected Turn 2 with `HTTP 400 INVALID_ARGUMENT` (`Function call is missing a thought_signature`).
- Exchange #5: Failover tail bounced the `39,638`-token request back to `LLM 1` (`32,768`), masking Gemini's real error.

### Changes Made (`bin\hub_auto_router.py`, `bin\test_dev_hub.py`)
1. Added `_capture_thought_signatures()` + thread-safe `_thought_signatures` cache (SSE & JSON) and re-injection in `sanitize_payload_for_provider()` (plus `"skip_thought_signature_validator"` for cross-model tool calls).
2. Improved `estimate_payload_tokens()` to `~3.3 chars/token` + `92%` safety margin in `build_failover_ladder()`.
3. Excluded undersized-context slots from `fallback_tail` when context-escalated.
4. Capped initial TTFB timeout to `60s` when backup slots exist in the failover ladder (preserving `300s` on the final slot and after streaming begins).

### Verification
- Live 2-turn streaming tool-call roundtrip on `gemini-4-neon`: `TURN1_OK cached_sigs=1` → `TURN2_HTTP=200`.
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (65-test silent regression pack `63P/1NS/1NA/0F`).

---

## Part 4 — Auto-Router Sensitivity False-Positive Fix, Safe Cloud Tool Redaction & Fail-Fast Oversized Context Guard (`cline_20261213_195555.log`)

### Root Cause
1. Gemini Turn 1 (`48.7k` tok) and Turn 2 (`64.0k` tok) both returned `HTTP 200` cleanly (`thought_signature` fix worked).
2. In Turn 2, Gemini read `bin\test_dev_hub.py:1-160`, which contains dummy unit-test fixtures (`sk-core-test-secret-778899`, `password=SuperSecret!123`).
3. `is_payload_sensitive()` falsely flagged those unit-test fixtures in `tool` output as live secrets (`reason=sensitive prompt kept private`), banned `LLM 3` (1M Cloud), and forced the `65,646`-token prompt onto `LLM 1` (`32,768` ctx → `HTTP 400`) and `LLM 2` (`192.168.0.16:11434`, `qwen3.8-flash-next:q8_0`, `context_length=32768`, `29.4 GB` VRAM + `54.4 GB` Xeon RAM, live-measured prefill `57.2 tok/s` → `~573s` for 32k tokens, exceeding the `300s` final-slot socket timeout).

### Changes Made (`bin\hub_auto_router.py`, `bin\test_dev_hub.py`)
1. Added `_SYNTHETIC_SECRET_MARKER_RE`, `_find_real_secret_matches()`, `_extract_message_texts()`, and `detect_payload_sensitivity()` so obvious unit-test/placeholder fixtures no longer falsely ban Cloud, while real keys (`sk-live-...`, `AIza...`, `ghp_...`, `Bearer ...`) and PEM private keys remain strictly protected with redacted trigger diagnostics in the Exchange log.
2. Added `redact_tool_secrets_for_cloud()` so when a non-sensitive user prompt encounters accidental real secrets in `tool` output during a session exceeding all Local/LAN context windows, tool secrets are replaced with `[REDACTED_SECRET]` before Cloud transmission (zero secrets sent to Cloud, zero dead-end stalls).
3. Added fail-fast oversized-context detection in `build_failover_ladder()` when a strictly sensitive prompt (or any prompt) exceeds every eligible slot's context window, and marked `exceed_context_size_error` (`HTTP 400`) slots in cooldown in `_handle_chat()` so Cline retries never bounce back into undersized servers.

### Verification
- Exact replay of `cline_20261213_195555.log` (`hub_paths.py:1-160` + `hub_db_v3.py:1-200` + `test_dev_hub.py:1-160` at `61.5k` tokens): `REPLAY_PASS=True` (`sens_level='none'`, `slots=[3]`, `reason='context-escalated task (context ~61,528 tok)'`).
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (including new unit tests for synthetic fixture pass-through, real tool-secret Cloud redaction, and fail-fast oversized strict-sensitive blocking).

---

## Part 5 — Optional `Application Description`, Merged `Task / Error / Enhancement` Form & Tree Parenting, and `Send to Cline` (Plan Mode Auto-Start)

### Changes Made
1. **`bin\hub_playbooks.py`:** Renamed `Project Details` field `"Application Purpose & Key Capabilities"` → `"Application Description"` and changed `required=False` so it is optional.
2. **`bin\hub_db_v3.py`, `bin\hub_db.py`, `bin\hub_backend.py`:** Added additive columns `item_type`, `priority`, `app_area`, `ui_element` to `tasks` and `is_deleted`/`deleted_at` to `enhancements`; extended `upsert_task()`, `update_task_fields()`, `soft_delete_entity()`, `restore_deleted_entity()`, and `hard_delete_entity()`; added `export_work_item_for_cline()` writing both `cline_request.md` and `cline_request.json` with Plan-mode instructions.
3. **`bin\hub_console_setup_ui.py`, `bin\hub_enhancements_ui.py`:** Removed the separate bottom `InlineEnhancementsPanel` split pane and merged Errors & Enhancements directly into the full-space `Task / Error / Enhancement Details` card with uniform fixed-size (`114x26 px`) `Verify / Save`, `Mark Closed`/`Reopen`, and **`Send to Cline`** buttons. Added crisp `error` & `enhancement` tree icons, symmetric 2×4 left toolbar (`+ Error / Enh`), and parented rendering of Tasks, Error Reports, and Enhancement Requests directly beneath their parent (`Project`, `Workspace`, or parent `Task`) in `Project Hierarchy`.
4. **`bin\hub_embedded_cline.py`, `bin\dev_hub.py`:** Added `EmbeddedClineHost.send_prompt_text()` and `DevSysOpsHubApp._send_work_item_to_cline()` so clicking **`Send to Cline`** saves the item, exports `cline_request.md` + `cline_request.json`, enables **`Plan`** mode (`global-settings.json` + green slider + live `Tab` when running), switches to Embedded Cline view, and auto-submits the prompt to start Plan-mode processing automatically.

### Verification
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASSED (0 failed)** (`TEST-12` verifies optional `Application Description`; `TEST-13` verifies merged form with dynamic `Task Details` / `Error Details` / `Enhancement Details` caption, `10pt bold` `Attached Parent` banner, 4 uniform `114x26 px` buttons including `Add Folder`, `height=4` description box, Error/Enhancement parenting in `Project Hierarchy`, close/reopen dates, and `Send to Cline` `.md`+`.json` export + `Plan` mode + view switch + prompt dispatch).
