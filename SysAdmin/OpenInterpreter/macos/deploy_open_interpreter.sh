#!/usr/bin/env bash
# =============================================================================
# deploy_open_interpreter.sh - Deploy Open Interpreter on a macOS target.
#
# Idempotent installer: writes ~/.openinterpreter/config.toml from parameters
# and injects the 'ai' wrapper function into ~/.zshrc with the Ollama VRAM-flush
# (keep_alive=0) behaviour. Never stores API keys.
#
# Usage:
#   ./deploy_open_interpreter.sh [--model qwen3:32b-q4_K_M]
#                                [--base-url http://192.168.0.16:11434/v1]
#                                [--provider network_ollama]
#                                [--repair] [--uninstall]
#
# Bash 3.2+ compatible (macOS default). POSIX-safe.
# =============================================================================
set -euo pipefail

MODEL="qwen3:32b-q4_K_M"
BASE_URL="http://192.168.0.16:11434/v1"
PROVIDER="network_ollama"
PROVIDER_NAME="Network Ollama"
REPAIR=0
UNINSTALL=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --model)        MODEL="$2"; shift 2 ;;
        --base-url)     BASE_URL="$2"; shift 2 ;;
        --provider)     PROVIDER="$2"; shift 2 ;;
        --provider-name) PROVIDER_NAME="$2"; shift 2 ;;
        --repair)       REPAIR=1; shift ;;
        --uninstall)    UNINSTALL=1; shift ;;
        *) echo "Unknown arg: $1" >&2; exit 1 ;;
    esac
done

OI_HOME="${HOME}/.openinterpreter"
CONFIG_PATH="${OI_HOME}/config.toml"
SHELL_RC="${HOME}/.zshrc"
[ -f "${HOME}/.bashrc" ] && [ ! -f "${HOME}/.zshrc" ] && SHELL_RC="${HOME}/.bashrc"

echo "=== Open Interpreter macOS Deploy ==="

# -----------------------------------------------------------------------------
# Uninstall
# -----------------------------------------------------------------------------
if [[ "${UNINSTALL}" -eq 1 ]]; then
    if [[ -f "${SHELL_RC}" ]]; then
        # Remove the ai wrapper block delimited by markers.
        sed -i.bak '/# >>> oi-wrapper >>>/,/# <<< oi-wrapper <<</d' "${SHELL_RC}"
        rm -f "${SHELL_RC}.bak"
        echo "Removed 'ai' wrapper from ${SHELL_RC}."
    fi
    echo "Uninstall complete (binary left in place; remove manually if desired)."
    exit 0
fi

# -----------------------------------------------------------------------------
# config.toml
# -----------------------------------------------------------------------------
mkdir -p "${OI_HOME}"

OLLAMA_HOST="$(echo "${BASE_URL}" | sed 's#/v1$##')"

cat > "${CONFIG_PATH}" <<EOF
model_provider = "${PROVIDER}"
model = "${MODEL}"
instructions = "Communicate strictly in plain text. When asked for current information, write and execute a script to query the configured web search endpoint."
suppress_unstable_features_warning = true

[model_providers.${PROVIDER}]
name = "${PROVIDER_NAME}"
base_url = "${BASE_URL}"
wire_api = "chat"
EOF

echo "Wrote config.toml -> ${CONFIG_PATH}"

# -----------------------------------------------------------------------------
# Shell wrapper (ai function + VRAM flush)
# -----------------------------------------------------------------------------
WRAPPER="# >>> oi-wrapper >>>
ai() {
    interpreter
    printf '\nUnloading Qwen from VRAM...\n'
    curl -s -X POST '${OLLAMA_HOST}/api/generate' \
        -H 'Content-Type: application/json' \
        -d '{\"model\": \"${MODEL}\", \"keep_alive\": 0}' >/dev/null 2>&1 || true
    printf 'VRAM unloaded.\n'
}
# <<< oi-wrapper <<<"

if [[ -f "${SHELL_RC}" ]] && grep -q ">>> oi-wrapper >>>" "${SHELL_RC}"; then
    if [[ "${REPAIR}" -eq 1 ]]; then
        # Replace existing marker block.
        python3 - "${SHELL_RC}" "${WRAPPER}" <<'PYEOF'
import sys
path, wrapper = sys.argv[1], sys.argv[2]
with open(path, "r", encoding="utf-8") as fh:
    text = fh.read()
start = text.index("# >>> oi-wrapper >>>")
end = text.index("# <<< oi-wrapper <<<") + len("# <<< oi-wrapper <<<")
text = text[:start] + wrapper + text[end:]
with open(path, "w", encoding="utf-8") as fh:
    fh.write(text)
PYEOF
        echo "Updated 'ai' wrapper in ${SHELL_RC}."
    else
        echo "'ai' wrapper already present; use --repair to overwrite."
    fi
else
    printf '\n%s\n' "${WRAPPER}" >> "${SHELL_RC}"
    echo "Injected 'ai' wrapper into ${SHELL_RC}."
fi

echo "=== Deploy complete ==="