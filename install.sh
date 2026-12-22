#!/usr/bin/env bash
# One-command macOS & Linux installer for AI Primer Agent
#   curl -fsSL https://raw.githubusercontent.com/downsway-uk/AI-Primer-Agent/main/install.sh | bash
set -euo pipefail

REPO_URL="https://github.com/downsway-uk/AI-Primer-Agent.git"
INSTALL_DIR="${HOME}/AI-Primer-Agent"
NO_LAUNCH=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dir)
            shift
            [ "$#" -gt 0 ] || { echo "Error: --dir requires a path." >&2; exit 2; }
            INSTALL_DIR="$1"
            ;;
        --no-launch) NO_LAUNCH=1 ;;
        -h|--help)
            echo "Usage: install.sh [--dir <path>] [--no-launch]"
            exit 0
            ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

OS_NAME="$(uname -s)"
case "$OS_NAME" in
    Darwin) PLATFORM="macos" ;;
    Linux)  PLATFORM="linux" ;;
    *)
        echo "Unsupported OS '$OS_NAME'. On Windows 11, run install.ps1 or download AI_Primer_Agent.exe." >&2
        exit 1
        ;;
esac

echo ""
echo "=== AI Primer Agent Installer (${PLATFORM}) ==="
echo "Repository : https://github.com/downsway-uk/AI-Primer-Agent"
echo "Install Dir: ${INSTALL_DIR}"
echo ""

print_prereq_hint() {
    echo "" >&2
    echo "Install missing prerequisites and re-run:" >&2
    if [ "$PLATFORM" = "macos" ]; then
        echo "  brew install git python@3.12 python-tk@3.12 node" >&2
    elif command -v apt-get >/dev/null 2>&1; then
        echo "  sudo apt-get update && sudo apt-get install -y git python3 python3-venv python3-tk nodejs npm" >&2
    elif command -v dnf >/dev/null 2>&1; then
        echo "  sudo dnf install -y git python3 python3-tkinter nodejs npm" >&2
    elif command -v pacman >/dev/null 2>&1; then
        echo "  sudo pacman -S --needed git python tk nodejs npm" >&2
    else
        echo "  Install git, python3 (with tkinter & venv), and nodejs/npm." >&2
    fi
}

echo "[1/5] Checking prerequisites (git, python3 + tkinter, node/npm)..."
MISSING=0
for tool in git python3 node npm; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "  [MISSING] $tool not found in PATH." >&2
        MISSING=1
    fi
done
if [ "$MISSING" -eq 0 ] && ! python3 -c "import tkinter, venv" >/dev/null 2>&1; then
    echo "  [MISSING] Python 3 tkinter or venv module is not installed." >&2
    MISSING=1
fi
if [ "$MISSING" -ne 0 ]; then
    print_prereq_hint
    exit 1
fi
echo "  [OK] $(python3 --version), node $(node --version), $(git --version)"

echo "[2/5] Downloading AI Primer Agent from GitHub..."
if [ -d "${INSTALL_DIR}/.git" ]; then
    git -C "${INSTALL_DIR}" pull --ff-only
else
    mkdir -p "$(dirname "${INSTALL_DIR}")"
    git clone --depth 1 "${REPO_URL}" "${INSTALL_DIR}"
fi
touch "${INSTALL_DIR}/.portable_install"

echo "[3/5] Setting up isolated Python environment (Software/venv)..."
VENV_DIR="${INSTALL_DIR}/Software/venv"
mkdir -p "${INSTALL_DIR}/Software"
[ -x "${VENV_DIR}/bin/python" ] || python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/python" -m pip install --upgrade --quiet pip
if [ -f "${INSTALL_DIR}/requirements.txt" ]; then
    "${VENV_DIR}/bin/python" -m pip install --quiet -r "${INSTALL_DIR}/requirements.txt"
else
    "${VENV_DIR}/bin/python" -m pip install --quiet "customtkinter>=5.2.2"
fi

echo "[4/5] Installing isolated Cline CLI (Software/Cline)..."
CLINE_DIR="${INSTALL_DIR}/Software/Cline"
mkdir -p "${CLINE_DIR}"
if [ ! -x "${CLINE_DIR}/node_modules/.bin/cline" ]; then
    npm --prefix "${CLINE_DIR}" install --no-audit --no-fund cline
fi

echo "[5/5] Creating native launcher..."
LAUNCHER="${INSTALL_DIR}/ai-primer-agent.sh"
cat > "${LAUNCHER}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd "${INSTALL_DIR}"
exec "${VENV_DIR}/bin/python" "${INSTALL_DIR}/bin/dev_hub.py" "\$@"
EOF
chmod +x "${LAUNCHER}"
mkdir -p "${HOME}/.local/bin"
ln -sf "${LAUNCHER}" "${HOME}/.local/bin/ai-primer-agent"

if [ "$PLATFORM" = "macos" ]; then
    CMD_FILE="${INSTALL_DIR}/AI Primer Agent.command"
    cp "${LAUNCHER}" "${CMD_FILE}"
    chmod +x "${CMD_FILE}"
    APP_BUNDLE="${HOME}/Applications/AI Primer Agent.app"
    mkdir -p "${APP_BUNDLE}/Contents/MacOS"
    cat > "${APP_BUNDLE}/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>AI Primer Agent</string>
<key>CFBundleDisplayName</key><string>AI Primer Agent</string>
<key>CFBundleIdentifier</key><string>uk.downsway.ai-primer-agent</string>
<key>CFBundleVersion</key><string>1.0</string>
<key>CFBundleExecutable</key><string>launcher</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
PLIST
    cat > "${APP_BUNDLE}/Contents/MacOS/launcher" <<EOF
#!/usr/bin/env bash
exec "${LAUNCHER}" "\$@"
EOF
    chmod +x "${APP_BUNDLE}/Contents/MacOS/launcher"
    echo "  [OK] macOS app launcher created: ${APP_BUNDLE}"
else
    DESKTOP_DIR="${HOME}/.local/share/applications"
    mkdir -p "${DESKTOP_DIR}"
    cat > "${DESKTOP_DIR}/ai-primer-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AI Primer Agent
Comment=Portable AI Workspace for IT Administration & Small Projects
Exec=${LAUNCHER}
Path=${INSTALL_DIR}
Terminal=false
Categories=Development;Utility;
EOF
    chmod +x "${DESKTOP_DIR}/ai-primer-agent.desktop"
    echo "  [OK] Linux desktop launcher created: ${DESKTOP_DIR}/ai-primer-agent.desktop"
fi

echo ""
echo "Installation complete! Launch anytime with: ${LAUNCHER}"
if [ "$NO_LAUNCH" -eq 0 ]; then
    echo "Launching AI Primer Agent..."
    nohup "${LAUNCHER}" >/dev/null 2>&1 &
fi
