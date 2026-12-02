# Deployment (VPS + domain + HTTPS + TURN)

The server must be publicly reachable; the phone and the host browser only make outbound connections to it.

## 1. Requirements
* A small Linux VPS (1 vCPU / 1–2 GB RAM is enough) with a **public IPv4**.
* A domain/subdomain, e.g. `hostlink.example.com`, with an **A record** pointing to the VPS IP (AAAA too if you have IPv6).
* Docker Engine + Compose plugin (`curl -fsSL https://get.docker.com | sh`).
* Firewall open: `80/tcp`, `443/tcp`, `443/udp`, `3478/tcp+udp`, `5349/tcp`, `49160-49200/udp` (TURN relay ports).
  Example (ufw): `ufw allow 80,443/tcp; ufw allow 443/udp; ufw allow 3478; ufw allow 5349/tcp; ufw allow 49160:49200/udp`.

## 2. Install
```bash
sudo mkdir -p /opt/hostlink && sudo chown $USER /opt/hostlink
git clone <your repo> /opt/hostlink && cd /opt/hostlink/HOSTLINK
cp infrastructure/.env.example infrastructure/.env
# generate secrets (needs python3 + cryptography locally, or run later inside the backend container)
python3 -m venv /tmp/hl && /tmp/hl/bin/pip install -q cryptography pydantic-settings
(cd backend && /tmp/hl/bin/python -c "import secrets;from cryptography.fernet import Fernet;print('HOSTLINK_JWT_SECRET='+secrets.token_urlsafe(48));print('HOSTLINK_DATA_KEY='+Fernet.generate_key().decode());print('HOSTLINK_TURN_SECRET='+secrets.token_urlsafe(32))")
nano infrastructure/.env   # domain, e-mail, PUBLIC_IP, POSTGRES_PASSWORD, the three secrets, admin user/password
docker compose -f infrastructure/docker-compose.yml --env-file infrastructure/.env up -d --build
```
Caddy requests the Let's Encrypt certificate on first start (ports 80/443 must be reachable). Check:
```bash
curl https://hostlink.example.com/healthz
docker compose -f infrastructure/docker-compose.yml --env-file infrastructure/.env logs -f backend
```
Open `https://hostlink.example.com`, sign in with `HOSTLINK_ADMIN_USER` / `HOSTLINK_ADMIN_PASSWORD`.
Extra users: dashboard → Users, or `docker compose … exec backend python -m app.cli create-user alice --role operator`.

## 3. What runs
| Service | Purpose | Persistence |
|---|---|---|
| `web` (Caddy) | HTTPS certificates (auto-renew), reverse proxy for `/api`, `/ws` (WSS), static dashboard, security headers | `caddy_data` volume |
| `backend` | FastAPI app, 1 worker, JSON logs to stdout, health check | `files` volume (transfers) |
| `db` | PostgreSQL 16 | `pgdata` volume |
| `redis` | rate-limit counters | none (ephemeral) |
| `turn` | coturn STUN/TURN with time-limited credentials, host networking | none |

All services use `restart: unless-stopped`, so they come back after crashes and reboots (Docker starts on boot).
Optionally install `infrastructure/deployment/hostlink.service` to manage the stack with systemd.

## 4. Monitoring & logging
* Liveness `GET /healthz`, readiness `GET /readyz` (DB). `infrastructure/deployment/healthcheck.sh <domain>` from cron or any uptime monitor.
* Prometheus metrics at `http://backend:8000/metrics` inside the Docker network (blocked publicly by Caddy).
* Logs: `docker compose … logs` (JSON lines; ship them with your preferred collector). Audit trail in the `audit_log` table and in the dashboard.
* Backups: `infrastructure/deployment/backup.sh` (pg_dump, 14-day retention) via cron. Also back up `infrastructure/.env`
  — without `HOSTLINK_DATA_KEY` devices must be paired again.

## 5. Updating
```bash
cd /opt/hostlink && git pull && cd HOSTLINK
docker compose -f infrastructure/docker-compose.yml --env-file infrastructure/.env up -d --build
```
Devices reconnect automatically (backoff ≤ 60 s). Tables are created automatically; there are no migrations yet
(introduce Alembic before changing models in production).

## 6. Without Docker (dev / small setups)
```bash
cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export HOSTLINK_DATABASE_URL=postgresql+asyncpg://hostlink:pw@localhost/hostlink HOSTLINK_PUBLIC_URL=https://hostlink.example.com \
       HOSTLINK_ENV=production HOSTLINK_JWT_SECRET=… HOSTLINK_DATA_KEY=… HOSTLINK_TURN_URLS=turn:hostlink.example.com:3478 \
       HOSTLINK_TURN_SECRET=… HOSTLINK_TRUST_PROXY_HEADERS=true
uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers
```
Put any TLS reverse proxy in front that supports WebSockets (Caddy/nginx) and serve `dashboard/dist`.

## 7. Configuration reference (`HOSTLINK_*`)
`ENV`, `PUBLIC_URL`, `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`, `JWT_TTL_MINUTES` (480), `DATA_KEY`, `PAIRING_TTL_SECONDS` (600),
`SESSION_MAX_MINUTES` (60), `SESSION_REQUEST_TIMEOUT_SECONDS` (60), `COMMAND_TIMEOUT_SECONDS` (30),
`HEARTBEAT_INTERVAL_SECONDS` (25), `HEARTBEAT_GRACE_SECONDS` (75), `CLOCK_SKEW_SECONDS` (300), `LOGIN_RATE`, `REGISTER_RATE`,
`API_RATE`, `DEVICE_MSG_RATE` (+ `_WINDOW_SECONDS`), `FILE_STORAGE_DIR`, `MAX_FILE_BYTES` (200 MB), `TURN_URLS`, `TURN_SECRET`,
`TURN_TTL_SECONDS` (3600), `STUN_URLS`, `CORS_ORIGINS`, `TRUST_PROXY_HEADERS`, `BOOTSTRAP_ADMIN_USER/PASSWORD`, `LOG_LEVEL`, `LOG_JSON`.
See `backend/app/config.py`.

## 8. Testing across networks
1. Deploy as above. 2. Put the phone on **mobile data** (Wi-Fi off) and open the dashboard from a different network.
3. Pair, start a session, start screen view. The stats bar shows the ICE route: `host`/`srflx` = direct, `relay (TURN)` = via coturn.
4. Tick **Force TURN relay** before starting the view to prove the relay path works (important for CGNAT mobile networks).
5. Toggle airplane mode for a few seconds during a session: the phone reconnects and re-offers the stream.
