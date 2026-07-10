"""Async client for the PrusaLink local HTTP API (`/api/v1`).

Contract verified against prusa3d/Prusa-Link source (prusa/link/web/*.py):

  * Auth:            X-Api-Key: <key>   (HTTP Digest is the fallback; unused here)
  * Info:            GET    /api/v1/info
  * Status:          GET    /api/v1/status
  * Current job:     GET    /api/v1/job                  (204 when idle)
  * List files:      GET    /api/v1/files/{storage}
  * Upload + print:  PUT    /api/v1/files/{storage}/{path}
                        body    = raw g-code bytes
                        headers = Content-Type: application/octet-stream
                                  Print-After-Upload: ?1   (structured-field bool)
                                  Overwrite: ?1
  * Pause / resume:  PUT    /api/v1/job/{job_id}/{pause|resume}
  * Stop:            DELETE /api/v1/job/{job_id}
"""
from __future__ import annotations

from typing import Any, Optional

import httpx

from .models import PrinterState


class PrusaLinkError(Exception):
    """Raised when the printer's API returns an error or is unreachable."""


# PrusaLink `state` (upper-case, from prusa.connect.printer.const.State) ->
# our normalized PrinterState.
_STATE_MAP = {
    "IDLE": PrinterState.idle,
    "READY": PrinterState.idle,
    "PRINTING": PrinterState.printing,
    "PAUSED": PrinterState.paused,
    "FINISHED": PrinterState.finished,
    "STOPPED": PrinterState.finished,
    "ATTENTION": PrinterState.attention,
    "ERROR": PrinterState.error,
    "BUSY": PrinterState.busy,
}


def map_state(raw: Optional[str]) -> PrinterState:
    if not raw:
        return PrinterState.unknown
    return _STATE_MAP.get(raw.upper(), PrinterState.busy)


def _bool_header(value: bool) -> str:
    return "?1" if value else "?0"


class PrusaLinkClient:
    def __init__(self, base_url: str, api_key: str = "", timeout: float = 15.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self, extra: Optional[dict] = None) -> dict:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        if extra:
            headers.update(extra)
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[dict] = None,
        content: Optional[bytes] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"

        async def _do(cl: httpx.AsyncClient) -> httpx.Response:
            return await cl.request(
                method, url, headers=self._headers(headers), content=content
            )

        try:
            if client is not None:
                resp = await _do(client)
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as cl:
                    resp = await _do(cl)
        except httpx.HTTPError as exc:
            raise PrusaLinkError(f"{method} {path}: {exc}") from exc

        if resp.status_code >= 400:
            raise PrusaLinkError(
                f"{method} {path} -> {resp.status_code}: {resp.text[:200]}"
            )
        return resp

    @staticmethod
    def _json_or_none(resp: httpx.Response) -> Optional[dict]:
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # --- Read operations -------------------------------------------------

    async def info(self, client: Optional[httpx.AsyncClient] = None) -> dict:
        return (await self._request("GET", "/api/v1/info", client=client)).json()

    async def status(self, client: Optional[httpx.AsyncClient] = None) -> dict:
        return (await self._request("GET", "/api/v1/status", client=client)).json()

    async def job(self, client: Optional[httpx.AsyncClient] = None) -> Optional[dict]:
        return self._json_or_none(
            await self._request("GET", "/api/v1/job", client=client)
        )

    async def list_files(
        self, storage: str, client: Optional[httpx.AsyncClient] = None
    ) -> dict:
        return (
            await self._request("GET", f"/api/v1/files/{storage}", client=client)
        ).json()

    async def state(self, client: Optional[httpx.AsyncClient] = None) -> PrinterState:
        """Convenience: fetch status and return the normalized state."""
        data = await self.status(client=client)
        raw = (data.get("printer") or {}).get("state")
        return map_state(raw)

    # --- Write operations ------------------------------------------------

    async def upload(
        self,
        storage: str,
        remote_path: str,
        data: bytes,
        *,
        print_after: bool = True,
        overwrite: bool = True,
        client: Optional[httpx.AsyncClient] = None,
    ) -> Optional[dict]:
        headers = {
            "Content-Type": "application/octet-stream",
            "Print-After-Upload": _bool_header(print_after),
            "Overwrite": _bool_header(overwrite),
        }
        path = f"/api/v1/files/{storage}/{remote_path.lstrip('/')}"
        resp = await self._request(
            "PUT", path, headers=headers, content=data, client=client
        )
        return self._json_or_none(resp)

    async def pause(
        self, job_id: int, client: Optional[httpx.AsyncClient] = None
    ) -> None:
        await self._request("PUT", f"/api/v1/job/{job_id}/pause", client=client)

    async def resume(
        self, job_id: int, client: Optional[httpx.AsyncClient] = None
    ) -> None:
        await self._request("PUT", f"/api/v1/job/{job_id}/resume", client=client)

    async def stop(
        self, job_id: int, client: Optional[httpx.AsyncClient] = None
    ) -> None:
        await self._request("DELETE", f"/api/v1/job/{job_id}", client=client)
