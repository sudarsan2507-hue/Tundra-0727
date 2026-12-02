# HOSTLINK Protocol (HLP) v1

HLP is the control protocol between a device (Android client) and the HOSTLINK server.
It runs over a single **WSS** connection (`wss://<host>/ws/device`, TCP + TLS) per device.
Bulk data never travels over HLP: screen video uses WebRTC, files use HTTPS.

Reference implementations: `backend/app/protocol/hlp.py` (server),
`android-client/.../networking/Hlp.kt` + `HlpClient.kt` (device), `backend/tools/hlp_device.py` (Python device/simulator).

## 1. Framing

Every WebSocket text message is one frame:

```json
{"hlp": "1.0", "body": "<JSON string>", "mac": "<64 hex chars>"}
```

* `hlp` – protocol version of the frame. Unknown versions are rejected with `UNSUPPORTED_VERSION` and the socket is closed.
* `body` – the message, **serialised as a JSON string**. The MAC is computed over the exact bytes of this string, so
  implementations never need to agree on JSON canonicalisation.
* `mac` – `hex(HMAC-SHA256(K_msg, body))`. Absent only on the handshake frames (and on errors sent during the handshake).

Maximum frame size: 256 KiB.

### Body

| field        | type            | meaning |
|--------------|-----------------|---------|
| `id`         | string (≤64)    | unique message id (UUID) |
| `type`       | string          | message type (below) |
| `ts`         | int             | sender time, Unix ms (device adds the clock offset learned during auth) |
| `seq`        | int ≥ 0         | per-connection, per-direction, strictly increasing |
| `session_id` | string \| null  | remote session the message belongs to |
| `ack`        | bool            | receiver must answer with `ACK {ref: id}` |
| `payload`    | object          | type-specific data |

### Replay protection

Per connection and direction the receiver rejects frames whose `seq` is not greater than the last one (`REPLAY`, fatal),
whose `id` was seen recently (`REPLAY`, fatal) or whose `ts` differs from its clock by more than 5 minutes (`STALE`).
Together with the per-connection key (below) a captured frame cannot be replayed on the same or any other connection.

## 2. Registration (`DEVICE_REGISTER`)

The device has no credential yet, so registration is a single HTTPS request, carrying the QR pairing code:

```
POST /api/v1/devices/register
{"type":"DEVICE_REGISTER","pairing_token":"…","name":"Old Pixel","model":"Pixel 3","manufacturer":"Google",
 "android_version":"12","sdk_int":31,"app_version":"1.0.0"}
→ 201 {"device_id":"<uuid>","device_secret":"<base64 32 bytes>","ws_url":"wss://host/ws/device","protocol_version":"1.0"}
```

Pairing tokens are random (192 bit), single-use, expire after 10 minutes and are stored hashed. The QR code contains
`{"hostlink":1,"server":"https://host","token":"…","label":"…"}`.

## 3. Authentication handshake (`DEVICE_AUTH`)

```
device → server  DEVICE_AUTH {stage:"hello", device_id, client_nonce(hex 128-bit), versions:["1.0"], app_version}   (no MAC)
server → device  DEVICE_AUTH {stage:"challenge", server_nonce, version}                                             (no MAC)
device → server  DEVICE_AUTH {stage:"response", proof}                                                              (no MAC)
server → device  DEVICE_AUTH {stage:"ok", server_proof, heartbeat_interval, server_time, open_session}              (MAC'd)
```

* `proof        = hex(HMAC-SHA256(secret, "HLP-AUTH|"   + version + "|" + device_id + "|" + client_nonce + "|" + server_nonce))`
* `server_proof = hex(HMAC-SHA256(secret, "HLP-SERVER|" + version + "|" + device_id + "|" + client_nonce + "|" + server_nonce))`
  – mutual authentication: the device refuses a server that cannot prove knowledge of the secret.
* `K_msg = HKDF-SHA256(ikm=secret, salt=server_nonce + client_nonce, info="HLP-v1 message key", L=32)` (RFC 5869).
  Every later frame in both directions is MAC'd with `K_msg`; keys are fresh per connection.
* Version negotiation: the server picks the first entry of `versions` it supports.
* `open_session` lets a reconnecting device resume (or close) a session that was active before a network drop.

Failures: `ERROR {code: AUTH_FAILED|REVOKED|UNSUPPORTED_VERSION|RATE_LIMITED, fatal:true}` then close with
4401 (bad credential), 4403 (revoked), 4426 (version), 4429 (rate limited), 4400 (malformed).
Other close codes: 4408 heartbeat timeout, 4409 replaced by a newer connection of the same device.

Cross-language test vectors live in `android-client/app/src/test/.../Vectors.kt` (generated from the Python code).

## 4. Message types

