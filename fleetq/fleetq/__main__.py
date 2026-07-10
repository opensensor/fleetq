"""Entry point: `python -m fleetq` or the `fleetq` console script."""
from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.environ.get("FLEETQ_HOST", "0.0.0.0")
    port = int(os.environ.get("FLEETQ_PORT", "8000"))
    uvicorn.run("fleetq.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
