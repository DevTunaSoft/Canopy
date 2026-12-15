"""The old bound, kept in one place so a test can be shown to hang or to leak.

``tests/test_*.py`` may not call ``subprocess.run(timeout=)`` against a child
that can spawn: on Windows that bound kills the direct child only, and
``tests/test_c100_subprocess_tree_bound.py`` fails the tree for it.  That
module's own negative control has to exercise exactly that defect, so the two
calls live here -- outside the scanned glob, named for what they are, and
importing nothing from the suite.

Nothing else in the tree imports this module.
"""
from __future__ import annotations

import subprocess

#: How long the fixture children may run before the demonstration is over.
FIXTURE_TIMEOUT_SECONDS = 2


def run_with_discarded_output(argv, timeout=FIXTURE_TIMEOUT_SECONDS):
    """``subprocess.run`` under its timeout with no pipes: the tree leaks.

    With no pipe to wait for, the call returns at its bound.  The child was
    killed; the grandchildren it started were not.

    The child gets its own session on POSIX so the tree it leaks is its own
    process group: the cleanup reaper can then kill that group without
    signalling the group the test runner itself lives in.  A session does not
    change the defect being shown -- ``run(timeout=)`` still kills only the
    direct child -- it only makes the leak reclaimable.
    """
    return subprocess.run(argv, timeout=timeout, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True)


def run_with_captured_output(argv, timeout=FIXTURE_TIMEOUT_SECONDS):
    """``subprocess.run`` under its timeout with pipes: the reap can hang.

    The direct child is killed, then the stdlib reaps with an unbounded
    ``communicate()``.  A grandchild that inherited the write end keeps it open,
    so this call does not return -- it blocks the caller inside the handler.
    That is the Windows handler; the POSIX handler waits instead, which is why
    the contract asserts what each platform really does.
    """
    return subprocess.run(argv, timeout=timeout, capture_output=True, text=True,
                          start_new_session=True)
