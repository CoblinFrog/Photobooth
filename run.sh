#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# macOS can restart its PTP handlers after the server starts and take the
# camera back from libgphoto2. Keep them stopped while the booth is running.
stop_ptp_handlers() {
  pkill -x PTPCamera 2>/dev/null || true
  pkill -x ptpcamera 2>/dev/null || true
  pkill -x ptpcamerad 2>/dev/null || true
}
stop_ptp_handlers
source .venv/bin/activate
uvicorn booth.app:app --host 127.0.0.1 --port 8000 &
server_pid=$!
caffeinate -dims -w "$server_pid" &
caffeinate_pid=$!

while kill -0 "$server_pid" 2>/dev/null; do
  stop_ptp_handlers
  sleep 2
done &
watchdog_pid=$!

cleanup() {
  kill "$watchdog_pid" 2>/dev/null || true
  kill "$caffeinate_pid" 2>/dev/null || true
  kill "$server_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
wait "$server_pid"
