"""CI-visible mirror of tools.build.tests.test_classic_build_gate: pin contract.

Foundation CI runs ``unittest discover -s tests``; the regression cases are
defined once in ``tools/build/tests/test_classic_build_gate.py``. This module
exposes only the source-pin group, so a shard that contains it does not pay for
the synthetic-bundle selftest or the negative-control group. The sibling
modules ``test_classic_build_gate_green`` and ``test_classic_build_gate_negative``
carry the other two groups; ``test_classic_build_gate_split`` freezes the split.
"""

from tools.build.tests.test_classic_build_gate import (  # noqa: F401
    PinContractTests,
)
