# Task: Single Unified AI_Primer_Agent.exe with Built-In First-Run Setup

## 1. Goal / Symptom
- Dispense with the separate `AI_Primer_Agent_Setup.exe` executable and bundle all first-run setup capabilities directly inside `AI_Primer_Agent.exe`:
  1. Default the install/working root folder directly to wherever `AI_Primer_Agent.exe` is executed from (never hardcoding `C:\`).
  2. Download required core components on first run.
  3. Auto-detect running LLM servers on localhost and active LAN neighbors.
  4. Require configuring `LLM 1` (existing localhost/LAN server, deployed `LocalLLM` + Hugging Face/URL model download, or Cloud API key in Windows DPAPI), while allowing `LLM 2` / `LLM 3` to be added anytime via the main Console.
  5. Initialize the deployed `<AppRoot>` folder itself as the default Project (auto-ignoring `Software/`, `Data/`, `LocalLLM/`).

## 2. Changes Made
- `bin\hub_llm_discovery.py` (new): Parallel localhost + ARP-neighbor LAN LLM auto-discovery (`discover_llm_servers`), custom endpoint verification (`probe_custom_llm_endpoint`), `LLM 1` SQLite + Windows DPAPI persistence (`configure_primary_llm_slot`), and `<AppRoot>` default Project bootstrap (`initialize_default_root_project`).
- `bin\hub_setup_ui.py`: Changed `default_install_dir()` to `_hp.get_app_root()`; added `needs_first_run_setup()`, `is_downloads_or_temp_dir()`, `finalize_default_root_project()`, and upgraded `SetupWizardApp` with Step 1 (Core Tools + Execution Folder) and Step 2 (Required `LLM 1`: auto-detected/custom localhost & LAN servers, LocalLLM + Hugging Face / URL model downloader, or Cloud provider) returning `SETUP_COMPLETE_IN_PLACE_RC = 100` to transition straight into the main Console.
- `bin\dev_hub.py`: Updated `main()` to run the built-in first-run wizard automatically when `needs_first_run_setup(IDE_ROOT)` is True (and support `--setup` / `--skip-setup`).
- `build_exe.ps1`: Added `hub_llm_discovery` hidden import, smoke-tested both `--smoke-test` and `--setup --smoke-test` on `Releases\AI_Primer_Agent.exe`, removed legacy `Releases\AI_Primer_Agent_Setup.exe`, and synced the single unified `AI_Primer_Agent.exe` to root.
- `bin\hub_github.py`: Whitelisted strictly `Releases/AI_Primer_Agent.exe` and `Releases/README.txt`.
- `README.md`, `Releases\README.txt`, `Project.md`, `Specifications.md` (`SPEC-52`), `Testing.md`, `bin\test_dev_hub.py`: Updated documentation and automated tests.

## 3. Verification Results
- `build_exe.ps1` PowerShell `Parser::ParseFile`: PASS (0 errors).
- `Software\Thonny\python.exe -u bin\test_dev_hub.py --offline-only`: **15/15 PASS (0 failed)** + **66-test silent Regression Pack (`57P/5NS/4NA/0F`)**.
- Single unified EXE build & double smoke test (`--smoke-test` + `--setup --smoke-test`): PASS.
- `sync_to_github.ps1`: Audit PASS, retired `AI_Primer_Agent_Setup.exe` pruned cleanly from `C:\Development\GitHub\AI-Primer-Agent\Releases\`.
