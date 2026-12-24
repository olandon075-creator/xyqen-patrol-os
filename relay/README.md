# XYQEN Go phone relay (v3.0)

Cloudflare Worker + Durable Object that lets Twin drive the Go2 through the
phone sitting on the dog's Wi-Fi. The phone polls out (no inbound connection
to the phone/dog needed); the operator queues commands and reads telemetry.

- Worker: `xyqen-go-relay`, route `go.xyqen.com/relay/*`
  (Pages keeps serving the rest of go.xyqen.com)
- Source: `relay/worker.js` (Durable Object class `RelayRoom`)
- Deploy: `python3 relay/deploy.py`
- Tests: `node relay/test_worker.mjs`
- Operator CLI: `tools/twin-relay.py`

## Flow

1. Phone app registers a 6-digit code it shows on screen, gets a `phoneToken`.
2. Operator joins with that code (`tools/twin-relay.py join <code>`), gets an
   `operatorToken` (CLI stores it 0600 in `~/workspace/private/go2-relay.json`,
   never prints it).
3. Phone polls `POST /relay/phone` with telemetry + acks, receives queued
   commands. Operator queues with `command`, reads `status`.

## Contract (base `https://go.xyqen.com/relay`)

| Endpoint | Body / params | Returns |
|---|---|---|
| `POST /register` | `{code}` 6-digit string | `{ok, phoneToken, expiresAt}` (ms epoch; `expiresAtIso` too) |
| `POST /join` | `{code}` | `{ok, operatorToken, expiresAt}` |
| `POST /phone` | `{phoneToken, telemetry, acks:[{id, result}]}` | `{ok, commands:[{id, type, x, y, z, ts}], expiresAt}` |
| `GET /status` | `?operatorToken=` (or `Authorization: Bearer`) | `{ok, phoneSeenAgoMs, phoneOnline, telemetry, pending, pendingCommands, lastAcks, expiresAt}` |
| `POST /command` | `{operatorToken, type, x, y, z}` (token also accepted as Bearer) | `{ok, id, command:{id,type,x,y,z,ts}, pending}` |
| `GET /health` (or `/relay`) | — | `{ok, service, version}` |

Command `type`: `status | stop | disarm | arm | explore | patrol |
perimeter | stand | sit | damp | move` (v3.0). Phone-side gating: stop/disarm
always; arm needs validated link + no e-stop and starts autonomous explore;
explore/patrol/perimeter/posture/move need ARMED. Telemetry includes
`armed, lidarNearestM, lidarSectors, lidarFps, autonomyState/Mode,
nightVision`.
`move` velocities are clamped server-side: `|x|,|y| <= 0.6`, `|z| <= 0.8`;
non-move commands always carry `x=y=z=0`.

Errors are JSON: `{ok:false, error, message}` with a matching HTTP status
(400 bad input, 401 bad code/token, 404 no session/unknown path,
405 wrong method, 410 session expired, 413 too large, 429 queue full /
join locked). CORS is open (`*`) for the web app; auth is by token, not cookie.

## Rules / safety

- **Single global session** (one dog): registering a new code replaces the
  session — old code, both tokens, queue, telemetry, acks all reset.
- **Session expires 2h** after register; phone must re-register (new code).
- **Commands expire 30s** after queueing and are **delivered at most once**
  (marked delivered on phone poll; still counted `pending` until acked or
  expired, so a dead phone can't replay a stale `move`).
- **Queue max 20** pending commands (429 beyond that).
- Tokens are 32 random bytes, stored only as SHA-256 hashes in the Durable
  Object; the code is stored hashed too. Up to 8 operator tokens per session
  (oldest dropped). 10 consecutive bad join codes lock joins for 60s.
- Telemetry is opaque JSON (max 16KB), stored as-is for `status`;
  `phoneSeenAgoMs` is `null` until the first phone poll.
- The relay only transports commands — velocity caps here are a backstop,
  not a substitute for the phone-side governor / T0–T5 gating.

## CLI

```bash
tools/twin-relay.py join 482913        # code from the phone screen
tools/twin-relay.py status
tools/twin-relay.py command stop
tools/twin-relay.py command move 0.3 0 0.2
```

Env overrides: `XYQEN_RELAY_BASE`, `XYQEN_RELAY_TOKEN_FILE`.

Note: Cloudflare Browser Integrity Check 403s (error 1010) the default
`Python-urllib` User-Agent on this zone — any non-browser client must send a
real User-Agent (the CLI sends `XYQEN-Go-Relay-CLI/3.0`; OkHttp/browser UAs
are fine).
