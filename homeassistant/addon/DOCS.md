# fleetq Print Server — Home Assistant add-on

Runs the [fleetq](https://github.com/opensensor/fleetq) print-queue / fleet-manager
server on your Home Assistant node. It gives you:

- a multi-printer **print queue** that dispatches jobs to whichever Prusa printer
  is free and compatible (nozzle/material aware),
- a **self-hosted PrusaConnect server** so printers can "phone home" to your LAN
  instead of `connect.prusa3d.com`,
- a web dashboard, embedded in the HA sidebar via **ingress**.

Pair it with the **fleetq custom integration** (in the same repo, under
`homeassistant/custom_components/fleetq`) to get HA sensors, buttons, services,
and automation events.

## Installation

### As a local add-on
1. Copy this `addon/` folder into your Home Assistant `/addons` share (via the
   Samba or "Advanced SSH & Web Terminal" add-on). Name it e.g. `/addons/fleetq`.
2. In HA: **Settings → Add-ons → Add-on Store → ⋮ → Check for updates**, then
   open **Local add-ons → fleetq Print Server → Install**. The image builds by
   installing fleetq from `github.com/opensensor/fleetq` (subdirectory `fleetq`)
   — no extra steps.
   *(Offline / dev alternative: run `./build-prep.sh` in the add-on folder first
   to vendor the local source; the build then installs that instead of git. Point
   at a fork/branch by editing `FLEETQ_REPO`/`FLEETQ_REF` in `build.yaml`.)*

### As an add-on repository
Push the `homeassistant/` folder as a git repo (it contains `repository.yaml`),
then add its URL under **Add-on Store → ⋮ → Repositories**.

## Configuration

| Option | Default | Meaning |
|---|---|---|
| `public_url` | `""` | **Absolute LAN URL** printers use to reach this add-on, e.g. `http://192.168.1.10:8000`. Required for push-mode ("phone-home") printers so their g-code download links resolve. Not `localhost`. |
| `poll_interval` | `10` | Seconds between polling each pull-mode PrusaLink printer and running a dispatch pass. |

The DB and uploaded g-code are stored in the add-on's persistent `/data`, so they
survive restarts and updates.

## Networking

The add-on listens on port **8000**, exposed two ways:

- **Ingress** — the dashboard appears in the HA sidebar, behind HA auth. Use this
  for humans.
- **Direct port `8000/tcp`** — required for printers. The phone-home endpoints
  (`/p/register`, `/p/telemetry`, `/p/events`) and g-code downloads
  (`/connect/files/*`) cannot go through authenticated ingress, so point a
  printer's Connect hostname/port at `http://<HA-LAN-IP>:8000`.

## Pointing a Prusa printer at fleetq

Put a `prusa_printer_settings.ini` on a USB stick:

```ini
[service::connect]
hostname = 192.168.1.10   ; this add-on's LAN IP (keep it short; ≤20 chars)
tls      = false
port     = 8000
```

On the printer: **Settings → Network → Connect → Load Settings**, enable Connect,
then approve the printer in the fleetq dashboard (or via the integration's
`fleetq.approve_connect_printer` service).
