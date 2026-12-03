# HOSTLINK

Remote assistance and management for **Android devices you own**. One HOST (a web dashboard backed by a
public server) manages many CLIENT phones over the internet — different cities, Wi-Fi or mobile data, no SIM,
Bluetooth or shared LAN needed.

```
HOSTLINK/
├── backend/          FastAPI server: REST API, HLP device channel (WSS), signalling relay, PostgreSQL, Redis
│   ├── app/{api,services,authentication,database,protocol}
│   ├── tests/        pytest (unit + end-to-end against a live server)
│   └── tools/        Python HLP device client / simulator, WebRTC simulator
├── android-client/   Kotlin app (Gradle). Packages: app, ui, services, accessibility, streaming, networking, devicemanagement
│   └── verify/       type-check + JVM test build used where the Android SDK is unavailable
├── dashboard/        React + TypeScript HOST dashboard
├── infrastructure/   docker-compose (Caddy HTTPS, PostgreSQL, Redis, coturn), Dockerfiles, systemd, backups
├── tests/            full-stack browser test (real WebRTC in headless Chromium)
└── docs/             ARCHITECTURE, PROTOCOL, API, SECURITY, ANDROID_PERMISSIONS, DEPLOYMENT
```

## What it does
* QR pairing → per-device secret (no re-registration on reconnect); revocation.
* Authenticated, MAC'd, replay-protected WSS control channel (**HLP v1**) with heartbeats, ACKs and auto-reconnect.
* Owner-approved sessions with per-capability grants, visible notification and one-tap **End session** on the phone.
* Screen view over **WebRTC** (MediaProjection) with STUN/TURN, adaptive bitrate/resolution, ICE-restart recovery.
* Remote control through an owner-enabled **AccessibilityService**: tap, long press, swipe, scroll, back/home/recents/notifications, text.
* Device info, battery, network diagnostics, storage, app list / launch / settings / APK install (with on-phone confirmation).
* File transfer both ways over HTTPS with SHA-256 verification, progress and cancellation.
* Dashboard: overview, devices, device detail, remote session view, pairing, audit log, users (RBAC).

## Quick start (local development)

Requirements: Python 3.12+, Node 20+, (optional) PostgreSQL and Redis.

```bash
# 1. backend
cd HOSTLINK/backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export HOSTLINK_BOOTSTRAP_ADMIN_USER=admin HOSTLINK_BOOTSTRAP_ADMIN_PASSWORD='change-me-please'
uvicorn app.main:app --port 8000            # SQLite by default; set HOSTLINK_DATABASE_URL for PostgreSQL

# 2. dashboard (new terminal)
cd HOSTLINK/dashboard && npm ci && npm run dev   # http://localhost:5173 (proxies /api and /ws to :8000)

# 3. a simulated device (new terminal; no phone needed)
cd HOSTLINK/backend && . .venv/bin/activate
#    dashboard → Pair device → Generate → copy the "token" value from the shown code
python -m tools.hlp_device pair --server http://127.0.0.1:8000 --token=<TOKEN> --state sim.json
python -m tools.hlp_device run --state sim.json --auto-accept
```

The Android app only talks to **HTTPS/WSS** servers, so to use a real phone deploy the server first
(next section) or put the dev server behind an HTTPS tunnel.

## Production setup (phone ↔ server ↔ dashboard across the internet)
Full guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Short version:

1. VPS with public IP, DNS A record `hostlink.example.com` → VPS, ports 80/443/3478/5349 and 49160-49200/udp open.
2. `cp infrastructure/.env.example infrastructure/.env`, fill domain, e-mail, public IP, DB password, admin
   credentials and the three secrets (`python -m app.cli gen-keys` in `backend/`).
3. `docker compose -f infrastructure/docker-compose.yml --env-file infrastructure/.env up -d --build`
4. Open `https://hostlink.example.com` and sign in.

## Build and install the Android client
1. Install **Android Studio** (Ladybug or newer, includes JDK 17 and Android SDK 35). Open `HOSTLINK/android-client`.
   Command line alternative: `cd android-client && ./gradlew assembleDebug` (needs `ANDROID_HOME`/`local.properties` with the SDK path).
2. Enable *Developer options → USB debugging* on the phone, connect it, and run the `app` configuration
   (or `adb install app/build/outputs/apk/debug/app-debug.apk`). Android 6.0+ is supported (remote tap/swipe needs 7.0+).
