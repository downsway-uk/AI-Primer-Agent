# First-Run Setup: Project Type First -> Target Project Folder -> Auto Core & 3rd-Party Software

## 1. Goal
Update `AI_Primer_Agent.exe` First-Run Setup so users begin by selecting the **Project Type** from a dropdown and specifying the **Target Project Folder**, with required **Core** and **3rd-Party** software determined automatically from the chosen Project Type.

## 2. Changes Made
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_setup_ui.py`:
  - Added `SETUP_PROJECT_TYPES`, `PROJECT_TYPE_CORE_COMPONENTS`, `PROJECT_TYPE_3RDPARTY_COMPONENTS`, `components_for_project_type()`, and `describe_project_type_requirements()`.
  - Reordered Step 1 of `SetupWizardApp` to: **1. Project Type \*** (readonly dropdown) → **2. Target Project Folder \*** (entry + Browse) → **Portable App Folder** (synced default, independently browsable) → live plain-English auto-selection summary → clearly labeled `Core Software` and `3rd-Party Software` panes.
  - Selecting a Project Type automatically selects the exact Core + 3rd-Party software (and choosing `Deploy LocalLLM & Download Model` in Step 2 automatically checks `LocalLLM Engine`).
  - Added `--project-type` and `--project-dir` CLI options to `run_setup_wizard()` and forwarded chosen Project Type & Target Project Folder into `finalize_default_root_project()`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\hub_llm_discovery.py`:
  - Extended `initialize_default_root_project()` with `project_type` and `project_dir` parameters, scaffolding the Target Project Folder with the chosen Project Type and persisting `last_project_dir` and `last_topic` in `Data\state.json`.
- `C:\Development\AI\AI Agents\AI Primer Agent\bin\test_dev_hub.py`:
  - Added `TEST-15` assertions verifying `components_for_project_type()`, `SetupWizardApp` row ordering (`Project Type` row 0, `Target Project Folder` row 1), dynamic auto-selection across Project Types, and `finalize_default_root_project()` persistence for custom Project Type + Target Project Folder.

## 3. Verification Results
- `Scripts\build_exe.ps1` (`bin\test_dev_hub.py --offline-only`): **15/15 PASS (0 failed)**; rebuilt `AI_Primer_Agent.exe` (`16.78 MB`).
- Frozen smoke tests (`--smoke-test` + `--setup --project-type "WordPress & Websites" --smoke-test`): **PASS**.
- `Scripts\sync_to_github.ps1`: Synced to `C:\Development\GitHub\AI-Primer-Agent`; pre-push secret/large-file audit **PASS**.

## 4. Follow-Up Refinements
- **Removed superfluous `Portable App Folder` row (`bin\hub_setup_ui.py`):** Step 1 now shows strictly **1. Project Type \*** and **2. Target Project Folder \*** while keeping `self.dir_var` internal to `AI_Primer_Agent.exe`'s own execution directory.
- **Added `Use Existing LocalLLM` option (`bin\hub_portable_llm.py`, `bin\hub_setup_ui.py`):**
  - Added `<AppRoot>\Data\local_llm_path.txt` pointer support in `portable_llm_dir()`, standalone-folder discovery in `llama_server_exe()` / `models_dir()`, and `inspect_existing_local_llm_dir()` / `configure_existing_local_llm_dir()`.
  - Positioned **`Use Existing LocalLLM`** directly before **`Deploy LocalLLM & Download Model`** (both as a Step 2 radio option that launches a folder dialog and as a **`Use Existing LocalLLM...`** button right before **`Deploy LocalLLM & Download`**), automatically locating `llama-server.exe` + `.gguf` models, unchecking redundant `LocalLLM Engine` download in Step 1, and configuring `LLM 1` to use the user's selected existing LocalLLM without copying models.
  - Verified via `TEST-15` in `bin\test_dev_hub.py`, `Scripts\build_exe.ps1` (**15/15 PASS**), frozen smoke tests, and `Scripts\sync_to_github.ps1` (**PASS**).
