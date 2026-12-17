<div align="center">

# HOSTLINK

**Remote assistance and management for Android phones you own — from anywhere.**

One web dashboard (the **HOST**) manages many Android phones (the **CLIENTS**) over the internet:
different cities, Wi-Fi or mobile data, no SIM, Bluetooth or shared Wi-Fi needed.

![Python](https://img.shields.io/badge/backend-FastAPI%20%2B%20PostgreSQL-009688)
![React](https://img.shields.io/badge/dashboard-React%20%2B%20TypeScript-61dafb)
![Kotlin](https://img.shields.io/badge/client-Android%20(Kotlin)-7f52ff)
![WebRTC](https://img.shields.io/badge/screen-WebRTC%20%2B%20TURN-orange)
![License](https://img.shields.io/badge/license-MIT-blue)

</div>

![Remote session](HOSTLINK/docs/images/remote-session.png)

---

## About

HOSTLINK is a personal remote-assistance platform, similar in spirit to TeamViewer/AnyDesk, built for an
old Android phone and any other phones you own. You can:

- 📱 **Pair** a phone once by scanning a QR code — it reconnects on its own after that.
- 🟢 **See** which phones are online, their battery, Android version, network and storage.
- 🖥️ **View the screen live** (WebRTC) and **control it** — tap, swipe, scroll, type, Back / Home / Recents.
- 🧰 **Manage** the phone: device info, network diagnostics, storage, list / open apps, install an APK.
- 📂 **Send and receive files** with integrity checks (SHA-256), progress and cancel.
- 🔒 Stay safe: the phone owner must **accept every session**, sees a notification the whole time and can
  **end it with one tap**. Everything is encrypted and written to an audit log.

> Use HOSTLINK only on devices you own or are allowed to manage.

---

## How it works

### The big picture

Both the phone and your browser make **outbound** connections to one public server, so nothing needs a
public IP except the server. The server checks who is who and relays control messages. The live screen
goes directly between phone and browser when possible, or through a TURN relay when not.

```mermaid
flowchart LR
    subgraph HOST["🖥️ HOST (any network)"]
        B["Browser<br/>React dashboard"]
    end
    subgraph VPS["☁️ Public server (VPS + domain)"]
        C["Caddy<br/>HTTPS / WSS"]
        API["FastAPI backend<br/>auth · sessions · relay"]
        DB[("PostgreSQL")]
        R[("Redis<br/>rate limits")]
        T["coturn<br/>STUN / TURN"]
        C --> API
        API --> DB
        API --> R
    end
    subgraph CLIENT["📱 CLIENT (Wi-Fi or mobile data)"]
        P["HOSTLINK Client app<br/>Kotlin"]
    end
    B -- "HTTPS + WSS<br/>commands, events" --> C
    P -- "WSS · HLP protocol<br/>signed messages" --> C
    P == "WebRTC screen video<br/>(direct, or via TURN)" ==> B
    P -. "relay if needed" .-> T
    T -. " " .-> B
```

### Pairing a phone (one time)

```mermaid
sequenceDiagram
    actor Admin
    participant D as Dashboard
    participant S as Server
    participant P as Phone app
    Admin->>D: Pair device → Generate QR
    D->>S: POST /pairing
    S-->>D: one-time code (10 min) as QR
    P->>P: Scan QR, owner confirms server
    P->>S: DEVICE_REGISTER (code + phone info)
    S-->>P: device id + secret key
    P->>P: Store secret in Android Keystore
    P->>S: Connect WSS, prove it knows the secret
    S-->>D: 🟢 Device online
```

### A remote session

```mermaid
sequenceDiagram
    actor Op as Operator
    participant D as Dashboard
    participant S as Server
    participant P as Phone
    actor Owner as Phone owner
    Op->>D: Start remote session
    D->>S: POST /sessions
    S->>P: SESSION_REQUEST
    P->>Owner: 🔔 "Remote session request"
    Owner->>P: Choose what to allow + Android screen-capture consent
    P->>S: SESSION_ACCEPT (granted list)
    S-->>D: session active
    Op->>D: Start screen view
    D->>S: stream.start
    S->>P: SCREEN_STREAM_START (+ TURN credentials)
    P-->>D: WebRTC offer / answer / ICE (through server)
    P->>D: 🎥 live screen video
    Op->>D: click / drag / type
    D->>S: input
    S->>P: REMOTE_INPUT → tap, swipe, text
    Owner->>P: "End session" (any time)
    P->>S: SESSION_END
    S-->>D: session ended
```

### Phone connection life cycle

The app keeps the connection alive and comes back by itself after network loss or a restart.

```mermaid
stateDiagram-v2
    [*] --> Connecting
    Connecting --> Authenticating: WSS open
    Authenticating --> Connected: proofs OK
    Authenticating --> AuthFailed: wrong key
    Authenticating --> Revoked: host revoked phone
    Connected --> WaitingRetry: network lost / no heartbeat
    WaitingRetry --> Connecting: backoff 1s → 60s,<br/>or new network found
    AuthFailed --> WaitingRetry: retry in 5 min
    Revoked --> [*]: pair again
```

### Safety layers

Every remote action must pass all of these checks:

```mermaid
flowchart LR
    A["Operator action"] --> B{"Signed in?<br/>JWT"}
    B -->|yes| C{"Role allows it?<br/>viewer / operator / admin"}
    C -->|yes| D{"Session active<br/>and not expired?"}
    D -->|yes| E{"Owner granted<br/>this capability?"}
    E -->|yes| F{"Phone re-checks<br/>its own settings"}
    F -->|yes| G["✅ Runs on phone<br/>+ audit log entry"]
    B -->|no| X["❌ Refused"]
    C -->|no| X
    D -->|no| X
    E -->|no| X
    F -->|no| X
```

---

## Screenshots

These are real screenshots from the automated browser test (a simulated phone streams a test pattern).

| Sign in | Dashboard |
|---|---|
| ![Login](HOSTLINK/docs/images/login.png) | ![Dashboard](HOSTLINK/docs/images/dashboard.png) |
| **Pair with a QR code** | **Devices** |
| ![Pairing QR](HOSTLINK/docs/images/pairing-qr.png) | ![Devices](HOSTLINK/docs/images/devices.png) |
| **Device details & session history** | **Audit log** |
| ![Device detail](HOSTLINK/docs/images/device-detail.png) | ![Audit log](HOSTLINK/docs/images/audit-log.png) |

---

## What's inside

| Folder | What it is | Tech |
|---|---|---|
| [`HOSTLINK/backend`](HOSTLINK/backend) | Server: REST API, phone channel, signalling relay, audit | Python, FastAPI, PostgreSQL, Redis |
| [`HOSTLINK/dashboard`](HOSTLINK/dashboard) | HOST web dashboard | React, TypeScript, Vite, WebRTC |
| [`HOSTLINK/android-client`](HOSTLINK/android-client) | CLIENT app | Kotlin, MediaProjection, AccessibilityService, WebRTC, WorkManager |
| [`HOSTLINK/infrastructure`](HOSTLINK/infrastructure) | Production deployment | Docker Compose, Caddy (auto HTTPS), coturn |
| [`HOSTLINK/docs`](HOSTLINK/docs) | Architecture, protocol, API, security, permissions, deployment | |
| [`HOSTLINK/tests`](HOSTLINK/tests) | Full-stack browser test with real WebRTC | Playwright, aiortc |

## Use it with only a phone (free)

1. **Website:** open [render.com](https://render.com) on your phone, sign in with GitHub, tap **New → Blueprint**
   and pick this repository. Type an admin password when asked, then wait for the build (about 5–10 min).
   You get a link like `https://hostlink-xxxx.onrender.com` — that is your dashboard (user `admin`).
2. **App:** download `hostlink-client.apk` from the repository's
   [**latest-apk** release](../../releases/tag/latest-apk) on the phone you want to control, and install it.
3. **Pair:** dashboard → **Pair device** → **Generate QR**; scan it with the app.
4. **Control:** open the dashboard link in Chrome on your other phone → device → **Start remote session**.

Free plan limits: the server sleeps after 15 min idle (first visit takes ~1 min), and its data is wiped on
restart, so you may need to pair again. There is no TURN relay, so if both phones are on strict mobile
networks the live screen may not connect — use Wi-Fi on one side or add a TURN server.

## Control a laptop from your phone (Windows)

1. On the laptop, download `HOSTLINK-laptop.exe` from the [**latest-desktop** release](../../releases/tag/latest-desktop)
   and open it. Windows may say "Windows protected your PC": click **More info → Run anyway** (the program is not code-signed).
2. Sign in with your HOSTLINK website account and click **Connect this laptop**.
3. On your phone: HOSTLINK app → **Open controller** → the laptop → **Start remote session**.
   The laptop asks **ALLOW** first (tick "Always allow" to skip it next time). While someone is connected a red bar
   with **Stop** stays at the top of the laptop screen.

Tap = click, hold = right click, finger drag = scroll (switch to drag with the ↕ button), plus buttons for
Alt+Tab, Start, show desktop, Esc and a ⌨ menu (copy, paste, undo, arrows…). The laptop does not go to sleep while
the program runs and, if you leave the option on, keeps running with the lid closed. Source and tests:
`HOSTLINK/desktop-agent`, `HOSTLINK/tests/run-desktop-e2e.sh`.

## Quick start

```bash
# backend
cd HOSTLINK/backend && python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
HOSTLINK_BOOTSTRAP_ADMIN_USER=admin HOSTLINK_BOOTSTRAP_ADMIN_PASSWORD='change-me-please' uvicorn app.main:app --port 8000

# dashboard (new terminal) → http://localhost:5173
cd HOSTLINK/dashboard && npm ci && npm run dev
```

For a real phone over the internet, deploy the server with Docker (HTTPS is required by the app), then
install the Android app from Android Studio. Step-by-step: **[HOSTLINK/README.md](HOSTLINK/README.md)** and
**[docs/DEPLOYMENT.md](HOSTLINK/docs/DEPLOYMENT.md)**.

## Test status

| Area | Result |
|---|---|
| Backend: pairing, auth, signed/replay-protected protocol, sessions, commands, files, roles, revoke, rate limits | ✅ 24 tests pass (SQLite + PostgreSQL) |
| Dashboard in Chromium: login → session → **live WebRTC video** → tap / swipe / text / Back → disconnect | ✅ pass |
| WebRTC forced through **TURN** relay | ✅ pass |
| Android code compiles against Android 15 framework; Kotlin ↔ Python crypto match | ✅ pass |
| APK on a real phone, real cross-city networks, Docker on a VPS | ⏳ not tested yet |

## Documentation

[Architecture](HOSTLINK/docs/ARCHITECTURE.md) ·
[Protocol (HLP)](HOSTLINK/docs/PROTOCOL.md) ·
[API](HOSTLINK/docs/API.md) ·
[Security](HOSTLINK/docs/SECURITY.md) ·
[Android permissions](HOSTLINK/docs/ANDROID_PERMISSIONS.md) ·
[Deployment](HOSTLINK/docs/DEPLOYMENT.md)

## License

[MIT](LICENSE) © Sudarsan
