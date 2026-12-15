"""Three-argument row-table assertions for the dock launch observation carry.

The shared ``subtest_tables_support`` helpers cover one- and two-argument
assertions only. A folded group that still passes an assertion message needs a
third operand evaluated exactly once, in its own row, with the same message
the separate statements carried. Adding a helper here keeps those messages
byte-for-byte instead of dropping them to squeeze into a two-argument table.
"""
from __future__ import annotations


def assert_rows3(_row_case, _row_table):
    """Run ``(label, check, actual, expected, message)`` rows, one subTest each."""
    for _row_label, _row_check, _row_actual, _row_expected, _row_message in _row_table:
        with _row_case.subTest(row=_row_label):
            _row_check(_row_actual(), _row_expected(), _row_message)
