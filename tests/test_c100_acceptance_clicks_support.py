"""Counted fold driver for the acceptance click-gate contract module.

Every scenario is a (label, setup, check) row in a literal table in the test
module.  The driver gives each row the fresh fixture state a separate test
method used to get from unittest, and names the row in a subTest so a failure
identifies the exact scenario.
"""


def run_cases(t, cases):
    """Run each labelled row with a fresh setUp, as its own method did."""
    for label, setup, check in cases:
        with t.subTest(case=label):
            t.setUp()
            check(t, setup(t))
