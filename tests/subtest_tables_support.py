"""Row-table assertions for reclaimed test modules.

Each helper takes the test case first, runs the rows it is given in order, and
gives every row its own ``subTest`` label and its own assertion call.  The
call site keeps the whole table as data, so the wording of a row is visible at
the call site and a failure names that row.

Readings are thunks: the operand is evaluated *inside* the row, exactly once,
in the order the separate statements evaluated it.  A row that raises fails
that row alone.

Parameter names carry a ``_row_`` prefix on purpose.  A lambda written at the
call site closes over the *test's* locals, and it is defined outside these
helpers, so no call-site lambda can capture a helper parameter; the prefix
keeps that true for any static analyser that inlines the helper body, too.
"""
from __future__ import annotations


def assert_rows(_row_case, _row_table):
    """Run ``(label, check, actual, expected)`` rows, one subTest row each."""
    for _row_label, _row_check, _row_actual, _row_expected in _row_table:
        with _row_case.subTest(row=_row_label):
            _row_check(_row_actual(), _row_expected())


def assert_one_rows(_row_case, _row_table):
    """Run ``(label, check, actual)`` rows, one subTest row each."""
    for _row_label, _row_check, _row_actual in _row_table:
        with _row_case.subTest(row=_row_label):
            _row_check(_row_actual())
