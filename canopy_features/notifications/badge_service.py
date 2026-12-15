"""Call the pure badge tick and publish its decision through an injected writer.

The seam is complete except for a caller:

* :mod:`canopy_features.notifications.badge_model` projects notification rows
  onto per-application unread counts;
* :mod:`canopy_features.notifications.badge_document` writes that projection
  atomically to ``$XDG_RUNTIME_DIR/canopy-classic-notification-badges.json``;
* :mod:`canopy_features.notifications.badge_tick` decides *whether* and *what*
  to write, but opens no file and calls no clock.

Nothing called the tick, so the writer had no caller and the dock stayed at
zero. :class:`BadgeService` is that caller and nothing else. A host wires it
once and calls :meth:`BadgeService.refresh` whenever its rows may have moved.

The file is the shell's only input, so the service cannot treat its own memory
as truth. A digest of "what I last sent" still matches when the file has been
deleted, replaced by another writer, or truncated, and :func:`tick` would then
return ``None`` forever while the dock shows the wrong count. Every refresh
therefore checks the file it published before it trusts that digest.

Design rules
------------

* **One decision, at most one write.** ``refresh`` forwards the caller's rows,
  dismissals and clock value to ``badge_tick.tick``. A ``None`` decision
  means the projected bytes equal the last document this service published: the
  writer is not called, no digest changes, and the result records one skipped
  write. A decision means the writer is called exactly once with
  ``(document, path)``.

* **The service remembers the file it published.** After a successful write it
  records the file's size, modification time, inode and the digest of the bytes
  it wrote. That record -- not the digest alone -- is the memory carried into
  the next refresh. It holds no rows, no document and no cache of the file.

* **The watched file is checked before the digest is trusted.** On every
  refresh after the first, one ``os.stat`` compares the path with the recorded
  identity. A match costs one stat and no read. Only when the file has moved
  (size, mtime or inode differ) is the small document read and hashed; a
  replacement that happens to carry identical bytes is adopted without a write.
  The check never re-serialises the document to decide anything.

* **A foreign or vanished document is republished.** If the file is gone, or
  its bytes differ from what this service published, the service writes its own
  document again even when its rows did not change, and names why:
  ``file-missing``, ``file-replaced`` or ``file-modified``. The digest is
  unchanged by a repair, because the document is the same one.

* **A write war is bounded.** If another writer keeps replacing the file
  between our writes, the service repairs the document at most
  :data:`MAX_CONTENDED_REWRITES` times in a row, then reports ``contended`` and
  leaves the file alone. A later refresh that finds our bytes back on disk
  clears the count and the service resumes. A badge is not worth a write war.

* **A failed write does not advance the digest.** If the writer raises, the
  document is not on disk, so remembering its digest would make every later
  identical refresh skip forever and leave the dock at the previous count. The
  digest and the recorded identity are left untouched and the next refresh
  offers the same document again.

* **A badge problem never reaches the panel.** The writer is the only component
  doing I/O, and its exception is caught, named and returned as
  :attr:`BadgeRefreshResult.failure`. ``refresh`` always returns a result; a
  hostile row set is already turned into an ``absent`` document by ``tick``, and
  a clock that raises degrades to ``now=None`` (``tick`` then applies dismissal
  records that carry no usable comparison rather than losing them). If the
  path cannot be observed at all, the service does not rewrite blind.

* **Everything is injected.** ``clock`` is a callable returning the caller's
  current time, ``writer`` is a callable ``(document, path)``, and ``path`` is
  the document's path. A test needs no filesystem, no Qt object and no time to
  pass; a writer that never persists a file leaves the service with no identity
  to check, and it then falls back to the digest exactly as before.

* **The counters describe one refresh.** :class:`BadgeRefreshResult` reports
  ``attempted``, ``written``, ``failed``, ``skipped``, ``refused`` and
  ``contended`` for the call that produced it, so a caller can emit exactly one
  log line per tick with :meth:`BadgeRefreshResult.log_line`.

* **Two services on one path converge or contend.** Each service still
  remembers only its own document, but each now also observes the file. When
  they publish identical bytes they agree and neither rewrites; when they
  publish different documents they take turns until the contention bound stops
  them. Neither service can be made to spin forever by the other.

Example::

    service = BadgeService(clock=time.monotonic, writer=publish, path=target)
    result = service.refresh(rows, dismissed)
    log.info("%s", result.log_line())
"""
from __future__ import annotations

