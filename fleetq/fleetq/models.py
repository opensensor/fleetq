"""Database models and API schemas."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.utcnow()


class PrinterState(str, Enum):
    """Normalized printer state, mapped from PrusaLink's `state` field."""

    unknown = "unknown"
    offline = "offline"      # unreachable
    idle = "idle"            # ready to accept a new print
    printing = "printing"
    paused = "paused"
    finished = "finished"    # print completed, may need user to clear the bed
    attention = "attention"  # needs user attention (e.g. filament runout)
    error = "error"
    busy = "busy"            # transient: heating, homing, etc.

    @property
    def can_accept_print(self) -> bool:
        return self in (PrinterState.idle, PrinterState.finished)


class JobStatus(str, Enum):
    pending = "pending"      # in queue, waiting for a free printer
    assigned = "assigned"    # uploading to a printer
    printing = "printing"    # confirmed printing on a printer
    done = "done"
    failed = "failed"
    canceled = "canceled"


# --- Tables --------------------------------------------------------------

class Printer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    base_url: str                       # e.g. "http://192.168.1.50"
    api_key: str = ""
    storage: str = "usb"                # PrusaLink storage name to upload into
    enabled: bool = True
    nozzle_diameter: float = 0.4
    material: str = ""                   # loaded filament type, "" = unknown
    last_state: PrinterState = PrinterState.unknown
    last_seen: Optional[datetime] = None
    last_error: Optional[str] = None


class QueueItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    filename: str                       # original g-code filename
    stored_path: str                    # absolute path of the saved upload
    size: int = 0
    status: JobStatus = JobStatus.pending
    target_printer_id: Optional[int] = None    # None = any eligible printer
    assigned_printer_id: Optional[int] = None          # a pull-mode PrusaLink printer
    assigned_connect_printer_id: Optional[int] = None  # a push-mode Connect printer
    required_nozzle: Optional[float] = None
    required_material: Optional[str] = None
    remote_path: Optional[str] = None          # path used on the printer
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ConnectPrinter(SQLModel, table=True):
    """A printer that 'phones home' to fleetq's local Connect server.

    Unlike `Printer` (which we poll), these push telemetry to us and receive
    commands in the telemetry response — the same protocol the firmware uses
    to talk to connect.prusa3d.com.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    sn: str = ""                          # printer serial number
    fingerprint: str = Field(index=True)  # stable per-printer identifier
    printer_type: str = ""                # e.g. "1.3.1" (PrinterType tuple)
    firmware: str = ""
    name: str = ""                        # user-friendly, set at approval
    code: Optional[str] = None            # temporary registration code
    token: Optional[str] = Field(default=None, index=True)  # persistent, set on approval
    approved: bool = False
    nozzle_diameter: float = 0.4
    material: str = ""
    last_state: PrinterState = PrinterState.unknown
    last_seen: Optional[datetime] = None
    last_telemetry: Optional[str] = None  # raw JSON of the most recent telemetry
    active_job_id: Optional[int] = None   # QueueItem currently pushed to it
    pending_command_id: Optional[int] = None  # command awaiting ACCEPTED/REJECTED
    last_command_id: int = 0              # monotonic command id allocator
    last_error: Optional[str] = None


# --- API request schemas -------------------------------------------------

class PrinterCreate(SQLModel):
    name: str
    base_url: str
    api_key: str = ""
    storage: str = "usb"
    enabled: bool = True
    nozzle_diameter: float = 0.4
    material: str = ""


class ConnectPrinterApprove(SQLModel):
    name: str = ""
    nozzle_diameter: float = 0.4
    material: str = ""
