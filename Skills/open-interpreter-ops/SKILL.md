---
name: open-interpreter-ops
description: Deploy, adopt, configure, probe, and talk to local or remote Open Interpreter instances on AI Primer Agent Workspaces (Windows, macOS, Linux) via the integrated open-interpreter MCP bridge and cross-OS SysAdmin\OpenInterpreter deploy scripts.
---

# Open Interpreter Workspace Integration & Cline Bridge

## Core Architecture
- **Authoritative Registry:** AI Primer Agent's `Data\hub.db` (`workspaces` + `llms`) is the single source of truth; zero plaintext API keys are ever written to `config.toml`, JSON, or logs.
- **Cross-OS Deploy Scripts:** Located at `<APP_ROOT>\SysAdmin\OpenInterpreter\`:
  - Windows: `windows\deploy_open_interpreter.ps1` + `bin\set_llm_target.ps1`
  - Linux: `linux\deploy_open_interpreter.sh` + `bin\set_llm_target.sh`
  - macOS: `macos\deploy_open_interpreter.sh` + `bin\set_llm_target.sh`
- **As-Is Adoption & Surgical Config Edits:** Always inspect an existing `~/.openinterpreter/config.toml` read-only first (`oi_probe_instance`). When updating an instance's LLM (`oi_configure_llm`), rewrite ONLY `model_provider`, `model`, and `[model_providers.<provider>]` with a `.bak` backup, preserving `[tui]`, `[projects]`, and `[windows]` verbatim.

## Talking to Open Interpreter from Cline (`open-interpreter` MCP)
1. **Discover / Probe:** Call `oi_list_instances` or `oi_probe_instance(host=...)` to verify Open Interpreter (`interpreter` / `interpreter.exe`) is installed and healthy on the target Workspace.
2. **Delegate Tasks Safely:** Call `oi_talk(host=..., prompt=..., os_type=..., protocol=..., readonly=true)` to run `interpreter exec <prompt>` on localhost or over SSH/WinRM on a remote Workspace.
   - Keep `readonly=true` for discovery, log interrogation, and diagnostics.
   - Pass `readonly=false` only after explicit user confirmation for changes.
   - All outputs are secret-redacted and audited to `Logs\oi_actions.jsonl`.
