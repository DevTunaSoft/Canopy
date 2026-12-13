"""Refusal-shape contracts shared by the launch/dock preview test modules.

Five preview modules (app launch, desktop action launch and its hostile scan,
dock presentation intent, window grouping) each define their own
``assert_terse_denial``.  The bodies are the same contract with a different
field list: the refusal carries the expected status and reason, it is never
ready, every count it might have earned is zero, and it claims nothing.  Only
the field names differ, because each preview record has its own counts.

The field list is an argument, so a module still states which counts its record
can carry, and the failure message names the field that was not zero instead of
pointing at the fourth of seven assertions.

Four of those modules also restated the same ``FIXED_CLAIMS`` contract -- a
non-empty tuple of str containing each named negative claim, with the status
literals pinned.  ``assert_fixed_negative_claims`` keeps every claim's own
``subTest`` row and takes the literals as data.

These helpers live in ``tools/qa`` rather than ``tests/*_support.py`` because
``collect_suite_cost`` prices every ``tests/*.py``: a body shared by five
modules has to be counted once, and moving it under ``tests/`` would not.
"""
from __future__ import annotations


def assert_terse_denial(case, result, status, reason, zero_fields):
    """Assert a refused preview is terse: no counts, no claims, never ready.

    ``zero_fields`` names every count the record exposes; each is asserted
    against zero under its own field name.
    """
    case.assertEqual(result.status, status)
    case.assertEqual(result.reason, reason)
    case.assertFalse(result.ready)
    for name in zero_fields:
        case.assertEqual(getattr(result, name), 0, name)
    case.assertEqual(result.claims, ())


def assert_fixed_negative_claims(case, module, status_literals, claims):
    """Assert the preview's status literals and its fixed negative claim list.

    ``status_literals`` is ``(attribute, literal)`` pairs; ``claims`` is the
    tuple of negative claims the record must carry.  The record's claim list is
    also required to be a non-empty tuple of ``str``, because a claim list that
    shrank to a bare string would still satisfy membership.
    """
    for attribute, literal in status_literals:
        case.assertEqual(getattr(module, attribute), literal, attribute)
    case.assertIsInstance(module.FIXED_CLAIMS, tuple)
    case.assertTrue(module.FIXED_CLAIMS)
    case.assertTrue(all(type(claim) is str for claim in module.FIXED_CLAIMS))
    for claim in claims:
        with case.subTest(claim=claim):
            case.assertIn(claim, module.FIXED_CLAIMS)
