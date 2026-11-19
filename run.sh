#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# macOS only: stop Image Capture's PTP handler so libgphoto2 can claim the camera.
pkill -f PTPCamera || true
pkill -f ptpcamera || true
source .venv/bin/activate
exec caffeinate -dims uvicorn booth.app:app --host 127.0.0.1 --port 8000
