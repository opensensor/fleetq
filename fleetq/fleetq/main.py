"""FastAPI app: printer registry, job queue, and manual controls."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from . import config
from .db import get_session, init_db
from .connect_server import router as connect_router
from .dispatcher import run_loop
from .gcode import parse_requirements
from .models import (
    JobStatus,
    Printer,
    PrinterCreate,
    QueueItem,
)
from .prusalink import PrusaLinkClient, PrusaLinkError

log = logging.getLogger("fleetq")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    init_db()
    stop = asyncio.Event()
    task = asyncio.create_task(run_loop(stop))
    try:
        yield
    finally:
        stop.set()
        await task


app = FastAPI(title="fleetq", version="0.1.0", lifespan=lifespan)


def session_dep():
    with get_session() as session:
        yield session


def _get_printer(session: Session, printer_id: int) -> Printer:
    printer = session.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(404, "printer not found")
    return printer


def _client(printer: Printer) -> PrusaLinkClient:
    return PrusaLinkClient(printer.base_url, printer.api_key, config.HTTP_TIMEOUT)


# --- Printers ------------------------------------------------------------

@app.get("/api/printers")
def list_printers(session: Session = Depends(session_dep)):
    return session.exec(select(Printer)).all()


@app.post("/api/printers", status_code=201)
def add_printer(body: PrinterCreate, session: Session = Depends(session_dep)):
    printer = Printer.model_validate(body)
    session.add(printer)
    session.commit()
    session.refresh(printer)
    return printer


@app.delete("/api/printers/{printer_id}", status_code=204)
def delete_printer(printer_id: int, session: Session = Depends(session_dep)):
    printer = _get_printer(session, printer_id)
    session.delete(printer)
    session.commit()


@app.get("/api/printers/{printer_id}/status")
async def printer_status(printer_id: int, session: Session = Depends(session_dep)):
    printer = _get_printer(session, printer_id)
    try:
        return await _client(printer).status()
    except PrusaLinkError as exc:
        raise HTTPException(502, str(exc)) from exc


# --- Queue ---------------------------------------------------------------

@app.get("/api/jobs")
def list_jobs(session: Session = Depends(session_dep)):
    return session.exec(select(QueueItem).order_by(QueueItem.created_at)).all()


@app.post("/api/jobs", status_code=201)
async def enqueue(
    file: UploadFile,
    target_printer_id: int | None = None,
    required_nozzle: float | None = None,
    required_material: str | None = None,
    session: Session = Depends(session_dep),
):
    """Upload g-code into the queue. It is dispatched to a printer by the loop."""
    config.ensure_dirs()
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty file")

    if target_printer_id is not None and session.get(Printer, target_printer_id) is None:
        raise HTTPException(404, "target printer not found")

    # Parse requirements from the g-code; explicit query params override.
    parsed_nozzle, parsed_material = parse_requirements(data)
    nozzle = required_nozzle if required_nozzle is not None else parsed_nozzle
    material = required_material if required_material is not None else parsed_material

    job = QueueItem(
        filename=Path(file.filename or "print.gcode").name,
        stored_path="",  # set after we know the id
        size=len(data),
        target_printer_id=target_printer_id,
        required_nozzle=nozzle,
        required_material=material,
    )
    session.add(job)
    session.commit()
    session.refresh(job)

    dest = config.UPLOAD_DIR / f"{job.id}__{job.filename}"
    dest.write_bytes(data)
    job.stored_path = str(dest)
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


@app.delete("/api/jobs/{job_id}", status_code=204)
def cancel_job(job_id: int, session: Session = Depends(session_dep)):
    job = session.get(QueueItem, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    if job.status in (JobStatus.pending, JobStatus.assigned):
        job.status = JobStatus.canceled
        job.updated_at = datetime.utcnow()
        session.add(job)
        session.commit()
    return None


# --- Manual controls (pass-through to the assigned printer) --------------

async def _control(session: Session, job_id: int, action: str) -> None:
    job = session.get(QueueItem, job_id)
    if job is None or job.assigned_printer_id is None:
        raise HTTPException(404, "no active job on a printer")
    printer = _get_printer(session, job.assigned_printer_id)
    client = _client(printer)
    remote = await client.job()
    remote_id = (remote or {}).get("id")
    if remote_id is None:
        raise HTTPException(409, "printer reports no running job")
    try:
        await getattr(client, action)(remote_id)
    except PrusaLinkError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post("/api/jobs/{job_id}/pause")
async def pause_job(job_id: int, session: Session = Depends(session_dep)):
    await _control(session, job_id, "pause")
    return {"ok": True}


@app.post("/api/jobs/{job_id}/resume")
async def resume_job(job_id: int, session: Session = Depends(session_dep)):
    await _control(session, job_id, "resume")
    return {"ok": True}


@app.post("/api/jobs/{job_id}/stop")
async def stop_job(job_id: int, session: Session = Depends(session_dep)):
    await _control(session, job_id, "stop")
    job = session.get(QueueItem, job_id)
    if job:
        job.status = JobStatus.canceled
        job.updated_at = datetime.utcnow()
        session.add(job)
        session.commit()
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version}


# --- Phase 2: local Connect server (printer "phone-home" protocol) --------
# Included BEFORE the catch-all static mount so /p/* and /connect/* resolve.
app.include_router(connect_router)


# --- Static dashboard ----------------------------------------------------
# Mounted LAST so the catch-all at "/" does not shadow the /api routes above
# (FastAPI matches routes in declaration order).
_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_DIR.mkdir(exist_ok=True)
app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="ui")
