"""Data update coordinator for the fleetq integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, EVENT_JOB_FAILED, EVENT_JOB_FINISHED, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

# Terminal job statuses we watch for firing bus events.
_STATUS_DONE = "done"
_STATUS_FAILED = "failed"

# Reasonable per-request timeout for the local fleetq server.
_TIMEOUT = aiohttp.ClientTimeout(total=10)


class FleetqDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinate polling of the fleetq REST API."""

    def __init__(self, hass: HomeAssistant, base_url: str) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.base_url = base_url.rstrip("/")
        self._session = async_get_clientsession(hass)
        # Map of job_id -> last seen status, used to detect transitions.
        self._job_status: dict[Any, str] = {}

    # ------------------------------------------------------------------
    # Low-level HTTP helpers
    # ------------------------------------------------------------------
    def _url(self, path: str) -> str:
        """Build a full URL for an API path."""
        return f"{self.base_url}{path}"

    async def _get_json(self, path: str) -> Any:
        """GET a JSON document from the fleetq server."""
        async with self._session.get(self._url(path), timeout=_TIMEOUT) as resp:
            resp.raise_for_status()
            return await resp.json()

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch all fleetq state concurrently."""
        try:
            health, printers, jobs, connect_printers = await asyncio.gather(
                self._get_json("/api/health"),
                self._get_json("/api/printers"),
                self._get_json("/api/jobs"),
                self._get_json("/api/connect/printers"),
            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise UpdateFailed(f"Error communicating with fleetq: {err}") from err

        if not isinstance(health, dict) or health.get("status") != "ok":
            raise UpdateFailed(f"fleetq health check failed: {health!r}")

        data: dict[str, Any] = {
            "version": health.get("version"),
            "printers": printers or [],
            "jobs": jobs or [],
            "connect_printers": connect_printers or [],
        }

        self._fire_job_events(data["jobs"])
        return data

    def _fire_job_events(self, jobs: list[dict[str, Any]]) -> None:
        """Fire bus events when jobs newly reach a terminal status."""
        new_status: dict[Any, str] = {}
        for job in jobs:
            job_id = job.get("id")
            status = job.get("status")
            new_status[job_id] = status
            previous = self._job_status.get(job_id)
            if status == previous:
                continue
            if status == _STATUS_DONE:
                self.hass.bus.async_fire(EVENT_JOB_FINISHED, dict(job))
            elif status == _STATUS_FAILED:
                self.hass.bus.async_fire(EVENT_JOB_FAILED, dict(job))
        self._job_status = new_status

    # ------------------------------------------------------------------
    # Write helpers (used by services and buttons)
    # ------------------------------------------------------------------
    async def async_job_action(self, job_id: int, action: str) -> None:
        """Pause, resume or stop the active print of a job."""
        if action not in ("pause", "resume", "stop"):
            raise ValueError(f"Unsupported job action: {action}")
        await self._post(f"/api/jobs/{job_id}/{action}")
        await self.async_request_refresh()

    async def async_cancel_job(self, job_id: int) -> None:
        """Cancel (delete) a pending job."""
        async with self._session.delete(
            self._url(f"/api/jobs/{job_id}"), timeout=_TIMEOUT
        ) as resp:
            resp.raise_for_status()
        await self.async_request_refresh()

    async def async_enqueue(
        self,
        file_bytes: bytes,
        filename: str,
        target_printer_id: int | None = None,
        required_nozzle: float | None = None,
        required_material: str | None = None,
    ) -> None:
        """Enqueue a g-code file by POSTing multipart form data."""
        params: dict[str, Any] = {}
        if target_printer_id is not None:
            params["target_printer_id"] = target_printer_id
        if required_nozzle is not None:
            params["required_nozzle"] = required_nozzle
        if required_material is not None:
            params["required_material"] = required_material

        form = aiohttp.FormData()
        form.add_field(
            "file",
            file_bytes,
            filename=filename,
            content_type="application/octet-stream",
        )
        async with self._session.post(
            self._url("/api/jobs"),
            data=form,
            params=params,
            timeout=_TIMEOUT,
        ) as resp:
            resp.raise_for_status()
        await self.async_request_refresh()

    async def async_approve_connect_printer(
        self,
        printer_id: int,
        name: str,
        nozzle_diameter: float = 0.4,
        material: str = "PLA",
    ) -> None:
        """Approve a pending push-mode (connect) printer."""
        payload = {
            "name": name,
            "nozzle_diameter": nozzle_diameter,
            "material": material,
        }
        await self._post(
            f"/api/connect/printers/{printer_id}/approve", json=payload
        )
        await self.async_request_refresh()

    async def _post(self, path: str, json: Any | None = None) -> Any:
        """POST to a fleetq endpoint and return the parsed JSON (if any)."""
        async with self._session.post(
            self._url(path), json=json, timeout=_TIMEOUT
        ) as resp:
            resp.raise_for_status()
            if resp.content_type == "application/json":
                return await resp.json()
            return None
