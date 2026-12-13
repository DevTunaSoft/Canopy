"""CI-visible mirror of tools.build.tests.test_classic_build_gate: green cases.

Holds the green synthetic-bundle, PNG-parser, full-gate selftest and opt-in
real-evidence cases. They are defined once in the tool-scoped module and
imported here; the split exists so sharding can run the selftest without also
carrying the pin-contract and negative-control groups in the same module.
"""

from tools.build.tests.test_classic_build_gate import (  # noqa: F401
    GreenTests,
    RealEvidenceTests,
)
