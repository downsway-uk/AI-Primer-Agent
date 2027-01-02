# Task: Portable Single EXE & Offline Suite Releases

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
Package **AI DevOps Agent** into portable Windows executables under `C:\Development\IDE_Tools\Releases\` supporting both:
1. Standalone single portable EXE (`Releases\AI_DevOps_Agent.exe`, excluding 3rd-party software).
2. Single offline portable self-extracting suite EXE (`Releases\AI_DevOps_Agent_Suite.exe`, including `AI_DevOps_Agent.exe` + all 8 mandatory portable 3rd-party components).

## 2. Findings / Root Cause
- All Hub and SysOps Python modules previously assumed `__file__`-relative source paths (`IDE_ROOT = Path(__file__).resolve().parent.parent`) and `sys.executable` pointing to `python.exe`/`pythonw.exe`.
- In a frozen PyInstaller `--onefile` EXE, `__file__` resolves inside temporary `%TEMP%\_MEI*` while `sys.executable` is the `.exe` itself.
- `Cline\cline.cmd` previously embedded an absolute path to `<Target>\NodeJS`, preventing clean relocation across folders/drives.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_paths.py` — Added frozen-safe path helpers (`is_frozen`, `get_app_root`, `get_bundle_root`, `get_bin_dir`, `get_sysops_bin_dir`, `get_templates_root`, `find_portable_python`, `find_portable_node`).
- `C:\Development\IDE_Tools\bin\dev_hub.py`, `hub_backend.py`, `hub_installer.py`, `hub_portable_llm.py`, `hub_projects.py`, `gemini_relay.py`, `hub_testing.py`, `SysOps\bin\sysops_backend.py`, `SysOps\bin\sysops_installer.py` — Wired frozen-safe paths, updated `Cline\cline.cmd` shim to relative `%~dp0..\NodeJS`, and added `--smoke-test` / `--smoke-out` headless verification flag in `dev_hub.py`.
- `C:\Development\IDE_Tools\build_exe.ps1` — Compiles `Releases\AI_DevOps_Agent.exe` (PyInstaller `--onefile --windowed`, isolated build venv installed via AV-safe `_CurledPyPIRelay`, bundles helper scripts + `Projects\Templates\`, runs automated clean-folder smoke test).
- `C:\Development\IDE_Tools\build_full_bundle.ps1` — Stages `AI_DevOps_Agent.exe`, all 8 mandatory portable folders (`Cline`, `Git`, `NodeJS`, `OpenSSH`, `PortableLLM` without `*.gguf` unless `-IncludeModels`, `Python`, `Thonny`, `XAMPP`), `relocate_suite.ps1`, and `Launch_AI_DevOps_Agent.bat`, packaging them into `Releases\AI_DevOps_Agent_Suite.exe` via 7-Zip LZMA2 SFX and generating `Releases\README.txt`.
- `C:\Development\IDE_Tools\.clineignore`, `bin\test_dev_hub.py`, `Project.md`, `Specifications.md`, `Testing.md` — Added `Releases/` and portable tool folders to `.clineignore`, added `hub_paths` test coverage (`TEST-01`, `TEST-24`), and updated living docs.

## 4. Verification Results
- PowerShell syntax check (`Parser::ParseFile`): `build_exe.ps1` (`0` errors), `build_full_bundle.ps1` (`0` errors).
- `Releases\AI_DevOps_Agent.exe` (`14.81 MB`): Clean-folder smoke test PASS (`SMOKE_OK frozen=True tabs=8 templates_ok=True sw_items=8`, Kaspersky active untouched).
- `Releases\AI_DevOps_Agent_Suite.exe` (`368.00 MB`, 67,103 files / 1,877 MiB uncompressed): 7-Zip SFX verified (`Everything is Ok`), all 8 portable folders + `AI_DevOps_Agent.exe` + `Launch_AI_DevOps_Agent.bat` + `relocate_suite.ps1` confirmed inside archive.
- `bin\test_dev_hub.py --tier unit`: **4/4 PASS (0 failed)**
- `bin\test_dev_hub.py --tier integration`: **24/24 PASS (0 failed)**
- `bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS (0 failed)**
