#!/usr/bin/env bash
# Full-stack browser test: backend + dashboard (vite) + WebRTC simulated device + headless Chromium.
# Needs: python venv with backend/requirements-dev.txt + aiortc, node deps in dashboard/, playwright for node.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."
PY="${PYTHON:-python3}"
WORK="$(mktemp -d)"; OUT="${OUT_DIR:-$WORK}"; mkdir -p "$OUT"
PORT=8765
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill -- -"$p" 2>/dev/null || kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT

export HOSTLINK_DATABASE_URL="sqlite+aiosqlite:///$WORK/e2e.db" HOSTLINK_PUBLIC_URL="http://127.0.0.1:$PORT"
export HOSTLINK_JWT_SECRET="e2e-$(head -c 24 /dev/urandom | base64)" HOSTLINK_DATA_KEY="$($PY -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')"
export HOSTLINK_BOOTSTRAP_ADMIN_USER=admin HOSTLINK_BOOTSTRAP_ADMIN_PASSWORD=admin-password-123 HOSTLINK_STUN_URLS="" HOSTLINK_FILE_STORAGE_DIR="$WORK/files"
if [ -n "${FORCE_TURN:-}" ]; then
  # Local coturn with the same shared-secret (TURN REST) scheme used in production.
  export HOSTLINK_TURN_URLS="turn:127.0.0.1:3478?transport=udp" HOSTLINK_TURN_SECRET="e2e-turn-secret"
  set -m
  turnserver -n --listening-ip=127.0.0.1 --listening-port=3478 --relay-ip=127.0.0.1 --use-auth-secret \
    --static-auth-secret=e2e-turn-secret --realm=hostlink.test --allow-loopback-peers --no-tls --no-dtls \
    --no-cli --log-file=stdout > "$WORK/turn.log" 2>&1 &
  PIDS+=($!)
fi
set -m  # each background job gets its own process group so cleanup kills children too
(cd "$ROOT/backend" && exec $PY -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --log-level warning > "$WORK/backend.log" 2>&1) &
PIDS+=($!)
(cd "$ROOT/dashboard" && HOSTLINK_BACKEND="http://127.0.0.1:$PORT" exec npx vite --port 5173 --strictPort > "$WORK/vite.log" 2>&1) &
PIDS+=($!)
for i in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && curl -sf http://127.0.0.1:5173 >/dev/null && break; sleep 0.5; done

TOKEN=$(curl -sf -X POST "http://127.0.0.1:$PORT/api/v1/auth/login" -H 'content-type: application/json' -d '{"username":"admin","password":"admin-password-123"}' | $PY -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')
PAIR=$(curl -sf -X POST "http://127.0.0.1:$PORT/api/v1/pairing" -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"label":"e2e"}' | $PY -c 'import json,sys;print(json.load(sys.stdin)["token"])')
cd "$ROOT/backend"
$PY -m tools.hlp_device pair --server "http://127.0.0.1:$PORT" --token="$PAIR" --state "$WORK/sim.json" --name "WebRTC Simulator"
touch "$WORK/inputs.jsonl"
$PY -m tools.webrtc_sim_device --state "$WORK/sim.json" --input-log "$WORK/inputs.jsonl" > "$WORK/sim.log" 2>&1 &
PIDS+=($!)
sleep 1
cd "$HERE"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" INPUT_LOG="$WORK/inputs.jsonl" OUT_DIR="$OUT" node "${E2E_SCRIPT:-e2e-browser.mjs}"
echo "artifacts in $OUT (logs in $WORK)"