| Type | Direction | Payload | Notes |
|---|---|---|---|
| `DEVICE_REGISTER` | device→server (HTTPS) | see §2 | |
| `DEVICE_AUTH` | both | see §3 | |
| `DEVICE_HEARTBEAT` | device→server, server→device | device: optional `{battery_percent, charging}`; server: `{pong: <id>, server_time}` | every `heartbeat_interval` (25 s). Server drops a socket silent for 75 s; the device reconnects after 3 missed intervals |
| `DEVICE_STATUS` | device→server | `{battery_percent, charging, android_version, sdk_int, model, manufacturer, network{}, storage{}, capabilities{}, app_version}` | sent after auth and on change |
| `SESSION_REQUEST` | server→device | `{requested_by, capabilities[], max_minutes, timeout_seconds}` | shown to the owner |
| `SESSION_ACCEPT` | device→server | `{granted:{screen, remote_input, device_info, apps, files}}` | only what the owner ticked |
| `SESSION_REJECT` | device→server | `{reason}` | |
| `SESSION_END` | both | `{reason}` | either side may end at any time |
| `SCREEN_STREAM_START` | server→device | `{max_width, max_fps, max_kbps, ice_servers[]}` | device→server: capture started |
| `SCREEN_STREAM_STOP` | both | `{reason, pending?}` | `pending:true` = waiting for the owner's capture consent |
| `WEBRTC_SIGNAL` | both (relayed to/from dashboard) | `{kind: offer|answer|ice|bye, sdp?, candidate?}` | device is the offerer |
| `REMOTE_INPUT` | server→device | `{action: tap|long_press|swipe|scroll|key|text, x,y,x2,y2 ∈[0,1], duration_ms, direction, key, text}` | coordinates normalised to the screen |
| `COMMAND_REQUEST` | server→device | `{command_id, command, args}` | allow-listed commands only |
| `COMMAND_RESPONSE` | device→server | `{command_id, ok, result{}, error?}` | sent with `ack:true` |
| `FILE_TRANSFER_REQUEST` | server→device | `{transfer_id, direction, filename?, size?, sha256?, url, token, note?, max_bytes?}` | |
| `FILE_TRANSFER_STATUS` | both | `{transfer_id, state: transferring|completed|failed|cancelled, progress, error?}` | |
| `ACK` | both | `{ref}` | |
| `ERROR` | both | `{code, message, fatal}` | |

`SESSION_REJECT`, `WEBRTC_SIGNAL`, `FILE_TRANSFER_STATUS` and `ACK` extend the original list; they are needed for
explicit owner refusal, screen-stream signalling, transfer progress/cancellation and acknowledgements.

### Commands (allow-list)

| command | capability | args | result |
|---|---|---|---|
| `device.info` | device_info | – | device, battery, network, storage, memory, capabilities |
| `storage.info` | device_info | – | storage, memory |
| `network.diagnostics` | device_info | – | link info, DNS lookup, 3× HTTPS `/healthz` timings, control-channel RTT |
| `apps.list` | apps | – | launchable apps (label, package, version, system) |
| `apps.info` | apps | `package` | version, permissions; opens the app's settings page |
| `apps.launch` | apps | `package` | how it was opened (`direct` / `notification`) |
| `apps.install` | apps | `transfer_id` (an APK previously sent to the device) | opens Android's installer; owner confirms |

The server validates commands and arguments (package names against a regex) before forwarding; the device checks
them again against the session grants. Anything else is rejected — there is no shell/exec command by design.

### Acknowledgements and reliability

Messages that must not be lost (`SESSION_ACCEPT/REJECT/END`, `COMMAND_RESPONSE`, final `FILE_TRANSFER_STATUS`)
are sent with `ack:true` and kept in the device's outbox until the server's `ACK` arrives; they are re-sent after a
reconnect. Server→device commands are request/response (`COMMAND_REQUEST`/`COMMAND_RESPONSE`, 30 s timeout).

## 5. Versioning

* Frames carry `hlp`; the handshake negotiates a version from the device's `versions` list.
* Minor additions (new optional payload fields, new message types the peer may ignore) keep `1.x`.
* Incompatible changes bump the major version; servers can support several versions at once (`SUPPORTED_VERSIONS`).

## 6. Dashboard channel

The dashboard uses a separate WSS endpoint, `/ws/dashboard`, authenticated by sending `{"type":"auth","token":<JWT>}`
as the first message. It is a plain JSON event stream (`device.updated`, `session.updated`, `signal`, `stream.state`,
`command.result`, `file.updated`, `error`) — see `backend/app/api/ws_dashboard.py`. Every control message
(`signal`, `stream.start/stop`, `input`) is re-validated and authorised (role, session owner, owner's grants) before
the server converts it into an HLP message for the device.
