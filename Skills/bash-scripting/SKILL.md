---
name: bash-scripting
description: Default non-Windows (Linux/macOS/Unix) host/target scripting skill for writing clean, compact, succinct POSIX/Bash scripts, systemd/launchctl/cron automation, and safe SSH diagnostics with bash -n validation.
license: MIT
---

# Bash Scripting (Default Non-Windows Host & Target Skill)

Use **Bash** (`bash` / POSIX `sh`) as the default scripting tool for all **non-Windows** hosts and targets (**Linux**, **macOS**, **BSD/Unix**, and Linux containers).

## 1. Coding Standards (Clean, Compact & Succinct)
- Keep every script **clean, compact, and succinct** — favor clear pipelines, small helper functions, and standard coreutils over bloated boilerplate.
- **Strict Mode & Portability:** Start executable Bash scripts with `#!/usr/bin/env bash` and `set -euo pipefail` (use `#!/bin/sh` + `set -eu` when pure POSIX portability is required).
- **Safe Quoting & Cleanup:** Always double-quote variable expansions (`"${var}"`), prefer `[[ ... ]]` in Bash, use `mktemp` + `trap cleanup EXIT` for temporary files, and avoid parsing `ls` output.
- **Output Discipline:** Truncate diagnostic output at the source (`| head -n 60`, `| tail -n 80`, `--no-pager`) and never echo secrets, tokens, or private keys.

## 2. Common Linux & macOS Operations (Read-Only First)
- **Linux System & Logs:** `uname -a`, `systemctl --failed --no-pager`, `journalctl -p err..emerg -n 60 --no-pager`, `ss -tulpn | head -n 40`, `ip -br addr`, `df -h`.
- **macOS System & Logs:** `sw_vers`, `launchctl list | head -n 40`, `log show --last 30m --predicate 'messageType >= 16' --style compact | tail -n 60`, `lsof -iTCP -sTCP:LISTEN -nP | head -n 40`.
- **Remote Execution (Zero-Key DPAPI SSH):** Use `SysAdmin\bin\sysadmin-run.ps1 -Target <alias> -Command "<bash>"` or `SysAdmin\Linux\connect_linux_ssh.ps1` / `SysAdmin\MacOS\connect_macos_ssh.ps1`; never modify `~/.ssh/authorized_keys` on temporary client machines.
- **Safe Config & Service Changes:** Back up `/etc/...` first, validate syntax (`nginx -t`, `apachectl configtest`, `sshd -t`, `visudo -c`), then reload via `systemctl reload` / `launchctl` and verify post-change health.

## 3. Mandatory Verification Gate
- **Syntax Check (Required after every `.sh` edit):**
  ```bash
  bash -n path/to/script.sh
  ```
- **Lint & Tests:** Run `shellcheck path/to/script.sh` (when installed) and any `bats` / unit test scripts before declaring completion.
