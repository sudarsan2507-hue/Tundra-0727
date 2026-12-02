# Security

HOSTLINK is for remote assistance of devices **you own**. Its design goal is that nothing happens on a phone
without the owner's knowledge and consent, and that a stolen server database or a network attacker cannot take over devices.

## Transport
* All traffic is TLS: HTTPS + WSS terminated by Caddy with automatic Let's Encrypt certificates (HSTS enabled).
  The Android app disables cleartext traffic (`network_security_config.xml`) and refuses `http://`/`ws://` server URLs
  (except the emulator loopback `10.0.2.2` for development).
* WebRTC media is always encrypted (DTLS-SRTP), including when relayed by TURN (the relay cannot decrypt it).

## Identities and credentials
| Who | Credential | Storage |
|---|---|---|
| Dashboard users | username + password → JWT (HS256, 8 h) | Argon2id hash (argon2-cffi); token kept in `sessionStorage` |
| Devices | 256-bit random secret from registration | Server: encrypted at rest with Fernet (`HOSTLINK_DATA_KEY`). Phone: AES-256-GCM with a non-exportable Android Keystore key; excluded from backups |
| Pairing | 192-bit one-time token, 10 min | SHA-256 hash only |
| File transfers | 256-bit one-time token per transfer | SHA-256 hash only; valid only while the session is active |
| TURN | HMAC-SHA1 time-limited credentials (coturn REST scheme), 1 h | derived, never stored |

## Device authentication & message authentication
* Challenge–response with fresh nonces from both sides; the secret never crosses the wire after registration.
* Mutual: the server must return `server_proof`, so a fake server cannot impersonate the host.
* Per-connection key via HKDF-SHA256; **every** frame is HMAC-SHA256-authenticated (constant-time comparison).
* Replay protection: strictly increasing sequence numbers, recent-id cache, ±5 min timestamp window; a violation closes the socket and is audited.
* Only standard primitives from vetted libraries are used (`cryptography`, `argon2-cffi`, `PyJWT`, `javax.crypto`, Android Keystore). No custom ciphers.

## Authorization (defence in depth)
1. **RBAC** on the server: viewer < operator < admin (`authentication/rbac.py`). Operators can only drive sessions they started.
2. **Session gate**: every remote action requires an `active` session for that device; sessions expire after 60 min (configurable).
3. **Owner grants**: the owner chooses capabilities per session (screen, remote_input, device_info, apps, files); the server enforces the grants, and the phone enforces them again together with its global switches.
4. **Allow-listed commands** with validated arguments; no shell execution exists.
5. **Revocation** immediately disconnects the device, ends its session and replaces its stored secret.

## Owner visibility & control (Android)
* Session requests are explicit notifications; nothing is shared until the owner accepts.
* Remote control is unticked by default each time and needs the owner to enable the accessibility service (Android warns about it).
* Screen capture uses Android's MediaProjection consent dialog and Android's own capture indicator — HOSTLINK does not suppress or hide it.
* An ongoing notification with **End session** is shown for the whole session; the app has a large **END SESSION NOW** button and a full local access history.
* Files from the phone are only ever chosen by the owner in the system file picker. APK installs always go through Android's installer confirmation.

## Abuse resistance
* Rate limits (Redis-backed when configured): login 10/5 min/IP, registration 10/10 min/IP, device auth 30/min/IP, API 300/min/IP, device messages 200/10 s, remote input 40/s/user, transfer endpoints 60/min/IP.
* Input validation with Pydantic on every REST body, dashboard message and HLP payload; frame size limits; file size limit (200 MB); safe file names (never used as paths on the server).
* Login timing equalisation for unknown users; generic error messages.
* coturn denies relaying to private address ranges.
* `X-Forwarded-For` is only trusted when `HOSTLINK_TRUST_PROXY_HEADERS=true` (set in the Compose stack behind Caddy).

## Audit logging
Every security-relevant event is written to the `audit_log` table and the application log: logins (ok/failed), user
changes, pairing, registration, device connect/disconnect/auth failures/protocol violations, session request/accept/reject/end,
stream start/stop, every command, every file transfer, revocations. The phone keeps its own owner-visible history.

## Operational checklist
* Generate secrets with `python -m app.cli gen-keys`; keep `.env` out of git; back up `HOSTLINK_DATA_KEY` (losing it forces re-pairing).
* Use a strong admin password; create operator accounts for day-to-day use.
* Keep the VPS patched; only ports 80, 443, 3478 (UDP/TCP), 5349 and 49160–49200/UDP need to be open.
* Revoke a device from the dashboard if the phone is lost.

## Known limitations
* JWTs cannot be revoked before expiry except by disabling the user (checked on every request) or rotating `HOSTLINK_JWT_SECRET`.
* Certificate pinning is not implemented in the app (it relies on the system trust store).