- **Matched First-Run Setup `Project Type` to Project Explorer (`bin\hub_setup_ui.py`, `bin\hub_llm_discovery.py`):**
  - Replaced flat legacy types with Project Explorer's exact 2-level taxonomy: high-level `Project Type *:` (`IT Services`, `Software Application`, `WordPress & Websites` + **`+`** Add Custom Project Type button) and 3-column **`Project Focus Areas:`** checkboxes (`proj.list_subcategories_for_type()`).
  - Derived required Core & 3rd-Party software directly from `proj.resolve_subcategory_bundle()` so changing `Project Type` or toggling any `Project Focus Area` checkbox updates software checkboxes live.
  - Persisted `project_type`, `subcategories`, and `custom_project_types` into `Data\hub.db` so Project Explorer opens with the exact same configuration.
  - Verified via `TEST-15` (`Scripts\build_exe.ps1` **15/15 PASS**), frozen smoke tests (`llama_flags=7`), and `Scripts\sync_to_github.ps1` (**PASS**).
- **Automatic Existing-Software Detection & Protection Across All Project Types (`bin\hub_setup_ui.py`, `bin\hub_llm_discovery.py`):**
  - Added `detect_existing_software(app_root, project_dir, include_system=True)` scanning 3 scopes (`Portable`, `Target Project Folder`, `Workstation System`) across all Project Types (`XAMPP`, `WP-CLI`, `Git`, `GitHub CLI`, `Node.js`, `OpenSSH`, `Excel CLI`, `LocalLLM`) while keeping app-isolated components (`Cline`, `Thonny`, Node MCP bridges) safely inside `<AppRoot>\Software\`.
  - Automatically re-scans on every Project Type, Focus Area, or Target Project Folder change, unchecks already-configured tools (`Found (Project)` / `Found (System)` / `Installed`), prevents `resolve_install_plan(..., skip_ids=...)` and `run_setup_install(..., protect_existing=True)` from re-installing existing dependencies, and displays a centered pre-install confirmation dialog (`build_install_confirmation_summary()`) listing reused tools, missing installs, conflict warnings on manual overrides, and project-folder non-overwrite protection.
  - Persists discovered existing tool paths into `Data\hub.db` (`detected_tools_json`).
  - Verified via `TEST-15` across `WordPress & Websites` (existing `xampp`/`wp-cli`/`.clinerules`/`wp-config.php`), `Software Application` (`ExcelCLI`), and live preview against `C:\Development\WordPress`; `Scripts\build_exe.ps1` **15/15 PASS** (`16.81 MB`).
- **Progressive Step 1 → Step 2 → Launch Gating, Zero Scrollbar & Rationalised Step 2 (`bin\hub_setup_ui.py`):**
  - Removed the vertical `Canvas`/`Scrollbar` wrapper around Step 1 & Step 2 and compacted the log area (`height=5`) so the entire wizard fits cleanly with zero vertical scrollbar.
  - Rationalised Step 2 down to strictly **2 compact rows per mode** + one unified **`2. Configure / Deploy AI Model`** button (`self.step2_apply_btn`).
  - Added `_sync_step_gating()`: Step 2 stays disabled until Step 1 core tools (`Python/Thonny`, `Node.js`, `Cline`) are present; **`Launch AI Primer Agent`** stays disabled until BOTH Step 1 and Step 2 are complete.
  - Verified via `TEST-15`, `Scripts\build_exe.ps1` (**15/15 PASS**, `16.81 MB`), frozen smoke tests (`llama_flags=7`), and `Scripts\sync_to_github.ps1` (**PASS**).
- **Added `All Services` Project Type Option (`bin\hub_setup_ui.py`, `bin\hub_llm_discovery.py`):**
  - Added `ALL_SERVICES_PROJECT_TYPE = "All Services"` to `SETUP_PROJECT_TYPES` and `list_setup_project_types()`, showing all 3 supported Project Types (`IT Services`, `Software Application`, `WordPress & Websites`) checked under `Project Focus Areas`, aggregating all Core + 3rd-Party software packs across every supported Project Type (while still protecting already-installed workstation/project tools), and supplementing all supported Project Types' connectors/rules during project initialization.
  - Verified via `TEST-15`, `Scripts\build_exe.ps1` (**15/15 PASS**, `16.81 MB`), frozen smoke tests, and `Scripts\sync_to_github.ps1` (**PASS**).
- **Fixed Install Target to Always Use User's Target Project Folder (`bin\hub_setup_ui.py`):**
  - Unified `self.dir_var = self.project_dir_var` so Step 1 staging/downloads (`Software\`, `Templates\`, `Skills\`, `SysAdmin\`, `Data\hub.db`, and copied `AI_Primer_Agent.exe`) and Step 2 LLM configuration go strictly into the user's chosen **Target Project Folder** — leaving the download folder (`Downloads`) untouched.
  - Updated `detect_existing_software()` with `_is_installed_in_software_dir()` so existing project tools directly inside the Target Project Folder (e.g. `C:\Development\WordPress\xampp`) still show `Found (Project)` and stay untouched when `target_dir == project_dir`.
  - Clicking **Launch AI Primer Agent** automatically starts `<TargetProjectFolder>\AI_Primer_Agent.exe` and exits the downloaded copy cleanly.
  - Verified via `TEST-15` (simulated `Downloads` folder stays empty of `Software\`/`Data\`), `Scripts\build_exe.ps1` (**15/15 PASS**, `16.81 MB`), frozen smoke tests (`llama_flags=7`), and `Scripts\sync_to_github.ps1` (**PASS**).
- **Read-Only Checked `[x]` Found Software & Update-Only Upgrades (`bin\hub_setup_ui.py`):**
  - Every already-installed/found component (`Installed`, `Found (Project)`, `Found (System)`) now remains checked (`True`) and read-only (`state="disabled"`) on the First-Run Setup form so the user cannot unselect it via the form.
  - `run_setup_install()` and `build_install_confirmation_summary()` strictly never overwrite `Found (Project)`, `Found (System)`, or up-to-date portable `Installed` components — updating portable components only when an upstream update is available (`update_available_ids`, checked quietly in the background via `hub_installer.check_updates()`, badged `Update Avail.`).
  - Verified via `TEST-15` (checked + `disabled` assertions on found software, zero overwrites on up-to-date portable tools, updates allowed when `update_available_ids` specifies an update), `Scripts\build_exe.ps1` (**15/15 PASS**, `16.81 MB`), frozen smoke tests (`llama_flags=7`), and `Scripts\sync_to_github.ps1` (**PASS**).
- **Added Simple Project-Type-Specific Step 3 — Administrator / Developer Access (`bin\hub_setup_ui.py`, `bin\test_dev_hub.py`):**
  - Added compact **Step 3** (`save_step3_access_config()`, `_build_step3_ui()`, `_sync_step3_ui()`, `_apply_step3_access()`, `_skip_step3()`), automatically **hidden** when `Project Type == "All Services"` (so Launch unlocks directly after Step 2) and shown for specific Project Types with progressive gating (`Step 1` → `Step 2` → `Step 3 Save/Skip` → `Launch AI Primer Agent`):
    - **`WordPress & Websites`** (3 compact rows): Web Server `Site URL / Host:Port`, `Website Source Folder` (auto-detecting `WebSites` / `xampp\htdocs` + `Browse...`), `WP Admin User / Pass (DPAPI)`, `Novamira URL / Token (DPAPI)`, and LAMP `DB Host:Port / Name` + `DB User / Pass (DPAPI)`.
    - **`IT Services`** (2 compact rows): `Target Host / IP`, `Protocol / Port` (`Localhost`, `WinRM :5985`, `OpenSSH :22`, `RDP :3389`), and `Admin Username / Password (DPAPI)`.
    - **`Software Application` / Custom** (2 compact rows): `Source Code Folder`, `Code Editor / IDE`, optional `Dev Server / DB URL`, and `Dev Token / Pass (DPAPI)`.
  - Persists non-secret metadata & child services (`Web Server`, `LAMP / Database`, `Website Source Folder`, remote target) into `<TargetProjectFolder>\Data\hub.db`, encrypts **all** passwords/tokens strictly in per-user Windows DPAPI (`Data\vault.dpapi`, zero plaintext on disk), and fits cleanly within `999px` height (no vertical scrollbar).
  - Verified via `TEST-15` (Step 3 hidden on `All Services`, dynamic pane swap across all Project Types, zero plaintext secret bytes in `hub.db`, DPAPI round-trip verification, `Skip for Now`), `Scripts\build_exe.ps1` (**15/15 PASS**, `AI_Primer_Agent.exe` `16.82 MB`), clean-folder + workspace-root frozen smoke tests, and `Scripts\sync_to_github.ps1` (**PASS**, 0 secrets).
- **Added Step 3 Auto-Discovery from Web Server / LAMP / WordPress / Project Configs & LLM 1–Only Post-Setup Listing (`bin\hub_access_discovery.py`, `bin\hub_setup_ui.py`, `bin\hub_db.py`, `bin\hub_llm_discovery.py`, `bin\dev_hub.py`, `Scripts\build_exe.ps1`, `bin\test_dev_hub.py`):**
  - Created read-only `bin\hub_access_discovery.py` (`discover_step3_access_defaults()`): automatically parses Apache/XAMPP (`httpd.conf`, `httpd-vhosts.conf`), Nginx (`nginx.conf`, `conf.d/*.conf`), MySQL/MariaDB (`my.ini`/`my.cnf`), PHP (`php.ini`), `wp-config.php` (`DB_NAME`, `DB_USER`, `DB_HOST`, `DB_PASSWORD` [masked in memory only, never logged], `WP_HOME`/`WP_SITEURL`), Novamira plugin presence (`<site_url>/wp-json/novamira/v1`), IT `inventory.md`/`.ssh/config`, and Software `src/`/IDE/`.env`/`manage.py`/`package.json`. Added `Auto-Detect` button in Step 3 and automatic re-scan when browsing `Website Source Folder`.
  - Live read-only check against `C:\Development\WordPress` auto-populated `https://localhost:8001/ct_dev/`, `C:\Development\WordPress\xampp\htdocs`, `127.0.0.1:3306`, `ct_dev`, `root`, and `https://localhost:8001/ct_dev/wp-json/novamira/v1` (`httpd-vhosts.conf (:8001), my.ini (:3306), wp-config.php (5 site(s)), Novamira plugin`).
  - Updated `hub_db.load_llm_slots()` to seed `DEFAULT_LLM_SLOTS` ONLY when the `llms` table is empty (never re-seeding unconfigured LLM 2 / LLM 3 once LLM 1 exists), added `hub_db.delete_llm_slots_above(1)` invoked by `hub_llm_discovery.configure_primary_llm_slot()` during First-Run Setup, updated `dev_hub._apply_console_llm_change()` to upsert new slots cleanly, and added `+ Add LLM 2/3...` to the Console `Enable / Disable Models` submenu so users can still add extra LLMs later while only LLM 1 is listed on first run.
  - Verified via `TEST-15`, `Scripts\build_exe.ps1` (**15/15 PASS**, `44` modules compiled, `AI_Primer_Agent.exe` `16.84 MB`), clean-folder + workspace-root frozen smoke tests, and `Scripts\sync_to_github.ps1` (**PASS**, 0 secrets).