import errno
import hashlib
import os
from dataclasses import dataclass

from canopy_features.notifications.badge_tick import tick

__all__ = [
    "MAX_CONTENDED_REWRITES",
    "MAX_PROBE_BYTES",
    "REASON_CONTENDED",
    "REASON_ERROR",
    "REASON_FILE_MISSING",
    "REASON_FILE_MODIFIED",
    "REASON_FILE_REPLACED",
    "REASON_UNCHANGED",
    "BadgeRefreshResult",
    "BadgeService",
]

# A tick that returns None has no reason of its own; the service names the skip.
REASON_UNCHANGED = "unchanged"

# The tick itself is defensive, but a badge must never take the panel down.
REASON_ERROR = "error"

# Why a document was republished although the projected bytes did not change.
REASON_FILE_MISSING = "file-missing"
REASON_FILE_REPLACED = "file-replaced"
REASON_FILE_MODIFIED = "file-modified"

# Another writer kept replacing the file; stop repairing it.
REASON_CONTENDED = "contended"

# Consecutive repairs allowed before the service gives up on the path. One is
# the ordinary case (the file was deleted or another writer wrote once); the
# bound exists to stop a loop, not to ration legitimate repairs.
MAX_CONTENDED_REWRITES = 3

# The watcher refuses a document larger than 64 KiB, so a file that can be
# ours is small. The cap keeps a hostile or foreign file from being read whole.
MAX_PROBE_BYTES = 65536


def _failure_code(exc):
    """The short ASCII name to report for a failed writer call."""
    code = getattr(exc, "code", None)
    if type(code) is str and code:
        return code
    return type(exc).__name__


def _path_label(path):
    """The path as text, without raising for an unusual path-like value."""
    try:
        return os.fsdecode(os.fspath(path))
    except TypeError:
        return str(path)


def _log_value(value):
    """One ASCII, single-line rendering of a field for the per-tick log line."""
    return str(value).encode("unicode_escape").decode("ascii")


def _read_bytes(path):
    """Read the small watched document, never more than :data:`MAX_PROBE_BYTES`.

    The watcher's own ceiling is 64 KiB, so a file larger than this cannot be a
    document this service wrote. The size gate rejects it before this is
    called; the cap is the second line of defence.
    """
    with open(path, "rb") as handle:
        return handle.read(MAX_PROBE_BYTES)


def _digest_bytes(data):
    """The SHA-256 hex digest of bytes already on disk.

    The same digest :func:`badge_tick.document_digest` produces from a
    document, so a file's content can be compared with what was published
    without re-serialising anything.
    """
    return hashlib.sha256(data).hexdigest()


def _same_inode(left, right):
    """True when both inode numbers are known and equal.

    ``st_ino`` is zero on some filesystems; a zero carries no information and
    must not be read as "the same file".
    """
    return bool(left) and bool(right) and left == right


@dataclass(frozen=True)
class _Identity:
    """What this service knows about the file it last published.

    ``size``, ``mtime_ns`` and ``inode`` are the stat of the file *after* the
    write; ``digest`` is the SHA-256 of the bytes the service wrote.
    ``verified`` is false when the bytes read back after the write did not
    match ``digest`` (another writer raced us), in which case the identity can
    never match and the next refresh pays for a content read.
    """

    size: int
    mtime_ns: int
    inode: int
    digest: str
    verified: bool = True


