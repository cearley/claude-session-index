#!/usr/bin/env bash
# Installs the session-indexer LaunchAgent, pointed at the real `sessions`
# entry point (fixes B11 -- the checked-in plist is a template that can't
# know your uv-tool install path ahead of time).
set -euo pipefail

SESSIONS_BIN="$(command -v sessions || true)"
if [ -z "$SESSIONS_BIN" ]; then
    echo "error: 'sessions' not found on PATH." >&2
    echo "Install it first, e.g.: uv tool install ." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATE="$SCRIPT_DIR/com.session-indexer.plist"
DEST="$HOME/Library/LaunchAgents/com.session-indexer.plist"

sed "s#__SESSIONS_BIN__#${SESSIONS_BIN}#g" "$TEMPLATE" > "$DEST"

launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"

echo "Installed: $DEST"
echo "Runs: $SESSIONS_BIN index   (every 30 minutes)"
