"""Local PrusaConnect server — the "phone-home" endpoint printers push to.

This reimplements the *server* side of the printer<->Connect protocol, whose
*client* side is the open-source `prusa.connect.sdk.printer` package that Prusa
firmware runs. Point a printer's Connect host at fleetq and it will register
here, receive a token, stream telemetry, and accept print commands — no cloud.

Protocol (verified against prusa-connect-sdk-printer 0.8.1):

  POST /p/register   body {sn,fingerprint,printer_type,firmware}
                     -> 200 + header `Code: <temp>`
  GET  /p/register   header `Code: <temp>`
                     -> 202 while pending, then 200 + header `Token: <token>`
  POST /p/telemetry  header `Token`; body {state, ...}
                     -> 204, OR 200 + header `Command-Id` + JSON {command,kwargs}
  POST /p/events     header `Token`; body {event, command_id, state, ...}  -> 204
  GET  /connect/files/{job_id}/raw   -> raw g-code (target of START_URL_DOWNLOAD)

fleetq-side management (consumed by the dashboard):
  GET  /api/connect/printers
  POST /api/connect/printers/{id}/approve   {name, nozzle_diameter, material}
  DELETE /api/connect/printers/{id}
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from sqlmodel import Session, select

from . import config
from .db import get_session
from .dispatcher import job_matches_printer
from .models import ConnectPrinter, ConnectPrinterApprove, JobStatus, PrinterState, QueueItem
from .prusalink import map_state

log = logging.getLogger("fleetq.connect")

router = APIRouter()


def session_dep():
    with get_session() as session:
        yield session


def _new_code() -> str:
    # Connect codes are short human-transcribable strings; ours mirror that.
    return secrets.token_hex(4).upper()


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def _download_url(request: Request, job_id: int) -> str:
    """Absolute URL a printer can GET the g-code from."""
    base = config.PUBLIC_URL or str(request.base_url).rstrip("/")
    return f"{base}/connect/files/{job_id}/raw"


# --- Printer-facing protocol endpoints -----------------------------------

@router.post("/p/register")
async def register(request: Request, session: Session = Depends(session_dep)):
    """Step 1: printer asks to be registered; we hand back a temporary code."""
    body = await request.json()
    fingerprint = body.get("fingerprint") or request.headers.get("Fingerprint", "")
    if not fingerprint:
        raise HTTPException(400, "missing fingerprint")

    printer = session.exec(
        select(ConnectPrinter).where(ConnectPrinter.fingerprint == fingerprint)
    ).first()
    if printer is None:
        printer = ConnectPrinter(fingerprint=fingerprint)

    printer.sn = body.get("sn", printer.sn)
    printer.printer_type = str(body.get("printer_type", printer.printer_type))
    printer.firmware = str(body.get("firmware", printer.firmware))
    # A fresh (or re-)registration that isn't approved yet gets a new code.
    if not printer.approved:
        printer.code = _new_code()
        printer.token = None
    session.add(printer)
    session.commit()

    log.info("Register request from %s (fp=%s) -> code %s",
             printer.sn or "?", fingerprint[:8], printer.code)
    return Response(status_code=200, headers={"Code": printer.code})


@router.get("/p/register")
def register_poll(
    session: Session = Depends(session_dep),
    code: str = Header(default=""),
):
    """Step 2: printer polls with its Code until an operator approves it,
    then receives its persistent Token."""
    if not code:
        raise HTTPException(400, "missing Code header")
    printer = session.exec(
        select(ConnectPrinter).where(ConnectPrinter.code == code)
    ).first()
    if printer is None:
        raise HTTPException(404, "unknown code")

    if printer.approved and printer.token:
        return Response(status_code=200, headers={"Token": printer.token})
    # 202 Accepted == "keep polling"; the SDK re-queues and retries.
    return Response(status_code=202)


def _auth(session: Session, token: str) -> ConnectPrinter:
    if not token:
        raise HTTPException(401, "missing Token")
    printer = session.exec(
        select(ConnectPrinter).where(ConnectPrinter.token == token)
    ).first()
    if printer is None:
        raise HTTPException(403, "unknown token")
    return printer


def _next_command_id(printer: ConnectPrinter) -> int:
    printer.last_command_id += 1
    return printer.last_command_id


def _eligible_job(session: Session, printer: ConnectPrinter) -> QueueItem | None:
    """Oldest pending, unpinned, compatible job for a push-mode printer."""
    stmt = (
        select(QueueItem)
        .where(QueueItem.status == JobStatus.pending)
        .where(QueueItem.target_printer_id == None)  # noqa: E711  (not pinned to a pull printer)
        .where(QueueItem.assigned_connect_printer_id == None)  # noqa: E711
        .order_by(QueueItem.created_at)
    )
    for job in session.exec(stmt):
        if job_matches_printer(job, printer):
            return job
    return None


def _reconcile(session: Session, printer: ConnectPrinter, state: PrinterState) -> None:
    """Advance the active job's lifecycle from observed printer state."""
    if printer.active_job_id is None:
        return
    job = session.get(QueueItem, printer.active_job_id)
    if job is None or job.status in (JobStatus.done, JobStatus.failed, JobStatus.canceled):
        printer.active_job_id = None
        printer.pending_command_id = None
        return

    # We only conclude "done" once the print has actually been observed running
    # (or the printer explicitly reports FINISHED) — avoids a false completion in
    # the brief IDLE window between issuing the command and the print starting.
    if job.status == JobStatus.printing and state.can_accept_print:
        job.status = JobStatus.done
        job.updated_at = datetime.utcnow()
        printer.active_job_id = None
        printer.pending_command_id = None
        log.info("Connect job %s finished on %s", job.id, printer.name or printer.sn)
    elif state == PrinterState.printing:
        job.status = JobStatus.printing
        job.updated_at = datetime.utcnow()