@dataclass(frozen=True, repr=False)
class BadgeRefreshResult:
    """What one :meth:`BadgeService.refresh` call did.

    ``attempted`` is the number of writer calls (0 or 1). ``written`` counts
    calls that returned, ``failed`` counts calls that raised, and
    ``skipped`` is 1 when the tick proposed nothing. ``refused`` is 1 when the
    tick's decision carried a build refusal (the absent document was the thing
    written). ``contended`` is 1 when a stale file was found but the write-war
    bound stopped the repair. ``reason`` is the tick's decision reason,
    ``"unchanged"`` for a skip, or the staleness reason for a repair. ``digest``
    is the digest now remembered for the path (the previous one on a skip, a
    refused repair or a failed write).
    """

    path: str
    reason: "str | None" = None
    attempted: int = 0
    written: int = 0
    failed: int = 0
    skipped: int = 0
    refused: int = 0
    refusal: "str | None" = None
    failure: "str | None" = None
    digest: "str | None" = None
    contended: int = 0

    @property
    def ok(self):
        """True when no writer call raised."""
        return self.failure is None

    @property
    def outcome(self):
        """``"written"``, ``"failed"``, ``"skipped"`` or ``"error"``."""
        if self.failure is not None and self.attempted == 0:
            return "error"
        if self.failed:
            return "failed"
        if self.skipped:
            return "skipped"
        return "written"

    def log_line(self):
        """One ASCII line naming the path, the reason and every counter."""
        parts = [
            "badge-refresh",
            "outcome=%s" % self.outcome,
            "path=%s" % _log_value(self.path),
            "reason=%s" % _log_value(self.reason or "none"),
            "attempted=%d" % self.attempted,
            "written=%d" % self.written,
            "failed=%d" % self.failed,
            "skipped=%d" % self.skipped,
            "refused=%d" % self.refused,
            "contended=%d" % self.contended,
            "digest=%s" % (_log_value(self.digest[:12]) if self.digest
                           else "none"),
        ]
        if self.refusal is not None:
            parts.append("refusal=%s" % _log_value(self.refusal))
        if self.failure is not None:
            parts.append("failure=%s" % _log_value(self.failure))
        return " ".join(parts)

    def __repr__(self):
        return ("BadgeRefreshResult(%s)" % self.log_line())


