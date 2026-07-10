# The printer ↔ Connect "phone-home" protocol

This documents the wire protocol that Prusa printers use to talk to
`connect.prusa3d.com`, so fleetq can implement the **server** side of it locally.
It was derived by reading the open-source client the firmware runs —
[`prusa-connect-sdk-printer`](https://github.com/prusa3d/Prusa-Connect-SDK-Printer)
**v0.8.1** (`prusa/connect/printer/{__init__,models,const}.py`) — not by sniffing.
fleetq's implementation lives in [`fleetq/connect_server.py`](../fleetq/connect_server.py).

Everything below is verified: `tests/test_connect_server.py` drives it over HTTP,
and `tests/_fake_printer_client.py` runs the **real SDK** against a live fleetq and
completes register → token → telemetry → command → download.

## Roles

- **Printer (client):** runs the SDK's `Printer.loop()`, which drains a queue of
  `Register` / `Telemetry` / `Event` objects and POSTs/GETs them to the server.
  Point its `server` at fleetq instead of `connect.prusa3d.com`.
- **Server (fleetq):** answers four printer-facing endpoints and hands back
  commands inside telemetry responses.

## Common request headers (`Printer.make_headers`)

| Header | Notes |
|---|---|
| `Fingerprint` | stable per-printer id; present on every request |
| `Timestamp` | unix seconds |
| `Token` | persistent auth token; present once registered |
| `User-Agent`, `User-Agent-Printer`, `User-Agent-Version` | informational |
| `Code` | **only** on the registration poll (`GET /p/register`) |

## Endpoints

### 1. Registration — `POST /p/register`
Body (JSON): `{ "sn", "fingerprint", "printer_type", "firmware" }`
(`printer_type` is a dotted tuple, e.g. `"1.3.1"` for an MK3S).

Server → **200** with header **`Code: <temp>`**. The printer displays this code.
An operator "adds" the printer by approving that code (in Connect Web; in fleetq,
`POST /api/connect/printers/{id}/approve`).

### 2. Token poll — `GET /p/register`  (header `Code`)
- Not yet approved → **202** (the SDK re-queues and retries ~1/s).
- Approved → **200** with header **`Token: <persistent>`**. The SDK stores it and
  uses it for all further requests. This is the `Register` loop object being
  retried until it resolves (`__init__.py::loop_step`).

### 3. Telemetry — `POST /p/telemetry`  (header `Token`)
Body (JSON): a flat object with at least `{ "state": "<STATE>" }` plus optional
values (temps, `job_id`, `command_id`, transfer progress…). `State` ∈
`IDLE, BUSY, PRINTING, PAUSED, FINISHED, STOPPED, ERROR, ATTENTION, READY`.

Response is where the server issues work (`__init__.py::parse_command`):
- **204** — no command.
- **200** — a command, with header **`Command-Id: <int>`** and
  `Content-Type: application/json`, body `{ "command": "<NAME>", "args": [...],
  "kwargs": {...} }`. (A `text/x.gcode` body is also accepted by the SDK as a raw
  `GCODE` command with an optional `Force: 1` header.)

Commands (`const.Command`): `SEND_INFO, START_PRINT, STOP_PRINT, PAUSE_PRINT,
RESUME_PRINT, START_URL_DOWNLOAD, SET_PRINTER_READY, RESET_PRINTER, GCODE, …`

**To push a print, fleetq replies with `START_URL_DOWNLOAD`:**
```json
{ "command": "START_URL_DOWNLOAD",
  "kwargs": { "path": "/usb/part.gcode",
              "url": "http://<fleetq-host>/connect/files/<job_id>/raw",
              "printing": true } }
```
The printer downloads the g-code from `url` to `path` and (because
`printing:true`) starts printing it. `url` must be reachable from the printer's
network — configure it via `FLEETQ_PUBLIC_URL`.

> Note: the SDK's `loop()` does **not** execute an accepted command itself — the
> consumer app (the firmware / PrusaLink) calls `printer.command()` to run the
> handler. This is a client-side detail; the server just issues the command.

### 4. Events / command answers — `POST /p/events`  (header `Token`)
Body (JSON): `{ "event", "source", "data", "command_id"?, "job_id"?, "state"?,
"reason"? }`. `event` ∈ `ACCEPTED, REJECTED, FINISHED, STATE_CHANGED, INFO, …`
The printer ACKs commands here (`ACCEPTED`/`REJECTED` carry the `command_id`) and
reports state changes. Server → **204**.

### 5. File download — `GET /connect/files/{job_id}/raw`
Not part of the SDK protocol per se — it's whatever URL the server put in
`START_URL_DOWNLOAD`. fleetq serves the queued g-code bytes here
(`Content-Type: text/x.gcode`).

## fleetq's job lifecycle for a push printer

```
register ──▶ (pending) ──approve──▶ token issued
   │
telemetry IDLE + eligible queued job
   └─▶ 200 START_URL_DOWNLOAD (Command-Id=N), job → assigned, active_job set
         ├─ POST /p/events ACCEPTED(N) ──▶ pending gate cleared (still "assigned")
         ├─ GET /connect/files/<id>/raw ──▶ printer downloads g-code
         ├─ telemetry PRINTING ──▶ job → printing
         └─ telemetry FINISHED/IDLE ──▶ job → done, printer freed
         (POST /p/events REJECTED(N) ──▶ job → failed)
```

Matching (nozzle/material) and "one job in flight at a time" are enforced
server-side in `connect_server.py::telemetry` using the shared
`dispatcher.job_matches_printer`.

## Not yet implemented (future)

- `SEND_INFO` handling (respond to the printer's INFO event with capabilities).
- Camera endpoint `POST /p/camera` (registration + snapshots).
- Team/hash download form `/p/teams/{team_id}/files/{hash}/raw` (we use plain
  `url` downloads instead, which is simpler for a self-hosted server).
- Transfer-progress surfacing and richer telemetry storage.
