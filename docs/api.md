# API reference

All requests use `/api/v1`, except the authenticated WebSocket at `/ws/events`. A successful bootstrap or login sets a 12-hour HttpOnly `pistream_session` cookie. An HTTPS request receives a Secure cookie. Send `X-PiStream: 1` and `Content-Type: application/json` for writes. Browser Origin checks limit writes and WebSockets to the dashboard origin.

| Method | Endpoint | Behavior |
|---|---|---|
| GET | `/health` | Minimal process liveness |
| GET | `/session` | Bootstrap and sign-in state |
| POST | `/session/bootstrap` | Create the first admin with a local code, username, password and optional name |
| POST | `/session/login`, `/session/logout`, `/session/password` | Manage the administrator session and password |
| GET | `/status`, `/openapi.json` | Current status and generated OpenAPI |
| GET | `/device/info` | Limited discoverable device metadata for directly connected LAN devices and online tailnet peers |
| GET | `/devices/inputs`, `/devices/outputs`, `/devices/capabilities` | V4L2, ALSA, display and GStreamer inventory |
| GET | `/discovery` | Current discoveries, including recently seen offline devices |
| POST | `/discovery/scan` | Start a bounded refresh |
| POST | `/stream/start`, `/stream/stop` | Start or stop transmission |
| POST | `/stream/connect`, `/stream/disconnect` | Connect using saved settings or supply optional `host` and `port`, or disconnect |
| GET | `/stream/status`, `/stream/stats` | Media worker state and observed metrics |
| GET | `/tailscale/status`, `/tailscale/diagnostics` | Tailscale JSON status or netcheck. Set `peer` to an online tailnet IPv4 address for a ping |
| POST | `/tailscale/{action}` | Install, start, login, disconnect, logout or rename using `hostname`. Mutations require `{"confirm": true}` |
| GET, PATCH | `/config` | Read or change validated settings. Read responses report `has_passphrase` |
| GET, POST | `/config/backup`, `/config/restore` | Export or restore versioned settings JSON |
| POST | `/config/reset` | Factory reset with `{"confirm": "RESET"}` |
| GET | `/system/metrics`, `/system/logs`, `/system/network`, `/diagnostics` | System status, bounded event log, interfaces and diagnostic report |

Starting a stream, scanning and starting a Tailscale job return HTTP 202. Observe status and progress through the corresponding read API or `/ws/events`. The WebSocket sends current snapshots about once per second while status changes. Validation errors return a request-safe message and corresponding field details. `401` means sign-in is required. `403` indicates an origin, discovery or authorization restriction. `409` indicates a conflicting operation. Absent metrics may be missing or null.
