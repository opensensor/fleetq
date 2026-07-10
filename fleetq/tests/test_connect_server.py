"""Phase 2: local Connect server protocol, driven through the HTTP layer.

Exercises the exact wire contract Prusa firmware's SDK expects — register,
approve, token, telemetry-carried command, event ACKs, and the job lifecycle —
without needing the real SDK (that round trip is covered separately).
"""
import io

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from fleetq.db import _engine
from fleetq.main import app


@pytest.fixture()
def client():
    # Fresh tables per test so each starts from an empty queue/registry.
    SQLModel.metadata.drop_all(_engine)
    SQLModel.metadata.create_all(_engine)
    with TestClient(app) as c:
        yield c


def _register(client, fingerprint="fp-test", sn="SN-TEST"):
    r = client.post(
        "/p/register",
        json={"sn": sn, "fingerprint": fingerprint,
              "printer_type": "1.3.1", "firmware": "6.0.0"},
    )
    assert r.status_code == 200
    return r.headers["Code"]


def _approve(client, code, nozzle=0.4, material="PLA"):
    printers = client.get("/api/connect/printers").json()
    pid = next(p["id"] for p in printers if p["code"] == code)
    r = client.post(f"/api/connect/printers/{pid}/approve",
                    json={"name": "T", "nozzle_diameter": nozzle, "material": material})
    assert r.status_code == 200
    return pid


def _get_token(client, code):
    """Poll GET /p/register: 202 before approval, 200 + Token after."""
    r = client.get("/p/register", headers={"Code": code})
    if r.status_code == 200:
        return r.headers["Token"]
    assert r.status_code == 202
    return None


def _enqueue(client, name="part.gcode", body=b"; test\nG28\n", nozzle=None, material=None):
    params = {}
    if nozzle is not None:
        params["required_nozzle"] = nozzle
    if material is not None:
        params["required_material"] = material
    r = client.post("/api/jobs", params=params,
                    files={"file": (name, io.BytesIO(body), "text/x.gcode")})
    assert r.status_code == 201
    return r.json()


def test_registration_then_token_after_approval(client):
    code = _register(client)
    assert _get_token(client, code) is None          # 202 before approval
    _approve(client, code)
    token = _get_token(client, code)                 # 200 + Token after
    assert token


def test_telemetry_requires_known_token(client):
    r = client.post("/p/telemetry", json={"state": "IDLE"},
                    headers={"Token": "bogus"})
    assert r.status_code == 403


def test_idle_telemetry_gets_start_url_download_and_serves_file(client):
    code = _register(client, fingerprint="fp-dl", sn="SN-DL")
    _approve(client, code, nozzle=0.4, material="PLA")
    token = _get_token(client, code)
    job = _enqueue(client, body=b"; fleetq gcode\nG28\n")

    r = client.post("/p/telemetry", json={"state": "IDLE"}, headers={"Token": token})
    assert r.status_code == 200
    assert r.headers["Command-Id"] == "1"
    cmd = r.json()
    assert cmd["command"] == "START_URL_DOWNLOAD"
    assert cmd["kwargs"]["printing"] is True
    url = cmd["kwargs"]["url"]

    # The printer would GET this URL — serve the exact bytes we queued.
    path = url.split("testserver", 1)[1]
    dl = client.get(path)
    assert dl.status_code == 200
    assert dl.content == b"; fleetq gcode\nG28\n"

    # Job is now assigned to this push printer.
    j = client.get("/api/jobs").json()[0]
    assert j["status"] == "assigned"
    assert j["assigned_connect_printer_id"] is not None


def test_full_job_lifecycle_via_events_and_telemetry(client):
    code = _register(client, fingerprint="fp-life", sn="SN-LIFE")
    _approve(client, code)
    token = _get_token(client, code)
    _enqueue(client)
    H = {"Token": token}

    cmd = client.post("/p/telemetry", json={"state": "IDLE"}, headers=H).json()
    cmd_id = 1

    # Re-issuing is suppressed while a command is pending.
    assert client.post("/p/telemetry", json={"state": "IDLE"}, headers=H).status_code == 204

    # ACCEPTED clears the pending gate; job still 'assigned' until printing seen.
    client.post("/p/events", json={"event": "ACCEPTED", "command_id": cmd_id}, headers=H)
    assert client.get("/api/jobs").json()[0]["status"] == "assigned"

    # PRINTING telemetry advances the job; FINISHED completes it.
    client.post("/p/telemetry", json={"state": "PRINTING"}, headers=H)
    assert client.get("/api/jobs").json()[0]["status"] == "printing"
    client.post("/p/telemetry", json={"state": "FINISHED"}, headers=H)
    assert client.get("/api/jobs").json()[0]["status"] == "done"


def test_rejected_command_fails_the_job(client):
    code = _register(client, fingerprint="fp-rej", sn="SN-REJ")
    _approve(client, code)
    token = _get_token(client, code)
    _enqueue(client)
    H = {"Token": token}

    client.post("/p/telemetry", json={"state": "IDLE"}, headers=H)
    client.post("/p/events",
                json={"event": "REJECTED", "command_id": 1, "reason": "no filament"},
                headers=H)
    j = client.get("/api/jobs").json()[0]
    assert j["status"] == "failed"
    assert "filament" in (j["error"] or "")


def test_incompatible_job_is_not_pushed(client):
    code = _register(client, fingerprint="fp-mat", sn="SN-MAT")
    _approve(client, code, nozzle=0.4, material="PLA")
    token = _get_token(client, code)
    _enqueue(client, material="PETG")  # printer has PLA -> mismatch

    r = client.post("/p/telemetry", json={"state": "IDLE"}, headers={"Token": token})
    assert r.status_code == 204  # nothing dispatched
    assert client.get("/api/jobs").json()[0]["status"] == "pending"


def test_busy_printer_gets_no_command(client):
    code = _register(client, fingerprint="fp-busy", sn="SN-BUSY")
    _approve(client, code)
    token = _get_token(client, code)
    _enqueue(client)

    r = client.post("/p/telemetry", json={"state": "PRINTING"}, headers={"Token": token})
    assert r.status_code == 204
