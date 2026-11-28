"""LacOS atomic-update package: read-only contract plus a caller-rooted engine.

The contract/fixture modules define a bounded transaction *contract* for an
rpm-ostree/Kinoite-style immutable update. They are pure, in-process policy:
no process spawn, no D-Bus, no filesystem or network I/O, no host observation,
no command strings, no privileges and no core mutation.

Every decision there is a description for a trusted host adapter. Nothing in
those modules executes an update or a rollback; activation is always deferred
to the host's reboot boundary. Real-guest behavior is explicitly
BLOCKED/NOT_RUN. The separate ``slot_transaction`` module is a functional
sibling: it really stages, verifies, activates and rolls back a filesystem
deployment slot, but only inside a caller-supplied root (never a real host
deployment). Do not use it as a host updater.
"""
from __future__ import annotations

from .contract import CONTRACT_VERSION

__all__ = ["CONTRACT_VERSION"]
