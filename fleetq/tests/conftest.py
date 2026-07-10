"""Point fleetq at a throwaway data dir before any fleetq module is imported,
so tests never touch a real DB or upload directory."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="fleetq-test-")
os.environ.setdefault("FLEETQ_DATA_DIR", _tmp)
os.environ.setdefault("FLEETQ_DB_URL", f"sqlite:///{_tmp}/test.db")
os.environ.setdefault("FLEETQ_PUBLIC_URL", "http://testserver")
os.environ.setdefault("FLEETQ_POLL_INTERVAL", "3600")  # keep the loop out of the way