@router.post("/p/telemetry")
async def telemetry(
    request: Request,
    session: Session = Depends(session_dep),
    token: str = Header(default=""),
):
    printer = _auth(session, token)
    body = await request.json()

    state = map_state(body.get("state"))
    printer.last_state = state
    printer.last_seen = datetime.utcnow()
    printer.last_telemetry = json.dumps(body)
    printer.last_error = None

    _reconcile(session, printer, state)

    # Only dispatch a new job when the printer is free and nothing is in flight.
    if (
        printer.approved
        and printer.active_job_id is None
        and printer.pending_command_id is None
        and state.can_accept_print
    ):
        job = _eligible_job(session, printer)
        if job is not None:
            command_id = _next_command_id(printer)
            job.status = JobStatus.assigned
            job.assigned_connect_printer_id = printer.id
            job.updated_at = datetime.utcnow()
            printer.active_job_id = job.id
            printer.pending_command_id = command_id
            session.add_all([job, printer])
            session.commit()

            payload = {
                "command": "START_URL_DOWNLOAD",
                "kwargs": {
                    "path": f"/usb/{job.filename}",
                    "url": _download_url(request, job.id),
                    "printing": True,
                },
            }
            log.info("Issuing START_URL_DOWNLOAD (cmd %s) for job %s to %s",
                     command_id, job.id, printer.name or printer.sn)
            return JSONResponse(
                content=payload,
                status_code=200,
                headers={"Command-Id": str(command_id)},
            )

    session.add(printer)
    session.commit()
    return Response(status_code=204)  # no command


@router.post("/p/events")
async def events(
    request: Request,
    session: Session = Depends(session_dep),
    token: str = Header(default=""),
):
    printer = _auth(session, token)
    body = await request.json()
    event = (body.get("event") or "").upper()
    command_id = body.get("command_id")
    state = map_state(body.get("state"))

    log.info("Event from %s: %s (cmd=%s, state=%s)",
             printer.name or printer.sn, event, command_id, body.get("state"))

    job = session.get(QueueItem, printer.active_job_id) if printer.active_job_id else None

    if job is not None and command_id == printer.pending_command_id:
        if event == "ACCEPTED":
            # Command taken; download/print underway. Clear the pending gate so
            # the printing<->done lifecycle is driven by telemetry state.
            printer.pending_command_id = None
        elif event in ("REJECTED", "FAILED"):
            job.status = JobStatus.failed
            job.error = body.get("reason") or event
            job.updated_at = datetime.utcnow()
            printer.active_job_id = None
            printer.pending_command_id = None
            log.warning("Connect job %s %s: %s", job.id, event, job.error)

    # Terminal job states may also arrive as events (e.g. FINISHED).
    if job is not None and event in ("FINISHED", "JOB_INFO") and body.get("state"):
        _reconcile(session, printer, state)

    session.add(printer)
    session.commit()
    return Response(status_code=204)


@router.get("/connect/files/{job_id}/raw")
def download_gcode(job_id: int, session: Session = Depends(session_dep)):
    """Serve a queued job's g-code — the target of START_URL_DOWNLOAD."""
    job = session.get(QueueItem, job_id)
    if job is None or not job.stored_path or not Path(job.stored_path).exists():
        raise HTTPException(404, "g-code not found")
    return FileResponse(
        job.stored_path,
        media_type="text/x.gcode",
        filename=job.filename,
    )


# --- fleetq management API (for the dashboard) ---------------------------

@router.get("/api/connect/printers")
def list_connect_printers(session: Session = Depends(session_dep)):
    return session.exec(select(ConnectPrinter)).all()


@router.post("/api/connect/printers/{printer_id}/approve")
def approve(
    printer_id: int,
    body: ConnectPrinterApprove,
    session: Session = Depends(session_dep),
):
    """Approve a pending registration — the local equivalent of clicking
    'Add printer' in Connect Web. Mints the persistent token."""
    printer = session.get(ConnectPrinter, printer_id)
    if printer is None:
        raise HTTPException(404, "connect printer not found")
    printer.approved = True
    printer.token = printer.token or _new_token()
    printer.name = body.name or printer.name or printer.sn or "Connect printer"
    printer.nozzle_diameter = body.nozzle_diameter
    printer.material = body.material
    session.add(printer)
    session.commit()
    session.refresh(printer)
    return printer


@router.delete("/api/connect/printers/{printer_id}", status_code=204)
def delete_connect_printer(printer_id: int, session: Session = Depends(session_dep)):
    printer = session.get(ConnectPrinter, printer_id)
    if printer is None:
        raise HTTPException(404, "connect printer not found")
    session.delete(printer)
    session.commit()
