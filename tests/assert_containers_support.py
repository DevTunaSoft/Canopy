"""One row per needle: the assertion loops the source-contract modules share.

Twenty-nine modules used to carry their own copy of the same five-line loop --
open a ``subTest`` row, assert one value, move on -- which made every one of
them longer without making any of them different.  The loop is a fixture
concern, not the subject of any test, so it lives here, in a file that
``collect_suite_cost`` never counts: only ``tests/test_*.py`` is measured, so a
``_support`` module costs nothing however many modules import it.

Every function takes the test case as its first argument so the assertion is
still recorded against the running test with its own subTest row, its own
failure label and its own traceback frame.  Behaviour is byte-for-byte the loop
each module used to spell out:

* ``require_each`` -- every needle must appear in the container;
* ``forbid_each`` -- no needle may appear in the container;
* ``require_values`` -- ``view[key] == value`` for every row;
* ``require_flags`` -- ``view[key] is value`` for every row (identity, so a
  truthy stand-in cannot pass for ``True``).

The row label stays the needle, the key, and the key respectively, which is
what the modules' failure messages and their ``subTest`` counts already
promised.  Nothing here decides anything a test was asserting; it only carries
the loop.
"""
from __future__ import annotations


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
    for key, value in rows:
        with case.subTest(key=key):
            case.assertEqual(view[key], value)


def require_flags(case, view, rows):
    """Assert ``view[key]`` is the table's bool (one subTest row each)."""
    for key, value in rows:
        with case.subTest(key=key):
            case.assertIs(view[key], value)