class BadgeService:
    """Call :func:`tick` and publish its decision through a writer.

    ``clock`` is called once per refresh for the tick's ``now``; ``writer`` is
    called as ``writer(document, path)`` only when the tick proposes a document
    or the watched file no longer holds the document this service published;
    ``path`` is passed through to the writer and named in the result. The state
    carried between calls is the last published digest and the identity of the
    file that carried it.
    """

    def __init__(self, clock, writer, path):
        if not callable(clock):
            raise TypeError("clock must be a callable returning now")
        if not callable(writer):
            raise TypeError("writer must be a callable (document, path)")
        self._clock = clock
        self._writer = writer
        self._path = path
        self._label = _path_label(path)
        self._last_digest = None
        self._identity = None
        self._contention = 0

    @property
    def path(self):
        """The document path this service writes and remembers."""
        return self._label

    @property
    def last_digest(self):
        """The digest of the last document this service published, or None."""
        return self._last_digest

    def _now(self):
        """The injected clock value; a broken clock degrades to ``None``."""
        try:
            return self._clock()
        except Exception:
            return None

    def _divergence_reason(self, stat, recorded):
        """Name how the file differs from the one this service published.

        A different inode is a different file at the same path (an atomic
        writer replaced it, or something else recreated it): ``file-replaced``.
        The same inode with different bytes was rewritten in place:
        ``file-modified``. When ``st_ino`` is unusable, a size change means a
        different document and a same-size change means an in-place edit.
        """
        if _same_inode(recorded.inode, stat.st_ino):
            return REASON_FILE_MODIFIED
        if recorded.inode and stat.st_ino:
            return REASON_FILE_REPLACED
        if stat.st_size != recorded.size:
            return REASON_FILE_REPLACED
        return REASON_FILE_MODIFIED

    def _inspect(self):
        """Compare the path with what this service published.

        Returns ``(reason, clean)``. ``reason`` is None when the file still
        holds our document (or when it cannot be observed at all); otherwise it
        is the staleness reason to report. ``clean`` is True only when the file
        was positively observed to hold our bytes, which is the only evidence
        that clears the contention count.

        After the first write the common case is one ``os.stat`` and no read:
        an unchanged file never reaches :func:`_read_bytes`.
        """
        recorded = self._identity
        if recorded is None:
            return None, False
        try:
            stat = os.stat(self._path)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return REASON_FILE_MISSING, False
            # Cannot observe the path (permissions, not a directory, a broken
            # link): never rewrite blind, and never clear a contention count.
            return None, False
        inode_known = bool(stat.st_ino) and bool(recorded.inode)
        if (recorded.verified
                and stat.st_size == recorded.size
                and stat.st_mtime_ns == recorded.mtime_ns
                and (not inode_known
                     or _same_inode(stat.st_ino, recorded.inode))):
            return None, True
        if recorded.verified and stat.st_size != recorded.size:
            # A different number of bytes cannot be our document; no read.
            return self._divergence_reason(stat, recorded), False
        try:
            data = _read_bytes(self._path)
        except OSError:
            return None, False
        if (len(data) == recorded.size
                and _digest_bytes(data) == recorded.digest):
            # Replaced or touched, but with our exact bytes: the dock is
            # correct, so adopt the new identity and do not wake the watcher.
            self._identity = _Identity(
                len(data), stat.st_mtime_ns, stat.st_ino, recorded.digest)
            return None, True
        return self._divergence_reason(stat, recorded), False

    def _snapshot(self, digest):
        """Record the file after a write, or None when it was never persisted.

        A path a writer never creates (a test double, a memory path) yields
        None and the service falls back to digest-only behaviour: it cannot
        detect divergence in a file it never sees, and it must not rewrite one
        forever. When the stat succeeds but the bytes read back are not ours, a
        writer raced this write; the returned identity is marked unverified so
        the next refresh reads the content instead of trusting the stat.
        """
        try:
            stat = os.stat(self._path)
        except OSError:
            return None
        try:
            data = _read_bytes(self._path)
        except OSError:
            return _Identity(0, 0, 0, digest, False)
        if len(data) != stat.st_size or _digest_bytes(data) != digest:
            return _Identity(0, 0, 0, digest, False)
        return _Identity(stat.st_size, stat.st_mtime_ns, stat.st_ino, digest)

    def refresh(self, rows, dismissed):
        """Tick once and publish the decision, if any.

        Returns a :class:`BadgeRefreshResult`. Never raises for a badge
        problem: a writer exception is recorded in ``failure`` and a tick
        exception is recorded the same way, so the panel that asked for the
        badge keeps running.
        """
        now = self._now()
        last_digest = self._last_digest
        staleness, clean = self._inspect()
        if clean:
            self._contention = 0

        try:
            decision = tick(rows, dismissed, now, last_digest=last_digest)
        except Exception as exc:  # a badge must never take the panel down
            return BadgeRefreshResult(
                path=self._label, reason=REASON_ERROR, skipped=1,
                failure=_failure_code(exc), digest=last_digest)

        repair = False
        if decision is None:
            if staleness is None:
                return BadgeRefreshResult(
                    path=self._label, reason=REASON_UNCHANGED, skipped=1,
                    digest=last_digest)
            if self._contention >= MAX_CONTENDED_REWRITES:
                # The file is not ours, but someone keeps taking it back. Leave
                # it alone rather than spin; a later clean observation resumes.
                return BadgeRefreshResult(
                    path=self._label, reason=REASON_CONTENDED, skipped=1,
                    contended=1, digest=last_digest)
            # The rows did not move, so the tick has nothing to propose. Ask it
            # for the document this service last published by dropping the
            # memory that makes it a no-op; the projection is the same.
            try:
                decision = tick(rows, dismissed, now, last_digest=None)
            except Exception as exc:
                return BadgeRefreshResult(
                    path=self._label, reason=REASON_ERROR, skipped=1,
                    failure=_failure_code(exc), digest=last_digest)
            if decision is None:  # pragma: no cover - last_digest None decides
                return BadgeRefreshResult(
                    path=self._label, reason=REASON_UNCHANGED, skipped=1,
                    digest=last_digest)
            repair = True

        refused = 1 if decision.refusal is not None else 0
        try:
            self._writer(decision.document, self._path)
        except Exception as exc:
            # The document is not on disk: do not remember its digest, or the
            # next identical refresh would skip and the dock would stay stale.
            return BadgeRefreshResult(
                path=self._label, reason=decision.reason, attempted=1,
                failed=1, refused=refused, refusal=decision.refusal,
                failure=_failure_code(exc), digest=last_digest)

        self._last_digest = decision.digest
        self._identity = self._snapshot(decision.digest)
        if repair:
            self._contention += 1
        return BadgeRefreshResult(
            path=self._label,
            reason=staleness if repair else decision.reason,
            attempted=1, written=1, refused=refused,
            refusal=decision.refusal, digest=decision.digest)
