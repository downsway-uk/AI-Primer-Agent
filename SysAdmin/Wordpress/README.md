# IT Services - WordPress Targets

Template workspace for remote WordPress diagnostics, maintenance, and hardening over SSH (cPanel/GoDaddy or Linux VPS hosts).

## Usage
1. Ensure the host alias is defined in `%USERPROFILE%\.ssh\config` (or connect ephemerally via `..\bin\ssh-dpapi.ps1`) and listed in `..\inventory.md` for managed hosts.
2. Open this folder (or `..\SysAdmin`) in **Ai Agent Assistant** (`..\..\Ai_Agent_Assistant.exe` / `..\..\Ai_Agent_Assistant.bat`).
3. Customize `.clinerules` with site-specific webroot paths or hosting notes as needed.
4. Keep Cline terminal approval enabled for all remote SSH commands and never push local development tooling (`novamira`, `Tasks/`, `WP_ENVIRONMENT_TYPE='local'`) to live hosting.