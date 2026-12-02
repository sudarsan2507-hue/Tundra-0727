# REST & WebSocket API

Base: `https://<domain>`. All `/api/v1` user endpoints need `Authorization: Bearer <JWT>` from `/auth/login`.
Interactive OpenAPI docs are served at `/docs` when `HOSTLINK_ENV` is not `production`.
Errors: `{"detail": "<message>"}` with 401/403/404/409/413/422/429.

Roles: **viewer** (read), **operator** (sessions, commands, files), **admin** (+ pairing, revocation, users).

## Authentication & users
| Method | Path | Role | Body / notes |
|---|---|---|---|
| POST | `/api/v1/auth/login` | – | `{username, password}` → `{access_token, expires_at, user}`; 10 attempts / 5 min / IP |
| GET | `/api/v1/auth/me` | any | |
| GET | `/api/v1/users` | admin | |
| POST | `/api/v1/users` | admin | `{username, password(≥10), role}` |
| PATCH | `/api/v1/users/{id}` | admin | `{role?, active?, password?}` |

## Pairing & devices
| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/v1/pairing` | admin | `{label}` → `{pairing_id, token, expires_at, qr_payload}` |
| POST | `/api/v1/devices/register` | pairing token | DEVICE_REGISTER (PROTOCOL.md §2); 10 / 10 min / IP |
| GET | `/api/v1/devices` | viewer | list with online status, battery, network, storage, capabilities |
| GET | `/api/v1/devices/{id}` | viewer | + `open_session_id` |
| PATCH | `/api/v1/devices/{id}` | admin | `{name}` |
| POST | `/api/v1/devices/{id}/revoke` | admin | ends sessions, rotates the stored secret, disconnects (4403) |
| GET | `/api/v1/stats` | viewer | registered / online / offline / active sessions / recent activity |
| GET | `/api/v1/audit` | viewer | `?device_id&session_id&limit&before_id` |

## Sessions & commands
| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/v1/sessions` | operator | `{device_id, capabilities?}` → state `requested` (409 if offline / busy) |
| GET | `/api/v1/sessions` | viewer | `?device_id&state&limit` |
| GET | `/api/v1/sessions/{id}` | viewer | |
| POST | `/api/v1/sessions/{id}/end` | operator (own) / admin | |
| POST | `/api/v1/sessions/{id}/commands` | operator | `{command, args}` → waits for the device (≤30 s) → `{status: ok|error|timeout, result}` |
| GET | `/api/v1/sessions/{id}/commands` | viewer | history |
| GET | `/api/v1/webrtc/ice-servers` | viewer | STUN + time-limited TURN credentials |

## Files
| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/api/v1/sessions/{id}/files/to-device` | operator | multipart `file` (≤200 MB) → device is told to download |
| POST | `/api/v1/sessions/{id}/files/from-device` | operator | form `note` → owner picks a file on the phone |
| GET | `/api/v1/sessions/{id}/files` | viewer | transfers with state/progress |
| GET | `/api/v1/files/{id}/download` | operator | completed uploads; header `X-Content-SHA256` |
| POST | `/api/v1/files/{id}/cancel` | operator | |
| GET | `/api/v1/transfers/{id}/content` | device: `X-Transfer-Token` | download (host→device) |
| PUT | `/api/v1/transfers/{id}/content` | device: `X-Transfer-Token`, `X-Content-SHA256`, `X-Filename` | upload (device→host); 422 on hash mismatch |

## Health
`GET /healthz` (liveness), `GET /readyz` (DB check), `GET /metrics` (Prometheus text; blocked at the proxy).

## WebSockets
* `wss://<domain>/ws/device` – HLP v1, see PROTOCOL.md.
* `wss://<domain>/ws/dashboard` – first message `{"type":"auth","token":"<JWT>"}`; then
  `session.join/leave`, `signal`, `stream.start/stop`, `input`, `ping`. Events: `hello`, `device.updated`,
  `session.updated`, `signal`, `stream.requested`, `stream.state`, `command.result`, `file.updated`, `error`, `pong`.
