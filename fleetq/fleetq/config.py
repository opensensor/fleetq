"""Runtime configuration, sourced from environment variables."""
from __future__ import annotations

import os
from pathlib import Path

# Where the SQLite DB and uploaded g-code files live.
DATA_DIR = Path(os.environ.get("FLEETQ_DATA_DIR", "./data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "fleetq.db"
DB_URL = os.environ.get("FLEETQ_DB_URL", f"sqlite:///{DB_PATH}")

# How often (seconds) the background loop polls each printer and tries to
# dispatch pending queue items.
POLL_INTERVAL = float(os.environ.get("FLEETQ_POLL_INTERVAL", "10"))

# Per-request timeout when talking to a printer's PrusaLink API.
HTTP_TIMEOUT = float(os.environ.get("FLEETQ_HTTP_TIMEOUT", "15"))

# Absolute base URL that push-mode ("phone-home") printers can reach fleetq at.
# Used to build the g-code download URL sent in START_URL_DOWNLOAD commands.
# Must be reachable from the printer's network (a LAN IP, not localhost).
PUBLIC_URL = os.environ.get("FLEETQ_PUBLIC_URL", "").rstrip("/")


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
