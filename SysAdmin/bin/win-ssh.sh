#!/usr/bin/env bash
# Safely execute multi-line PowerShell on Windows targets over SSH via UTF-16LE Base64.
# Usage: ./bin/win-ssh.sh <ssh_alias> '<powershell_commands>'
set -euo pipefail
if [ $# -lt 2 ]; then
    echo 'Usage: ./bin/win-ssh.sh <ssh_alias> <powershell_script>' >&2
    exit 1
fi
HOST_ALIAS="$1"
PS_BODY="$2"
ENCODED=$(printf '%s' "$PS_BODY" | iconv -t UTF-16LE | base64 -w 0)
ssh "$HOST_ALIAS" "powershell -NoProfile -NonInteractive -EncodedCommand $ENCODED"
