#!/usr/bin/env bash
# Full-stack test of HOSTLINK for laptop: backend + dashboard + the real laptop program on a
# virtual X screen (Xvfb) + headless Chromium controlling it. Checks the picture arrives and
# that clicks, right clicks and typing really reach an app on that screen.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."
PY="${PYTHON:-python3}"
AGENT_PY="${AGENT_PYTHON:-$PY}"  # needs tkinter + desktop-agent/requirements.txt
WORK="$(mktemp -d)"; OUT="${OUT_DIR:-$WORK}"; mkdir -p "$OUT"
PORT=8766; DISP=:97
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill -- -"$p" 2>/dev/null || kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT
set -m
Xvfb $DISP -screen 0 1280x720x24 -nolisten tcp > "$WORK/xvfb.log" 2>&1 & PIDS+=($!)
sleep 1
export HOSTLINK_DATABASE_URL="sqlite+aiosqlite:///$WORK/e2e.db" HOSTLINK_PUBLIC_URL="http://127.0.0.1:$PORT"
export HOSTLINK_JWT_SECRET="e2e-$(head -c 24 /dev/urandom | base64)" HOSTLINK_DATA_KEY="e2e-data-key"
export HOSTLINK_BOOTSTRAP_ADMIN_USER=admin HOSTLINK_BOOTSTRAP_ADMIN_PASSWORD=admin-password-123 HOSTLINK_STUN_URLS="" HOSTLINK_FILE_STORAGE_DIR="$WORK/files"
(cd "$ROOT/backend" && exec $PY -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --log-level warning > "$WORK/backend.log" 2>&1) & PIDS+=($!)
(cd "$ROOT/dashboard" && HOSTLINK_BACKEND="http://127.0.0.1:$PORT" exec npx vite --port 5174 --strictPort > "$WORK/vite.log" 2>&1) & PIDS+=($!)
for i in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && curl -sf http://127.0.0.1:5174 >/dev/null && break; sleep 0.5; done
DISPLAY=$DISP $AGENT_PY "$HERE/desktop_target.py" "$WORK/target.txt" > "$WORK/target.log" 2>&1 & PIDS+=($!)
sleep 1
(cd "$ROOT/desktop-agent" && DISPLAY=$DISP exec $AGENT_PY -m hostlink_desktop --data-dir "$WORK/agent" \
   --pair-server "http://127.0.0.1:$PORT" --pair-user admin --pair-password admin-password-123 --name "Test Laptop" $( [ -n "${ASK:-}" ] || echo --trust admin ) \
   > "$WORK/agent.log" 2>&1) & PIDS+=($!)
sleep 3
cd "$HERE"
ALLOW_CMD="$AGENT_PY $HERE/desktop_click_allow.py" STOP_CMD="$AGENT_PY $HERE/desktop_click_stop.py" NODE_PATH="${NODE_PATH:-$(npm root -g)}" DASH_URL=http://127.0.0.1:5174 TARGET="$WORK/target.txt" DISPLAY=$DISP OUT_DIR="$OUT" node "${E2E_SCRIPT:-e2e-desktop.mjs}"
echo "artifacts in $OUT (logs in $WORK)"
