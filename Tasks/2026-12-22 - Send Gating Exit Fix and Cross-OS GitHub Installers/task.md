# Task: Send-Button Exit/Offline Fix, Automatic Plain-English Error Handling & Cross-OS GitHub Installers

## 1. Goal / Symptom
1. Ensure both **Cline UI** and **Chat UI** `Send` buttons are muted/disabled whenever (i) none of the listed LLM Servers / Models are genuinely online (including `"amber"` `Model unavailable` states) or (ii) the user initiates application exit (clicking top-right `X` / `_on_close`).
2. Handle upstream LLM errors (such as HTTP 400 `exceed_context_size_error`) automatically with live `n_ctx` learning, Ollama `num_ctx` auto-retry, and plain-English user guidance.
3. Enable installation on **Windows 11**, **macOS**, and **Linux** directly from `https://github.com/downsway-uk/AI-Primer-Agent`.
4. Eliminate the NTFS junction traversal hazard in `Projects\` and harden embedded terminal shutdown.

## 2. Changes Made (Strictly Inside `C:\Development\AI\AI Agents\AI Primer Agent`)
- `bin\dev_hub.py`: Guarded `_evaluate_llm_readiness()` on `_closing`/`_closing_event`, tightened `"amber"` online checks so `Model unavailable` / `missing API key` / `not loaded` are treated as offline, ensured zero online listed LLMs disable both Send buttons, and invoked `_sync_composer_llm_readiness()` + `update_idletasks()` immediately inside `_on_close()`.
- `bin\hub_auto_router.py` & `bin\hub_llm_discovery.py`: Added `format_user_friendly_router_error()`, automatic live `n_ctx` learning + Ollama `options.num_ctx` retry on HTTP 400 context overflow, and prioritized managed `LocalLLM (:11438)` ahead of LM Studio (`:1234`).
- `bin\hub_vault.py`, `bin\hub_embedded_cline.py`, `bin\hub_portable_llm.py`: Guarded `ctypes.wintypes`/DPAPI for POSIX, added pure-stdlib POSIX PTY terminal fallback (`_start_posix_pty`), hardened Windows `stop()` to terminate `child_hwnd` PID trees, and added `.tar.gz`/`chmod 755`/`pgrep` support for macOS & Linux `llama-server`.
- `bin\hub_projects.py` & `bin\hub_github.py`: Replaced `mklink /J` NTFS junctions in `Projects\` with safe non-traversable `.project_link.json` pointer files.
- `requirements.txt`, `install.ps1`, `install.sh`, `README.md`, `QUICKSTART.txt`: Added one-command Windows 11, macOS, and Linux installers from `https://github.com/downsway-uk/AI-Primer-Agent`.
- `bin\test_dev_hub.py` & `bin\test_llm_transport.py`: Added full automated coverage for all fixes and cross-OS installers.

## 3. Verification Results
- `install.ps1` PowerShell AST: `0` errors.
- `install.sh` `bash -n`: exit `0`.
- `Scripts\build_exe.ps1`: `15/15` Core Suite + `10/10` Transport Suite + `TK-CALLBACK-GATE` (`0` errors) + 66-test silent Regression Pack + rebuilt `AI_Primer_Agent.exe` + both frozen smoke tests PASS.
