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

The ``require_*`` helpers are the same idea for the container idiom:
``require_each`` in twenty-seven modules, ``forbid_each`` in fourteen and
``require_values`` in eleven was each AST-identical to its copies -- the same
needles, in the same direction, against the same container -- so there is one
definition now and a module that still writes its own is a copy this pass did
not reach, not a deliberate variation.  ``require_flags`` is the same loop with
``assertIs``, so a truthy stand-in cannot pass for ``True``.

``require_values`` takes an iterable of ``(key, value)`` pairs or a mapping.
The pair form is what the modules it was lifted from pass; the mapping form
lets a caller that asserts six fields of one document say so once instead of
in six ``assertEqual`` lines that the same document's other test module also
writes.  A key absent from ``view`` still raises inside its own ``subTest``
row, which is what the six separate lines did.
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


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def forbid_each(case, container, needles):
    """Assert no needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertNotIn(needle, container)


def require_values(case, view, rows):
    """Assert ``view[key]`` equals each table value (one subTest row each)."""
    for key, value in (rows.items() if hasattr(rows, "items") else rows):
        with case.subTest(key=key):
            case.assertEqual(view[key], value)


def require_flags(case, view, rows):
    """Assert ``view[key]`` is the table's bool (one subTest row each)."""
    for key, value in rows:
        with case.subTest(key=key):
            case.assertIs(view[key], value)
