# Architecture

```
                         Internet (any networks, any cities)
 ┌──────────────────────┐                                   ┌───────────────────────────┐
 │ HOST browser         │  HTTPS  REST /api/v1/*            │ VPS (public IP + domain)  │
 │ React dashboard      │◄────────────────────────────────►│ Caddy :443 (Let's Encrypt)│
 │  - WSS /ws/dashboard │  WSS live events + signalling     │   ├─ /            dashboard│
 └─────────┬────────────┘                                   │   └─ /api /ws  → FastAPI   │
           │ WebRTC video (SRTP)                            │ FastAPI (uvicorn, 1 worker)│
           │ direct P2P, or via TURN relay                  │   PostgreSQL  Redis        │
           ▼                                                │ coturn :3478 (+relay ports)│
 ┌──────────────────────┐  WSS /ws/device  (HLP v1)         └───────────────────────────┘
 │ Android CLIENT       │◄────────────────────────────────►  (outbound connection from
 │ HOSTLINK Client app  │  HTTPS: register, file bytes        the phone: works behind NAT,
 └──────────────────────┘                                     CGNAT, mobile data, Wi-Fi)
```

Nothing needs to reach the phone or the host browser directly: both open **outbound** TLS connections to the
server, which is the authenticated relay/signalling point. The host does not need a public IP either; only the VPS does.

## Components

| Part | Path | Tech |
|---|---|---|
| Backend / relay / signalling | `backend/app` | Python 3.12+, FastAPI, SQLAlchemy 2 (async), PostgreSQL (SQLite for dev/tests), Redis (optional, rate limits) |
| Protocol | `backend/app/protocol/hlp.py` | HLP v1 (see PROTOCOL.md) |
| Dashboard (HOST) | `dashboard/` | React 18 + TypeScript + Vite, browser WebRTC |
| Android CLIENT | `android-client/` | Kotlin, minSdk 24, targetSdk 35, OkHttp WSS, libwebrtc (`io.getstream:stream-webrtc-android`), WorkManager, ZXing |
| Infrastructure | `infrastructure/` | Docker Compose, Caddy (TLS + reverse proxy), coturn, systemd |

### Backend modules

* `api/` – REST routers (`auth`, `devices` incl. pairing/registration/revocation/stats/audit, `sessions` incl. commands & files),
  WebSocket endpoints (`ws_device`, `ws_dashboard`), health/metrics.
* `authentication/` – Argon2id passwords, JWT (HS256) for users, device secret encryption (Fernet), HLP proofs/HKDF, RBAC.
* `database/` – models: `User`, `PairingToken`, `Device`, `RemoteSession`, `CommandRecord`, `FileTransfer`, `AuditLog`.
* `services/` – `hub` (live sockets), `sessions` (lifecycle + expiry sweeper), `commands`, `files`, `audit`, `ratelimit`, `turn`.
* `tools/` – reference Python device client / simulator and a WebRTC simulator used by the tests.

### Android packages (`com.hostlink.client.*`)

The requested folders map to Kotlin packages inside the single Gradle module `app/`:

| Requested folder | Package | Main classes |
|---|---|---|
| `app/` | `app`, `ui` | `HostLinkApp`, `SecureStore` (Keystore AES-GCM), `Prefs`, `AccessLog`, `MainActivity`, `SessionRequestActivity`, `ScreenConsentActivity`, `FilePickActivity` |
| `services/` | `services` | `HostLinkService` (foreground service), `BootReceiver`, `ReconnectWorker` (WorkManager), `NotificationActionReceiver` |
| `accessibility/` | `accessibility` | `HostLinkAccessibilityService` |
| `streaming/` | `streaming` | `ScreenStreamer` (MediaProjection → WebRTC) |
| `networking/` | `networking` | `Hlp` (codec, crypto, replay guard), `HlpClient` (WSS, auth, heartbeat, reconnect, ACK outbox), `PairingClient` |
| `device-management/` | `devicemanagement` | `DeviceInfoCollector`, `AppManager`, `NetworkDiagnostics`, `FileTransferManager`, `ReceivedFileProvider` |

## Key flows

**Pairing** – admin creates a one-time code → dashboard shows QR → app scans it, asks the owner to confirm the
server, POSTs `DEVICE_REGISTER` → receives `device_id` + 256-bit secret → stores the secret encrypted by an
Android-Keystore key → connects. Later connections reuse the secret: no re-registration.

**Session** – operator clicks *Start remote session* → server sends `SESSION_REQUEST` → phone shows a high-priority
notification → owner opens it, ticks capabilities (remote control is unticked by default) → if screen is ticked
Android's MediaProjection consent dialog appears → `SESSION_ACCEPT{granted}` → session `active` for at most 60 min.
The phone shows an ongoing "Remote session active" notification with **End session**, plus Android's own
screen-capture indicator. Either side can end it; the server ends it on expiry.

**Screen** – dashboard sends `stream.start` → server sends `SCREEN_STREAM_START` with ICE servers (STUN + 1-hour TURN
credentials) → phone starts capture, creates the WebRTC offer → signalling relayed through the server → media flows
peer-to-peer, or through coturn if no direct path exists. Adaptive bitrate comes from WebRTC congestion control
(capped by `max_kbps`); adaptive resolution steps the capture size down/up based on `qualityLimitationReason` and
`availableOutgoingBitrate`. ICE restarts recover from network changes.

**Remote input** – pointer events on the video are mapped to normalised coordinates (letterboxing handled) →
`input` → validated, rate-limited (40/s), checked against grants → `REMOTE_INPUT` → `AccessibilityService.dispatchGesture`
/ `performGlobalAction` / `ACTION_SET_TEXT`.

**Files** – bytes go over HTTPS with one-time transfer tokens delivered inside authenticated HLP messages; SHA-256 is
verified by the receiver (phone for downloads, server for uploads, browser again when the operator downloads).
Phone→host files are always chosen by the owner in Android's system file picker.

**Reconnect** – the phone reconnects with exponential backoff + jitter (1 s → 60 s), immediately when Android reports a
new network, after reboot (`BOOT_COMPLETED`), and a 15-minute WorkManager watchdog restarts the service if the OS killed it.
An active session survives short drops: on re-auth the server returns `open_session` and the phone re-offers WebRTC.

## Scaling notes

The live hub (`services/hub.py`) keeps sockets in-process, so run **one** uvicorn worker. That comfortably serves a
personal fleet (hundreds of devices). To scale out, move hub fan-out to Redis pub/sub and pin devices to workers.
