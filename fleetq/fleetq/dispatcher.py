"""Background loop: poll printer states and dispatch queued jobs.

Runs one pass every FLEETQ_POLL_INTERVAL seconds:
  1. Poll each enabled printer's status (async, concurrently).
  2. Reconcile in-flight jobs: a printer that has returned to idle/finished
     after printing marks its assigned job `done`.
  3. Dispatch: for each idle printer, pick the oldest eligible pending job
     and upload it with Print-After-Upload.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from pathlib import Path

import httpx
from sqlmodel import select

from . import config
from .db import get_session
from .models import JobStatus, Printer, PrinterState, QueueItem
from .prusalink import PrusaLinkClient, PrusaLinkError, map_state

log = logging.getLogger("fleetq.dispatcher")


def _client(printer: Printer) -> PrusaLinkClient:
    return PrusaLinkClient(printer.base_url, printer.api_key, config.HTTP_TIMEOUT)


async def poll_printer(printer: Printer, http: httpx.AsyncClient) -> PrinterState:
    """Return the current normalized state, updating the row in place."""
    client = _client(printer)
    try:
        data = await client.status(client=http)
        raw = (data.get("printer") or {}).get("state")
        printer.last_state = map_state(raw)
        printer.last_seen = datetime.utcnow()
        printer.last_error = None
    except PrusaLinkError as exc:
        printer.last_state = PrinterState.offline
        printer.last_error = str(exc)
    return printer.last_state


_NOZZLE_TOL = 0.01


def job_matches_printer(job: QueueItem, printer: Printer) -> bool:
    """Whether ``job``'s requirements are compatible with ``printer``.

    Permissive: an unknown requirement or capability never blocks dispatch.
      * Nozzle: if both known (job.required_nozzle set, printer.nozzle_diameter
        truthy), they must be equal within 0.01.
      * Material: if both set (non-empty), they must match case-insensitively.
    """
    if job.required_nozzle is not None and printer.nozzle_diameter:
        if abs(job.required_nozzle - printer.nozzle_diameter) > _NOZZLE_TOL:
            return False

    req_mat = (job.required_material or "").strip()
    have_mat = (printer.material or "").strip()
    if req_mat and have_mat:
        if req_mat.casefold() != have_mat.casefold():
            return False

    return True


def _eligible_job(session, printer: Printer) -> QueueItem | None:
    """Oldest compatible pending job targeted at this printer, or at any."""
    stmt = (
        select(QueueItem)
        .where(QueueItem.status == JobStatus.pending)
        .where(
            (QueueItem.target_printer_id == printer.id)
            | (QueueItem.target_printer_id == None)  # noqa: E711
        )
        .order_by(QueueItem.created_at)
    )
    for job in session.exec(stmt):
        if job_matches_printer(job, printer):
            return job
    return None


async def dispatch_to(printer: Printer, job: QueueItem, http: httpx.AsyncClient) -> None:
    """Upload a job's g-code to a printer and start it."""
    client = _client(printer)
    data = Path(job.stored_path).read_bytes()
    remote = job.filename
    await client.upload(
        printer.storage, remote, data, print_after=True, overwrite=True, client=http
    )
    job.status = JobStatus.printing
    job.assigned_printer_id = printer.id
    job.remote_path = remote
    job.updated_at = datetime.utcnow()
    log.info("Dispatched job %s (%s) to printer %s", job.id, job.filename, printer.name)


async def tick() -> None:
    """One full poll + reconcile + dispatch pass."""
    with get_session() as session:
        printers = list(session.exec(select(Printer).where(Printer.enabled == True)))  # noqa: E712
        if not printers:
            return

        async with httpx.AsyncClient(timeout=config.HTTP_TIMEOUT) as http:
            await asyncio.gather(*(poll_printer(p, http) for p in printers))

            for printer in printers:
                # 1. Reconcile: printing job whose printer is now free -> done.
                if printer.last_state.can_accept_print:
                    active = session.exec(
                        select(QueueItem)
                        .where(QueueItem.assigned_printer_id == printer.id)
                        .where(QueueItem.status == JobStatus.printing)
                    ).first()
                    if active:
                        active.status = JobStatus.done
                        active.updated_at = datetime.utcnow()
                        log.info("Job %s finished on %s", active.id, printer.name)

                # 2. Dispatch: if free and no active job, take the next in queue.
                if printer.last_state.can_accept_print:
                    busy = session.exec(
                        select(QueueItem)
                        .where(QueueItem.assigned_printer_id == printer.id)
                        .where(QueueItem.status == JobStatus.printing)
                    ).first()
                    if busy is None:
                        job = _eligible_job(session, printer)
                        if job is not None:
                            job.status = JobStatus.assigned
                            session.add(job)
                            session.commit()
                            try:
                                await dispatch_to(printer, job, http)
                            except (PrusaLinkError, OSError) as exc:
                                job.status = JobStatus.failed
                                job.error = str(exc)
                                job.updated_at = datetime.utcnow()
                                log.warning("Dispatch failed for job %s: %s", job.id, exc)

                session.add(printer)
            session.commit()


async def run_loop(stop: asyncio.Event) -> None:
    log.info("Dispatcher loop started (interval=%ss)", config.POLL_INTERVAL)
    while not stop.is_set():
        try:
            await tick()
        except Exception:  # keep the loop alive across unexpected errors
            log.exception("Dispatcher tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=config.POLL_INTERVAL)
        except asyncio.TimeoutError:
            pass
