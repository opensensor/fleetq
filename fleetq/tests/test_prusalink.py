"""Client tests against a mocked PrusaLink API, asserting the wire contract."""
import httpx
import pytest
import respx

from fleetq.models import PrinterState
from fleetq.prusalink import PrusaLinkClient, map_state

BASE = "http://printer.local"


def client() -> PrusaLinkClient:
    return PrusaLinkClient(BASE, api_key="secret")


@pytest.mark.asyncio
@respx.mock
async def test_status_sends_api_key_and_maps_state():
    route = respx.get(f"{BASE}/api/v1/status").mock(
        return_value=httpx.Response(200, json={"printer": {"state": "PRINTING"}})
    )
    assert await client().state() == PrinterState.printing
    assert route.calls.last.request.headers["X-Api-Key"] == "secret"


@pytest.mark.asyncio
@respx.mock
async def test_job_returns_none_on_204():
    respx.get(f"{BASE}/api/v1/job").mock(return_value=httpx.Response(204))
    assert await client().job() is None


@pytest.mark.asyncio
@respx.mock
async def test_upload_sets_print_and_overwrite_headers():
    route = respx.put(f"{BASE}/api/v1/files/usb/cube.gcode").mock(
        return_value=httpx.Response(201, json={"name": "cube.gcode"})
    )
    await client().upload("usb", "cube.gcode", b"G28\n", print_after=True, overwrite=True)
    req = route.calls.last.request
    assert req.headers["Print-After-Upload"] == "?1"
    assert req.headers["Overwrite"] == "?1"
    assert req.headers["Content-Type"] == "application/octet-stream"
    assert req.content == b"G28\n"


@pytest.mark.asyncio
@respx.mock
async def test_stop_uses_delete():
    route = respx.delete(f"{BASE}/api/v1/job/42").mock(return_value=httpx.Response(204))
    await client().stop(42)
    assert route.calls.last.request.method == "DELETE"


def test_state_mapping_defaults_to_busy_then_unknown():
    assert map_state("READY") == PrinterState.idle
    assert map_state("WEIRD") == PrinterState.busy
    assert map_state(None) == PrinterState.unknown
