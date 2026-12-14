#!/usr/bin/env bash
# Rumble Mirror — one-time setup on the implementer's Muse computer.
# Installs into ~/workspace/rumble-mirror (override with $1).
# Idempotent: safe to re-run after a Muse VM replacement to re-establish
# the runtime (state, config and browser profile live in the install dir
# and survive; only processes/packages need restoring).
set -euo pipefail

INSTALL_DIR="${1:-$HOME/workspace/rumble-mirror}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[setup] install dir: $INSTALL_DIR"
mkdir -p "$INSTALL_DIR/data/downloads" "$INSTALL_DIR/data/previews" \
         "$INSTALL_DIR/logs" "$INSTALL_DIR/identity"

# Copy the pipeline scripts (never overwrite config.yaml or state).
for f in common.py monitor.py worker.py uploader.py reporter.py session_check.py; do
  cp "$SCRIPT_DIR/$f" "$INSTALL_DIR/$f"
done
if [ ! -f "$INSTALL_DIR/config.yaml" ]; then
  cp "$SCRIPT_DIR/../templates/config.yaml.example" "$INSTALL_DIR/config.yaml"
  echo "[setup] config.yaml created from the example — edit it before first run"
fi

# Python venv with yt-dlp, PyYAML and Playwright (+ its Chromium).
if [ ! -x "$INSTALL_DIR/venv/bin/python" ]; then
  python3 -m venv "$INSTALL_DIR/venv"
fi
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet -r "$SCRIPT_DIR/requirements.txt"
"$INSTALL_DIR/venv/bin/python" -m playwright install chromium

# System tools the pipeline shells out to. Report, don't sudo-guess:
# the Muse supervising the setup decides how to provide what's missing.
missing=0
for tool in ffmpeg ffprobe xvfb-run curl; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "[setup] MISSING system tool: $tool"
    missing=1
  fi
done
if ! command -v warp-cli >/dev/null 2>&1; then
  echo "[setup] NOTE: warp-cli (Cloudflare WARP) not found."
  echo "        WARP in proxy mode is Plan A against the YouTube bot-check."
  echo "        Try installing the official cloudflare-warp package; if the"
  echo "        environment does not allow it, the pipeline pauses and"
  echo "        reports on bot-checks instead of improvising a workaround."
fi
if ! command -v deno >/dev/null 2>&1 && [ ! -x "$INSTALL_DIR/bin/deno" ]; then
  echo "[setup] NOTE: deno (JS runtime for yt-dlp) not found — optional;"
  echo "        some YouTube formats may be missing without it."
fi

echo "[setup] done (missing system tools: $missing)"
echo "[setup] next: edit config.yaml, owner logs in to Rumble once in the"
echo "        persistent profile, then: venv/bin/python monitor.py"
