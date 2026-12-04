"""CI-visible mirror of the synthetic native display contract tests.

Foundation CI runs ``unittest discover -s tests``; the authored tests live under
``scratch/native_host_wiring/tests/`` in #754 and would otherwise be invisible.
This mirror imports that module's TestCase classes without duplicating vectors.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_SOURCE = (Path(__file__).resolve().parents[1]
           / "scratch/native_host_wiring/tests/test_native_display_contract.py")
_spec = importlib.util.spec_from_file_location("native_display_contract_tests", _SOURCE)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

ScreenObservationTests = _module.ScreenObservationTests
ProducerTests = _module.ProducerTests
WireTests = _module.WireTests
SourceBoundaryTests = _module.SourceBoundaryTests
