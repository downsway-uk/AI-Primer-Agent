#!/usr/bin/env bash
# =============================================================================
# set_llm_target.sh - Change the LLM Server/Model for a local Open Interpreter.
#
# Rewrites model_provider / model / base_url in ~/.openinterpreter/config.toml.
# Supports --list (show current) and --rollback (restore config.toml.bak).
# Never stores API keys. Bash 3.2+ / POSIX-safe.
#
# Usage:
#   ./set_llm_target.sh --model llama3.1:8b --base-url http://192.168.0.20:11434/v1
#   ./set_llm_target.sh --list
#   ./set_llm_target.sh --rollback
# =============================================================================
set -euo pipefail

MODEL=""
BASE_URL=""
PROVIDER="network_ollama"
LIST=0
ROLLBACK=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --model)     MODEL="$2"; shift 2 ;;
        --base-url)  BASE_URL="$2"; shift 2 ;;
        --provider)  PROVIDER="$2"; shift 2 ;;
        --list)      LIST=1; shift ;;
        --rollback)  ROLLBACK=1; shift ;;
        *) echo "Unknown arg: $1" >&2; exit 1 ;;
    esac
done

CONFIG_PATH="${HOME}/.openinterpreter/config.toml"
BACKUP_PATH="${CONFIG_PATH}.bak"

if [[ ! -f "${CONFIG_PATH}" ]]; then
    echo "ERROR: config.toml not found at ${CONFIG_PATH}. Deploy first." >&2
    exit 1
fi

# -----------------------------------------------------------------------------
# Rollback
# -----------------------------------------------------------------------------
if [[ "${ROLLBACK}" -eq 1 ]]; then
    if [[ -f "${BACKUP_PATH}" ]]; then
        cp "${BACKUP_PATH}" "${CONFIG_PATH}"
        echo "Rolled back config.toml from backup."
    else
        echo "No backup found at ${BACKUP_PATH}."
    fi
    exit 0
fi

# -----------------------------------------------------------------------------
# List current settings
# -----------------------------------------------------------------------------
if [[ "${LIST}" -eq 1 && -z "${MODEL}" && -z "${BASE_URL}" ]]; then
    echo "Current Open Interpreter LLM settings:"
    grep -E '^(model_provider|model|base_url)\s*=' "${CONFIG_PATH}" || true
    exit 0
fi

if [[ -z "${MODEL}" || -z "${BASE_URL}" ]]; then
    echo "ERROR: --model and --base-url are required (or use --list / --rollback)." >&2
    exit 1
fi

# -----------------------------------------------------------------------------
# Apply change (backup once, then edit in place without touching the backup)
# -----------------------------------------------------------------------------
cp "${CONFIG_PATH}" "${BACKUP_PATH}"

sed -i "s|^model_provider\s*=.*|model_provider = \"${PROVIDER}\"|" "${CONFIG_PATH}"
sed -i "s|^model\s*=.*|model = \"${MODEL}\"|" "${CONFIG_PATH}"
sed -i "s|^base_url\s*=.*|base_url = \"${BASE_URL}\"|" "${CONFIG_PATH}"

echo "Updated LLM -> model=${MODEL} provider=${PROVIDER} base_url=${BASE_URL}"
echo "Previous config saved to ${BACKUP_PATH} (use --rollback to restore)."