"""CI-visible mirror of tools.build.tests.test_classic_build_gate: negative cases.

The ten bundle mutations are defined once in the tool-scoped module and
imported here. The split keeps this group's fixtures out of the module that
carries the 93 s full-gate selftest, so neither shard pays for the other.
"""

from tools.build.tests.test_classic_build_gate import (  # noqa: F401
    NegativeControlTests,
)
