"""Doubles for the notification panel model, shared by its contract modules.

Five notification modules carried a ``FakeStore`` and two carried a
``FakeClock``. The stores differed only in whether the dismissed set was called
``dismissed`` or ``_dismissed`` and in which constructor arguments were made
configurable; both attribute names are kept bound to the same set so no test
has to change how it reads the store.

The richer, call-recording store used by ``test_c100_notification_panel_model``
stays in that module: it injects failures per method, which is a different
double, not a copy of this one.
"""
from __future__ import annotations

from canopy_features.notifications.panel_model import STATUS_OK


class FakeStore:
    """The narrow dismissal handle the panel model accepts."""

    def __init__(self, dismissed=(), *, status=STATUS_OK, writable=True):
        self.dismissed = set(dismissed)
        self._dismissed = self.dismissed
        self.status = status
        self.writable = writable

    def prune(self, older_than):
        return 0

    def is_dismissed(self, identity):
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self._dismissed.add(identity)
        return True


class FakeClock:
    """A clock the test moves; counts how often the buffer asks for the time."""

    def __init__(self, now=1000.0):
        self.now = now
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.now

    def advance(self, seconds):
        self.now += seconds
