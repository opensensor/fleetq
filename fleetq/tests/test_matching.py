"""Tests for g-code requirement parsing and job/printer matching."""
from fleetq.dispatcher import job_matches_printer
from fleetq.gcode import parse_requirements
from fleetq.models import Printer, QueueItem

# A realistic PrusaSlicer config-comment tail.
GCODE_TAIL = b"""
G1 X0 Y0 Z10 F3000
M84
; prusaslicer_config = begin
; nozzle_diameter = 0.4
; filament_type = PETG
; layer_height = 0.2
; prusaslicer_config = end
"""


def test_parse_extracts_nozzle_and_material():
    nozzle, material = parse_requirements(GCODE_TAIL)
    assert nozzle == 0.4
    assert material == "PETG"


def test_parse_from_large_file_tail():
    # Config comments live at the very end after a big body of moves.
    body = b"G1 X1 Y1\n" * 20000  # well over the 64 KB tail window
    data = body + GCODE_TAIL
    nozzle, material = parse_requirements(data)
    assert nozzle == 0.4
    assert material == "PETG"


def test_parse_returns_none_when_absent():
    assert parse_requirements(b"G28\nG1 X0 Y0\nM84\n") == (None, None)


def test_parse_multimaterial_first_wins():
    data = b"; nozzle_diameter = 0.6\n; filament_type = PLA;PETG;ABS\n"
    nozzle, material = parse_requirements(data)
    assert nozzle == 0.6
    assert material == "PLA"


def test_parse_multimaterial_comma_separated():
    nozzle, material = parse_requirements(b"; filament_type = PLA, PETG\n")
    assert material == "PLA"


def test_parse_case_and_spacing_tolerant():
    nozzle, material = parse_requirements(b";NOZZLE_DIAMETER=0.25\n;  Filament_Type =  ASA \n")
    assert nozzle == 0.25
    assert material == "ASA"


def test_parse_tolerates_junk():
    data = b"\x00\x01\xff\xfe garbage \x80\x81; nozzle_diameter = 0.4\n\xff\xfe"
    nozzle, _ = parse_requirements(data)
    assert nozzle == 0.4


def _printer(nozzle=0.4, material="PLA"):
    return Printer(name="p", base_url="http://x", nozzle_diameter=nozzle, material=material)


def _job(nozzle=None, material=None):
    return QueueItem(
        filename="a.gcode", stored_path="/x",
        required_nozzle=nozzle, required_material=material,
    )


def test_match_exact_true():
    assert job_matches_printer(_job(0.4, "PLA"), _printer(0.4, "PLA"))


def test_match_nozzle_tolerance():
    assert job_matches_printer(_job(0.4, "PLA"), _printer(0.405, "PLA"))


def test_match_nozzle_mismatch_false():
    assert not job_matches_printer(_job(0.6, "PLA"), _printer(0.4, "PLA"))


def test_match_material_mismatch_false():
    assert not job_matches_printer(_job(0.4, "PETG"), _printer(0.4, "PLA"))


def test_match_material_case_insensitive():
    assert job_matches_printer(_job(0.4, "petg"), _printer(0.4, "PETG"))


def test_match_unknown_job_requirements_permissive():
    assert job_matches_printer(_job(None, None), _printer(0.4, "PLA"))


def test_match_unknown_printer_capabilities_permissive():
    assert job_matches_printer(_job(0.6, "ABS"), _printer(0, ""))