3. On the phone: open **HOSTLINK Client**, allow notifications, tap **Allow background reconnection**.
4. Dashboard → **Pair device** → **Generate pairing QR**. Phone → **Scan pairing QR** → confirm the server → *Paired*.
5. For remote control: Settings → Accessibility → **HOSTLINK remote control** → On
   (Android 13+: if it is greyed out, App info → ⋮ → *Allow restricted settings* first).
6. Dashboard → device → **Start remote session**. Phone: open the notification, choose what to allow, accept
   Android's screen-capture dialog. Then **Start screen view** in the dashboard.

Every manual permission is explained in [docs/ANDROID_PERMISSIONS.md](docs/ANDROID_PERMISSIONS.md).

## Running the tests
```bash
cd backend && pytest -q                                  # 24 tests (unit + live-server end-to-end)
TEST_DATABASE_URL=postgresql+asyncpg://user:pw@localhost/hostlink_test pytest -q   # same suite on PostgreSQL
cd dashboard && npm test && npm run build                # gesture mapping tests, type-check, production build
cd android-client && ./gradlew testDebugUnitTest         # Kotlin HLP crypto tests (with the Android SDK)
cd android-client/verify && ./fetch-libs.sh && gradle compileKotlin test   # no-SDK type-check of all app code + tests
pip install aiortc numpy && tests/run-browser-e2e.sh     # full stack in headless Chromium with real WebRTC
FORCE_TURN=1 tests/run-browser-e2e.sh                    # same, media forced through a local coturn relay (needs `turnserver`)
```

## What has actually been tested

Tested in this repository's build environment (Linux container, no Android device or emulator available):

| Area | How | Result |
|---|---|---|
| Backend REST: login, RBAC, users, pairing, single-use pairing codes, registration, device list/status, stats, audit | pytest against a live uvicorn server | ✅ pass (SQLite **and** PostgreSQL 16) |
| HLP: handshake, mutual auth, HMAC on every frame, bad MAC, replay, stale timestamps, unsupported version, wrong secret | pytest + Python reference device | ✅ pass |
| Heartbeats, online/offline status, reconnect without re-registration, revocation disconnect + block | pytest | ✅ pass |
| Sessions: request/accept/reject/end (both sides), capability grants enforced, commands round-trip, command allow-list | pytest | ✅ pass |
| File transfer both directions, SHA-256 verification, integrity failure, cancellation, path sanitising | pytest | ✅ pass |
| Rate limiting (memory and Redis back-ends) | pytest (+ Redis 7) | ✅ pass |
| Dashboard: type-check, unit tests, production build | tsc / vitest / vite | ✅ pass |
| Dashboard ↔ server ↔ device in a real browser: login, device list, session, **WebRTC video** (360×640 @30 fps), click→tap, drag→swipe, text, Back, device.info, disconnect | headless Chromium + aiortc simulated device | ✅ pass |
| WebRTC through **TURN** (coturn, time-limited REST credentials, relay-only policy) | same, `FORCE_TURN=1` | ✅ pass (`relay → host (TURN)`) |
| Android Kotlin code compiles against the real Android 15 framework classes + the real libwebrtc / ZXing / OkHttp jars | `android-client/verify` | ✅ compiles |
| Kotlin HLP crypto/codec is byte-compatible with the Python server (HKDF key, proofs, frame MAC, Python-made frame) | JVM unit tests | ✅ 6/6 pass |
| Docker Compose file | `docker compose config` | ✅ valid |

**Not tested here** (no physical phone, emulator, Android SDK download or Docker daemon was available — the
environment blocks `dl.google.com`/Google Maven):

* Building the APK with the Android Gradle Plugin and running the app on a device. The app code type-checks against
  the Android framework, but **resource/manifest processing, runtime behaviour, MediaProjection capture, the
  AccessibilityService gestures, foreground-service behaviour, boot/WorkManager reconnects and QR scanning on a real
  phone have not been exercised.** Expect to verify these on your phone first (steps above).
* Real cross-network operation (phone on mobile data, dashboard elsewhere) — the protocol and TURN path were tested
  over loopback only. Use the checklist in DEPLOYMENT.md §8.
* The Docker images, Caddy certificate issuance and coturn on a public VPS.

## Documentation
[Architecture](docs/ARCHITECTURE.md) · [Protocol](docs/PROTOCOL.md) · [API](docs/API.md) ·
[Security](docs/SECURITY.md) · [Android permissions](docs/ANDROID_PERMISSIONS.md) · [Deployment](docs/DEPLOYMENT.md)

Use HOSTLINK only on devices you own or are explicitly authorised to manage.
