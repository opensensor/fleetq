"""Parse compatibility requirements from g-code config comments.

PrusaSlicer / SuperSlicer append a block of config comments, usually near the
END of the file, e.g.::

    ; nozzle_diameter = 0.4
    ; filament_type = PLA

For multi-material prints ``filament_type`` may list several values separated
by ``;`` or ``,`` (e.g. ``PLA;PETG``) — we take the first.
"""
from __future__ import annotations

import re
from typing import Optional

# Scan this many bytes from the head and the tail of the file. The config
# block is normally at the very end, but PrusaSlicer also writes a header block.
_SCAN = 64 * 1024

_NOZZLE_RE = re.compile(r"nozzle_diameter\s*=\s*([0-9]*\.?[0-9]+)", re.IGNORECASE)
_MATERIAL_RE = re.compile(r"filament_type\s*=\s*([^\r\n]+)", re.IGNORECASE)


def _search(text: str) -> tuple[Optional[float], Optional[str]]:
    nozzle: Optional[float] = None
    material: Optional[str] = None

    m = _NOZZLE_RE.search(text)
    if m:
        try:
            nozzle = float(m.group(1))
        except ValueError:
            nozzle = None

    m = _MATERIAL_RE.search(text)
    if m:
        raw = m.group(1).strip()
        # multi-material: several values separated by ; or , -> first wins
        first = re.split(r"[;,]", raw)[0].strip()
        if first:
            material = first

    return nozzle, material


def parse_requirements(data: bytes) -> tuple[Optional[float], Optional[str]]:
    """Return ``(nozzle, material)`` parsed from g-code config comments.

    Missing keys yield ``None``. Robust against binary/garbage bytes.
    """
    if not data:
        return None, None

    if len(data) <= 2 * _SCAN:
        chunks = [data]
    else:
        chunks = [data[:_SCAN], data[-_SCAN:]]

    nozzle: Optional[float] = None
    material: Optional[str] = None
    for chunk in chunks:
        text = chunk.decode("utf-8", errors="ignore")
        n, mat = _search(text)
        if nozzle is None:
            nozzle = n
        if material is None:
            material = mat
        if nozzle is not None and material is not None:
            break

    return nozzle, material
