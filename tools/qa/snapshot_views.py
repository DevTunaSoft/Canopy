"""View contracts shared by the immutable-snapshot test modules.

Every bounded snapshot in the tree exposes its record through ``to_dict()`` and
every one of those modules asserted the same two properties in its own copy:

* the view is a fresh, read-only ``MappingProxyType`` whose nested sections are
  themselves fresh read-only views -- writing to either the top level or a
  nested field raises ``TypeError``;
* the key order of the record and of each section is fixed, because the view is
  what a host serialises.

The collection loops and the ``assertRaises`` blocks were identical in each
copy; only the section names, the tampered field and the expected key tuples
differed, and those stay at the call site where the contract belongs.  A key
tuple is the rule, so it is *not* read back from the module under test -- the
test would then agree with whatever order the code happened to emit.

Both helpers name their subject.  ``assert_key_order`` gives each section its
own ``subTest`` row, so a failure names the section whose order broke instead
of the fourth assertion in a chain, and a missing section raises inside its own
row rather than aborting the test.

These live in ``tools/qa`` because ``collect_suite_cost`` prices every
``tests/*.py``; a body shared by six modules has to cost one module's worth of
statements, and ``tests/`` has no unpriced bucket left.
"""
from __future__ import annotations

from types import MappingProxyType


def assert_fresh_read_only_view(case, record, nested_keys, tamper=None):
    """Assert ``record.to_dict()`` is a fresh, read-only view with read-only sections.

    ``nested_keys`` are the top-level sections that must each be a distinct
    ``MappingProxyType``.  ``tamper`` is ``(section, field, value)``: the nested
    write the read-only view has to refuse, for records whose own test pinned
    one.  ``view["status"]`` is always among the refused writes, because every
    record in this family is keyed by it.
    """
    view = record.to_dict()
    again = record.to_dict()
    case.assertIsInstance(view, MappingProxyType)
    case.assertIsNot(view, again)
    for key in nested_keys:
        case.assertIsInstance(view[key], MappingProxyType)
        case.assertIsNot(view[key], again[key])
    with case.assertRaises(TypeError):
        view["status"] = "tampered"
    if tamper is not None:
        with case.assertRaises(TypeError):
            view[tamper[0]][tamper[1]] = tamper[2]


def assert_key_order(case, view, rows):
    """Assert the fixed key order of ``view`` and of each named section.

    ``rows`` is ``(section, expected_keys)``; a section of ``None`` is the
    record itself.  Each row is its own ``subTest``, so a reordered or renamed
    section fails under the section's name.
    """
    for section, expected in rows:
        with case.subTest(section=section or "root"):
            actual = tuple(view) if section is None else tuple(view[section])
            case.assertEqual(actual, expected)
