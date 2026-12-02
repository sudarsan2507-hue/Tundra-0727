#!/usr/bin/env bash
# External uptime check (cron every 5 min). Exits non-zero and prints why if the host is unhealthy.
set -euo pipefail
URL="https://${1:?usage: healthcheck.sh <domain>}"
curl -fsS --max-time 10 "$URL/healthz" >/dev/null || { echo "HOSTLINK $URL/healthz failed"; exit 1; }
curl -fsS --max-time 10 "$URL/readyz"  >/dev/null || { echo "HOSTLINK database not ready"; exit 1; }
