# fleetq

A local, self-hosted **print queue and fleet manager** for Prusa printers that
run [PrusaLink](https://github.com/prusa3d/Prusa-Link) — an OSS alternative to
PrusaConnect that never leaves your LAN.

> Working name. `fleetq` is a placeholder chosen to avoid the "Prusa" trademark;
> rename freely.

## What it does (v0.1 — "Option A")

fleetq is a **client of each printer's local PrusaLink API** (`/api/v1`). No
cloud, no protocol reverse-engineering, no firmware changes:

- Register multiple printers (base URL + API key).
- Upload g-code into a single queue; fleetq dispatches each job to the next
  free printer (or one you pin it to) and starts the print automatically.
- Poll every printer's live state on an interval; mark jobs done when a printer
  frees up and pull the next queued job.
- Pause / resume / stop the active print on any printer.

This is the low-risk half. The push-based **"phone-home" server** (Phase 2,
below) is now implemented too.

## Phase 2 — local Connect server (push / "phone-home")

fleetq also implements the **server** side of the printer↔Connect protocol, so a
printer can be pointed at fleetq instead of `connect.prusa3d.com`: it registers,
gets a token, streams telemetry, and receives print commands — all on your LAN.

The wire format was taken from the open-source client the firmware runs
([`prusa-connect-sdk-printer`](https://github.com/prusa3d/Prusa-Connect-SDK-Printer)),
so no sniffing was needed. Full spec: [`docs/CONNECT_PROTOCOL.md`](docs/CONNECT_PROTOCOL.md).
It is verified end-to-end by running the **real SDK** against fleetq
(`tests/_fake_printer_client.py`): register → approve → token → telemetry →
`START_URL_DOWNLOAD` → download.

Printer-facing endpoints: `POST /p/register`, `GET /p/register`,
`POST /p/telemetry`, `POST /p/events`, `GET /connect/files/{job_id}/raw`.
Management: `GET /api/connect/printers`, `POST /api/connect/printers/{id}/approve`,
`DELETE /api/connect/printers/{id}`.

Registering a phone-home printer:
1. Set the printer's Connect host to fleetq and set `FLEETQ_PUBLIC_URL` to a LAN
   address the printer can reach (e.g. `http://192.168.1.10:8000`).
2. The printer shows a registration code and appears under **pending** in
   `GET /api/connect/printers`.
3. Approve it (dashboard, or `POST /api/connect/printers/{id}/approve`) — this
   mints its token, the local equivalent of "Add printer" in Connect Web.
4. Queue jobs as usual; eligible ones are pushed to idle Connect printers.

## PrusaLink API contract used

Verified against `prusa3d/Prusa-Link` source (`prusa/link/web/*.py`):

| Purpose        | Method + path                              | Notes |
|----------------|--------------------------------------------|-------|
| Auth           | header `X-Api-Key: <key>`                  | Digest is the fallback |
| Status         | `GET /api/v1/status`                       | `.printer.state` |
| Info           | `GET /api/v1/info`                         | |
| Current job    | `GET /api/v1/job`                          | `204` when idle |
| List files     | `GET /api/v1/files/{storage}`              | |
| Upload + print | `PUT /api/v1/files/{storage}/{path}`       | body = raw g-code; headers `Print-After-Upload: ?1`, `Overwrite: ?1` |
| Pause / resume | `PUT /api/v1/job/{id}/{pause\|resume}`     | |
| Stop           | `DELETE /api/v1/job/{id}`                  | |

Booleans are HTTP structured-field style: `?1` / `?0`.

## Run

```bash
pip install -e '.[dev]'
python -m fleetq                     # serves on 0.0.0.0:8000
# interactive API docs at http://localhost:8000/docs
```

### Add a printer and queue a print

```bash
# The API key comes from the printer's PrusaLink settings page.
curl -X POST localhost:8000/api/printers \
  -H 'content-type: application/json' \
  -d '{"name":"Core One","base_url":"http://192.168.1.50","api_key":"XXXX","storage":"usb"}'

# Queue a g-code file (dispatched to the next free printer):
curl -X POST localhost:8000/api/jobs -F file=@benchy.gcode

# ...or pin it to a specific printer:
curl -X POST 'localhost:8000/api/jobs?target_printer_id=1' -F file=@benchy.gcode

curl localhost:8000/api/jobs        # watch the queue
```

## Configuration (env vars)

| Var                   | Default        | Meaning |
|-----------------------|----------------|---------|
| `FLEETQ_HOST`         | `0.0.0.0`      | bind host |
| `FLEETQ_PORT`         | `8000`         | bind port |
| `FLEETQ_DATA_DIR`     | `./data`       | SQLite DB + uploaded g-code |
| `FLEETQ_POLL_INTERVAL`| `10`           | seconds between poll/dispatch passes |
| `FLEETQ_HTTP_TIMEOUT` | `15`           | per-request timeout to a printer |

## Tests

```bash
pytest
```

## Layout

```
fleetq/
  prusalink.py   # async client for the PrusaLink /api/v1 API (the wire contract)
  models.py      # Printer + QueueItem tables, state/status enums
  dispatcher.py  # background poll -> reconcile -> dispatch loop
  main.py        # FastAPI app (printers, queue, controls)
  db.py, config.py, __main__.py
```

## Roadmap

- [x] Web UI dashboard (self-contained, served at `/`; `/docs` also available)
- [x] Per-printer nozzle/material matching so jobs only go to compatible printers
      (requirements auto-parsed from g-code config comments; override via query params)
- [x] Phase 2: local Connect server (push / "phone-home" protocol) — register,
      token, telemetry, `START_URL_DOWNLOAD`; verified against the real SDK
- [ ] Live telemetry history + thumbnails (`GET /api/v1/files/.../raw`, camera snap)
- [ ] Connect server: `SEND_INFO`, camera (`POST /p/camera`), transfer progress
- [ ] AGPL: confirm license fits (PrusaLink itself is GPL-3.0)
