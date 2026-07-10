# fleetq on Home Assistant

Two artifacts that turn an always-on Home Assistant node into the home for your
print server. They work together but are installed separately:

```
homeassistant/
  repository.yaml            # HA add-on repository manifest
  addon/                     # the fleetq add-on (runs the server in a container)
  custom_components/fleetq/  # the HA integration (entities, services, events)
```

## Architecture

- The **add-on** runs the fleetq FastAPI server (queue + local Connect server +
  g-code storage) in its own container on the HA node. Its dashboard is embedded
  in the HA sidebar via ingress; its direct port `8000` is what printers phone
  home to. This holds all the heavy/stateful logic — HA integrations aren't meant
  to store files or run listening servers.
- The **integration** is a thin `local_polling` client of the add-on's REST API.
  It creates HA entities and services so you can monitor and drive the queue from
  dashboards, automations, and voice — without reimplementing anything.

This split is deliberate: Home Assistant already ships a
[PrusaLink integration](https://www.home-assistant.io/integrations/prusalink/)
for monitoring a *single* printer. fleetq adds what HA has no equivalent for —
the cross-printer **queue** and the local **Connect server** — and surfaces it in
HA via this integration.

## Install

**Add-on:** see [`addon/DOCS.md`](addon/DOCS.md). Quickest path: copy `addon/` to
your HA `/addons` share and install it from **Local add-ons** — it builds by
installing fleetq from `github.com/opensensor/fleetq`. Set the `public_url` option
to this host's LAN address (e.g. `http://192.168.1.10:8000`). *(For offline builds,
run `addon/build-prep.sh` first to vendor the source.)*

**Integration:** copy `custom_components/fleetq/` into your HA config's
`custom_components/` folder (or install via HACS as a custom repo), restart HA,
then **Settings → Devices & Services → Add Integration → fleetq**, and point it
at the add-on's URL (e.g. `http://<HA-LAN-IP>:8000`).

## What the integration exposes

- **Sensors:** pending jobs, active prints, printers online, and a per-printer
  state sensor for each pull (PrusaLink) and push (Connect) printer.
- **Buttons:** Pause / Resume / Stop per printer (acts on that printer's active
  job).
- **Services:** `fleetq.enqueue` (queue a g-code file), `fleetq.job_action`
  (pause/resume/stop a job), `fleetq.cancel_job`, `fleetq.approve_connect_printer`.
- **Events:** `fleetq_job_finished` / `fleetq_job_failed` — hook these in
  automations (e.g. notify when a print completes).
