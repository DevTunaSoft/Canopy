"""The badge reader's contract while the writer replaces the document.

PR #1003 added the ``QFileSystemWatcher`` that publishes
``canopyNotificationBadges`` from ``$XDG_RUNTIME_DIR/canopy-classic-
notification-badges.json``; PR #1032 made the writer replace that file
atomically (a same-directory temporary file, fsync, ``os.replace``). The
reader side was never tested against a document that is being replaced while
it is read, so this file pins what the reader does with every state such a
replace can expose:

1. ``valid`` - a whole document that passes the shape, arithmetic and
   projection checks is published unchanged;
2. ``file-absent`` - the rename window on a filesystem where the old name is
   gone before the new one is linked;
3. ``file-empty`` - a zero-byte document, not ``absent`` and not zero unread;
4. ``truncated-document`` - bytes that end before the JSON does;
5. ``read-raced`` - the document changed between its size and its bytes;
6. ``wrong-schema`` - valid JSON that is not a JSON object;
7. ``key-set`` - a JSON object without exactly the badge document's keys;
8. ``counts-do-not-sum`` - per-application counts that disagree with the
   declared total;
9. ``breakdown-does-not-sum`` - the declared total that disagrees with its
   own rows.

A failed read never paints a wrong count. The last accepted document is
republished as ``stale`` with the read fault as its reason, and a transient
fault is retried a bounded number of reads (three) so a rename does not blank
the badge. A deterministic refusal (wrong schema, arithmetic) is published
once and is not retried. The reader never writes, rewrites or repairs the
document: the writer owns the file.

What this file cannot prove
---------------------------
These are source-contract assertions plus an executable mirror of the read
path. Only a host with Qt can prove that the compiled binary behaves this
way; ``_Reader`` below is a Python reading aid that mirrors the C++ order of
checks, and the fixtures are documents built by the real
``canopy_features.notifications.badge_model.build_badge``.

Run::

    python -m unittest tests.test_c100_badge_document_watch -v
"""
import heapq
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path

from canopy_features.notifications.badge_model import build_badge

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = (ROOT / "prototype" / "classic" / "main.cpp").read_text(
    encoding="utf-8").replace("\r\n", "\n")

PUBLISHER = MAIN_CPP[
    MAIN_CPP.index("// The dock's badge producer."):
    MAIN_CPP.index("static QString defaultNotificationBadgeDocumentPath()")]
REFRESH = MAIN_CPP[
    MAIN_CPP.index("    bool refresh(const QString &path)"):
    MAIN_CPP.index("    // True once a host document")]
READ_DOCUMENT = MAIN_CPP[
    MAIN_CPP.index("    static QString readDocument("):
    MAIN_CPP.index("    static bool buildDocument(")]

MAX_BYTES = 65536
ATTEMPTS = 3
RETRY_MS = 15
TRANSIENT = frozenset({
    "file-absent", "file-unreadable", "file-empty", "read-raced",
    "truncated-document", "not-a-json-object",
})
KEYS = ("status", "reason", "status_line", "total", "counts", "breakdown",
        "unrendered", "notices")
APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")

FAILED_LINE = ("Badges may be stale - the badge document could not be read")


def _exact(value):
    if type(value) is int:
        return value if value >= 0 else None
    if type(value) is float and value.is_integer() and value >= 0:
        return int(value)
    return None


def _classify(text):
    """Mirror of buildDocument(): (True, normalised) or (False, reason)."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        # A document cut short is its own state. The C++ side uses
        # QJsonParseError::UnterminatedDocument or an offset at the end.
        stripped = text.rstrip()
        at_end = ("Unterminated" in error.msg
                  or error.pos >= max(len(stripped) - 1, 0))
        return False, ("truncated-document" if at_end
                       else "not-a-json-object")
    if not isinstance(payload, dict):
        return False, "wrong-schema"
    if set(payload) != set(KEYS):
        return False, "key-set"
    status = payload["status"]
    if not isinstance(status, str) or status not in ("ok", "stale", "absent"):
        return False, "bad-status"
    if not isinstance(payload["reason"], str) or not isinstance(
            payload["status_line"], str):
        return False, "bad-status-text"
    status_line = payload["status_line"]
    if "\n" in status_line or "\r" in status_line:
        return False, "multiline-status-line"
    total = _exact(payload["total"])
    if total is None:
        return False, "bad-total"
    unrendered = _exact(payload["unrendered"])
    if unrendered is None:
        return False, "bad-unrendered"
    if not isinstance(payload["counts"], dict):
        return False, "bad-counts"
    counts = {}
    counted = 0
    for app, value in payload["counts"].items():
        if not APP_ID.match(app):
            return False, "bad-app-id"
        count = _exact(value)
        if count is None or count < 1:
            return False, "bad-count"
        counts[app] = count
        counted += count
    if counted != total:
        return False, "counts-do-not-sum"
    if not isinstance(payload["breakdown"], list):
        return False, "bad-breakdown"
    breakdown = []
    projected = {}
    breakdown_unread = 0
    for entry in payload["breakdown"]:
        if not isinstance(entry, dict) or set(entry) != {
                "app_id", "unread", "urgent", "suppressed"}:
            return False, "bad-breakdown-entry"
        app = entry["app_id"]
        if not isinstance(app, str) or not APP_ID.match(app):
            return False, "bad-app-id"
        unread = _exact(entry["unread"])
        urgent = _exact(entry["urgent"])
        suppressed = _exact(entry["suppressed"])
        if (unread is None or urgent is None or suppressed is None
                or urgent > unread):
            return False, "bad-breakdown-entry"
        if unread > 0:
            if app in projected:
                return False, "duplicate-app"
            projected[app] = unread
        breakdown_unread += unread
        breakdown.append({"app_id": app, "unread": unread, "urgent": urgent,
                          "suppressed": suppressed})
    if breakdown_unread != total:
        return False, "breakdown-does-not-sum"
    if projected != counts:
        return False, "counts-not-the-projection"
    if not isinstance(payload["notices"], list):
        return False, "bad-notices"
    for notice in payload["notices"]:
        if not isinstance(notice, str) or "\n" in notice or "\r" in notice:
            return False, "bad-notices"
    if status == "ok":
        if payload["reason"] != "none" or status_line:
            return False, "ok-with-a-refusal"
    elif (counts or total != 0 or not status_line
          or payload["reason"] == "none"):
        return False, "degraded-without-reason"
    return True, {
        "status": status,
        "reason": payload["reason"],
        "status_line": status_line,
        "total": total,
        "counts": counts,
        "breakdown": breakdown,
        "unrendered": unrendered,
        "notices": list(payload["notices"]),
    }


class _VirtualFs:
    """One document's bytes plus the conditions a replace can expose."""

    def __init__(self, data=b"", absent=False, unreadable=False, raced=False):
        self.data = bytes(data)
        self.absent = absent
        self.unreadable = unreadable
        self.raced = raced
        self.stats = 0

    def read(self, _path):
        self.stats += 1
        if self.absent:
            return None, "file-absent"
        if self.unreadable:
            return None, "file-unreadable"
        if len(self.data) > MAX_BYTES:
            return None, "file-too-large"
        if self.raced:
            return None, "read-raced"
        if not self.data:
            return None, "file-empty"
        if any(byte > 0x7E for byte in self.data):
            return None, "not-ascii"
        return self.data.decode("ascii"), None


class _Loop:
    """Minimal event loop so retries and same-turn coalescing are testable."""

    def __init__(self):
        self.now = 0
        self.queue = []
        self.seq = 0
        self.reads_by_turn = []

    def after(self, delay_ms, callback):
        heapq.heappush(self.queue, (self.now + delay_ms, self.seq, callback))
        self.seq += 1

    def advance(self, until):
        while self.queue and self.queue[0][0] <= until:
            when, _, callback = heapq.heappop(self.queue)
            self.now = when
            callback()

    def run(self, until):
        self.advance(until)


class _Reader:
    """Mirror of NotificationBadgePublisher's read side.

    ``value``/``last_valid``/``have_valid``/``attempt`` mirror the C++
    members; ``reads``/``bursts``/``retries`` are the cost counters.
    """

    def __init__(self, fs, attempts=ATTEMPTS, delay_ms=RETRY_MS):
        self.fs = fs
        self.attempts = attempts
        self.delay_ms = delay_ms
        self.value = {"status": "absent", "counts": {}}
        self.last_valid = None
        self.have_valid = False
        self.refusal = None
        self.attempt = 0
        self.refresh_pending = False
        self.retry_pending = False
        self.reads = 0
        self.bursts = 0
        self.retries = 0
        self.registrations = 0
        self.painted = []          # every counts map the dock would paint
        self.reasons = []          # every reason that reached the value
        self.fault = None          # the last read fault, before publication

    def _publish(self, document):
        if document == self.value:
            return False
        self.value = document
        self.registrations += 1
        self.painted.append(dict(document.get("counts", {})))
        self.reasons.append(document.get("reason"))
        return True

    def _retained(self, reason):
        document = dict(self.last_valid)
        if document.get("status") == "ok":
            document["status"] = "stale"
            document["status_line"] = FAILED_LINE
        document["reason"] = reason
        document["notices"] = [reason]
        return document

    def request_refresh(self, path, loop):
        if self.refresh_pending:
            return False
        self.refresh_pending = True
        self.bursts += 1
        loop.after(0, lambda: self._now(path, loop))
        return True

    def _now(self, path, loop):
        self.refresh_pending = False
        self.refresh(path, loop)

    def refresh(self, path, loop):
        self.reads += 1
        text, reason = self.fs.read(path)
        if reason is None:
            ok, payload = _classify(text)
            if ok:
                self.fault = None
                self.attempt = 0
                self.refusal = None
                self.last_valid = payload
                self.have_valid = True
                self._publish(payload)
                return True
            reason = payload
        self.fault = reason
        if reason != self.refusal:
            self.refusal = reason
        retryable = reason in TRANSIENT and self.attempt + 1 < self.attempts
        if retryable:
            self.attempt += 1
            self.retries += 1
        else:
            self.attempt = 0
        if self.have_valid:
            self._publish(self._retained(reason))
        else:
            self._publish({
                "status": "absent", "reason": "build-failed",
                "status_line": "Badge unavailable - the badge document could "
                               "not be built",
                "total": 0, "counts": {}, "breakdown": [],
                "unrendered": 0, "notices": [reason],
            })
        if retryable:
            self.retry_pending = True
            loop.after(self.delay_ms, lambda: self._retry(path, loop))
        return False

    def _retry(self, path, loop):
        self.retry_pending = False
        self.refresh(path, loop)


def ident(label):
    import hashlib
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=None):
    value = {"app_id": app, "identity": ident(label)}
    if urgency is not None:
        value["urgency"] = urgency
    return value


def render(rows):
    return [{"identity": r["identity"], "app": r["app_id"]} for r in rows]


ROWS = [row("mail", "m1"), row("mail", "m2", "urgent"), row("chat", "c1")]
RENDERED = render(ROWS)


def document(rows=ROWS, rendered=RENDERED):
    """One document exactly as the model emits it, as the bytes on disk."""
    return json.dumps(
        build_badge(rows, rendered).as_dict(),
        separators=(",", ":")).encode("ascii")


VALID = document()
assert json.loads(VALID)["total"] == 3, json.loads(VALID)


def _mutate(**changes):
    payload = json.loads(VALID)
    payload.update(changes)
    return json.dumps(payload, separators=(",", ":")).encode("ascii")


def run_once(data, **fs_flags):
    loop = _Loop()
    reader = _Reader(_VirtualFs(data, **fs_flags))
    reader.request_refresh("doc", loop)
    loop.run(1000)
    return reader


# -- the state table --------------------------------------------------------
class ReaderStateTests(unittest.TestCase):
    """Every state a replace can expose lands on a named outcome."""

    def test_a_valid_document_is_accepted_and_published_whole(self):
        reader = run_once(VALID, absent=False)
        self.assertEqual(reader.value["status"], "ok")
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.value["total"], 3)
        self.assertEqual(set(reader.value), set(KEYS))
        self.assertEqual(reader.reads, 1)

    def test_a_stale_document_is_published_as_the_model_said(self):
        stale = document(ROWS, [{"identity": ident("elsewhere"),
                                 "app": "chat"}])
        payload = json.loads(stale)
        self.assertEqual(payload["status"], "stale")
        reader = run_once(stale)
        self.assertEqual(reader.value["status"], "stale")
        self.assertEqual(reader.value["total"], 0)
        self.assertNotEqual(reader.value["status_line"], "")

    def test_a_degraded_absent_document_is_accepted_and_paints_nothing(self):
        absent = document(ROWS, None)
        self.assertEqual(json.loads(absent)["status"], "absent")
        reader = run_once(absent)
        self.assertEqual(reader.value["status"], "absent")
        self.assertEqual(reader.value["counts"], {})
        self.assertEqual(reader.value["unrendered"], len(ROWS))
        self.assertTrue(reader.have_valid)

    def test_an_absent_file_is_named_file_absent(self):
        reader = run_once(b"", absent=True)
        self.assertEqual(reader.fault, "file-absent")
        self.assertEqual(reader.reads, ATTEMPTS)
        self.assertFalse(reader.have_valid)

    def test_an_empty_file_is_named_file_empty_not_absent(self):
        reader = run_once(b"")
        self.assertEqual(reader.fault, "file-empty")
        self.assertEqual(reader.reads, ATTEMPTS)

    def test_a_document_cut_short_is_named_truncated(self):
        for cut in (1, len(VALID) // 3, len(VALID) // 2, len(VALID) - 1):
            with self.subTest(cut=cut):
                reader = run_once(VALID[:cut])
                self.assertEqual(reader.fault, "truncated-document")

    def test_valid_json_of_the_wrong_schema_is_named(self):
        for payload in (b"[]", b"[1,2,3]", b"42", b'"ok"', b"null"):
            with self.subTest(payload=payload):
                reader = run_once(payload)
                self.assertEqual(reader.fault, "wrong-schema")

    def test_an_object_without_the_badge_keys_is_named_key_set(self):
        missing = {k: v for k, v in json.loads(VALID).items()
                   if k != "notices"}
        extra = dict(json.loads(VALID), version=2)
        for payload in (missing, extra):
            with self.subTest(keys=sorted(payload)):
                reader = run_once(
                    json.dumps(payload).encode("ascii"))
                self.assertEqual(reader.fault, "key-set")

    def test_bad_field_types_name_their_own_token(self):
        cases = {
            "bad-status": _mutate(status="green"),
            "multiline-status-line": _mutate(status_line="one\ntwo"),
            "bad-total": _mutate(total="3"),
            "bad-count": _mutate(counts={"mail": 2.5}),
            "bad-app-id": _mutate(counts={"../mail": 2}),
        }
        for expected, payload in cases.items():
            with self.subTest(expected=expected):
                reader = run_once(payload)
                self.assertEqual(reader.fault, expected)

    def test_per_app_counts_that_do_not_sum_are_refused(self):
        reader = run_once(_mutate(counts={"mail": 1}))
        self.assertEqual(reader.fault, "counts-do-not-sum")

    def test_a_declared_total_that_disagrees_with_its_rows_is_refused(self):
        # counts sum to the declared 4; the breakdown's rows still sum to 3.
        payload = _mutate(total=4, counts={"mail": 2, "chat": 2})
        reader = run_once(payload)
        self.assertEqual(reader.fault, "breakdown-does-not-sum")

    def test_counts_that_are_not_the_breakdown_projection_are_refused(self):
        reader = run_once(_mutate(counts={"mail": 1, "chat": 2}))
        self.assertEqual(reader.fault, "counts-not-the-projection")

    def test_oversized_and_non_ascii_documents_are_refused(self):
        reader = run_once(b"{" + b" " * (MAX_BYTES + 1))
        self.assertEqual(reader.fault, "file-too-large")
        reader = run_once(VALID.replace(b"mail", b"ma\xc3\xa9l"))
        self.assertEqual(reader.fault, "not-ascii")

    def test_a_zero_byte_document_never_reads_as_zero_unread(self):
        reader = run_once(b"", absent=True)
        self.assertEqual(reader.value["counts"], {})
        self.assertNotEqual(reader.value["status"], "ok")


# -- keep the last valid count ---------------------------------------------
class KeepLastValidTests(unittest.TestCase):
    """A failed read reports a reason; it never paints a wrong count."""

    def _accepted(self):
        loop = _Loop()
        fs = _VirtualFs(VALID)
        reader = _Reader(fs)
        reader.request_refresh("doc", loop)
        loop.run(10)
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        return reader, fs, loop

    def test_a_truncated_replacement_keeps_the_last_valid_count(self):
        reader, fs, loop = self._accepted()
        fs.data = VALID[:len(VALID) // 2]
        reader.request_refresh("doc", loop)
        loop.run(200)
        self.assertEqual(reader.value["status"], "stale")
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.value["total"], 3)
        self.assertEqual(reader.fault, "truncated-document")

    def test_an_absent_file_keeps_the_last_valid_count(self):
        reader, fs, loop = self._accepted()
        fs.absent = True
        reader.request_refresh("doc", loop)
        loop.run(200)
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.value["status"], "stale")
        self.assertEqual(reader.fault, "file-absent")

    def test_an_empty_file_keeps_the_last_valid_count(self):
        reader, fs, loop = self._accepted()
        fs.data = b""
        reader.request_refresh("doc", loop)
        loop.run(200)
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.fault, "file-empty")

    def test_a_deterministic_refusal_keeps_the_last_valid_count(self):
        reader, fs, loop = self._accepted()
        fs.data = _mutate(counts={"mail": 1})
        reader.request_refresh("doc", loop)
        loop.run(200)
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.fault, "counts-do-not-sum")

    def test_before_any_document_a_failure_publishes_the_named_refusal(self):
        reader = run_once(b"", absent=True)
        self.assertEqual(reader.value["status"], "absent")
        self.assertEqual(reader.value["reason"], "build-failed")
        self.assertEqual(reader.value["notices"], ["file-absent"])
        self.assertEqual(reader.value["counts"], {})

    def test_the_painted_count_never_changes_on_a_failed_read(self):
        reader, fs, loop = self._accepted()
        before = dict(reader.value["counts"])
        for data, flags in ((b"", {}), (VALID[:3], {}), (b"[]", {}),
                            (b"", {"absent": True})):
            fs.data = data
            fs.absent = flags.get("absent", False)
            reader.request_refresh("doc", loop)
            loop.run(loop.now + 200)
            self.assertEqual(reader.value["counts"], before)
            self.assertEqual(reader.value["status"], "stale")


# -- bounded retry ----------------------------------------------------------
class BoundedRetryTests(unittest.TestCase):
    """A transient rename window is retried; a refusal is not."""

    def test_a_transient_absence_is_retried_and_the_second_read_wins(self):
        loop = _Loop()
        fs = _VirtualFs(b"", absent=True)
        reader = _Reader(fs)
        reader.request_refresh("doc", loop)
        loop.advance(0)                       # attempt 0: absent
        fs.absent, fs.data = False, VALID     # the rename completed
        loop.run(200)
        self.assertEqual(reader.reads, 2)
        self.assertEqual(reader.value["status"], "ok")
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.attempt, 0)

    def test_retries_are_bounded_to_three_reads_per_streak(self):
        reader = run_once(b"", absent=True)
        self.assertEqual(reader.reads, ATTEMPTS)
        self.assertEqual(reader.retries, ATTEMPTS - 1)
        self.assertFalse(reader.retry_pending)

    def test_a_deterministic_refusal_is_not_retried(self):
        reader = run_once(_mutate(counts={"mail": 1}))
        self.assertEqual(reader.reads, 1)
        self.assertEqual(reader.retries, 0)

    def test_a_success_resets_the_attempt_budget(self):
        loop = _Loop()
        fs = _VirtualFs(b"", absent=True)
        reader = _Reader(fs)
        reader.request_refresh("doc", loop)
        loop.run(200)                          # three absent reads
        self.assertEqual(reader.reads, ATTEMPTS)
        fs.absent, fs.data = False, VALID
        reader.request_refresh("doc", loop)
        loop.run(400)
        self.assertEqual(reader.value["status"], "ok")
        fs.absent = True
        reader.request_refresh("doc", loop)
        loop.run(800)
        self.assertEqual(reader.reads, 2 * ATTEMPTS + 1)
        self.assertEqual(reader.value["status"], "stale")

    def test_a_retry_never_publishes_a_zero_while_it_waits(self):
        loop = _Loop()
        fs = _VirtualFs(VALID)
        reader = _Reader(fs)
        reader.request_refresh("doc", loop)
        loop.run(10)
        fs.absent = True
        reader.request_refresh("doc", loop)
        loop.advance(0)                        # first refused read published
        self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})
        self.assertEqual(reader.value["status"], "stale")
        while reader.retry_pending:
            loop.advance(loop.now + RETRY_MS)
            self.assertEqual(reader.value["counts"], {"mail": 2, "chat": 1})


# -- the reader owns no write ----------------------------------------------
class ReaderNeverWritesTests(unittest.TestCase):
    """The writer owns the file; a refusal is not repaired in place."""

    def test_the_source_never_opens_the_document_for_writing(self):
        for forbidden in ("WriteOnly", "QIODevice::Write", "QSaveFile",
                          "QFile::remove", "QFile::rename", "setPermissions"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, PUBLISHER)

    def test_the_reader_keeps_the_bad_document_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "canopy-classic-notification-badges.json"
            bad = _mutate(counts={"mail": 1})
            path.write_bytes(bad)
            before = path.stat()
            names_before = sorted(os.listdir(directory))
            loop = _Loop()
            reader = _Reader(_RealFs(path))
            reader.request_refresh(str(path), loop)
            loop.run(500)
            self.assertEqual(path.read_bytes(), bad)
            after = path.stat()
            self.assertEqual(after.st_size, before.st_size)
            self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
            self.assertEqual(sorted(os.listdir(directory)), names_before)
            self.assertEqual(reader.fault, "counts-do-not-sum")


class _RealFs:
    """The same read order as _VirtualFs, over a real file."""

    def __init__(self, path):
        self.path = Path(path)

    def read(self, _path):
        try:
            if not self.path.exists():
                return None, "file-absent"
            if not self.path.is_file():
                return None, "not-regular-file"
            if self.path.stat().st_size > MAX_BYTES:
                return None, "file-too-large"
            with open(self.path, "rb") as handle:
                data = handle.read(MAX_BYTES + 1)
                size = os.fstat(handle.fileno()).st_size
        except OSError:
            return None, "file-unreadable"
        if len(data) > MAX_BYTES:
            return None, "file-too-large"
        if len(data) != size:
            return None, "read-raced"
        if not data:
            return None, "file-empty"
        if any(byte > 0x7E for byte in data):
            return None, "not-ascii"
        return data.decode("ascii"), None


# -- cost -------------------------------------------------------------------
class ReadCostTests(unittest.TestCase):
    """How many reads the watcher causes, and what a hammering writer costs."""

    def test_one_replace_with_both_signals_costs_one_read(self):
        loop = _Loop()
        reader = _Reader(_VirtualFs(VALID))
        for _ in range(2):                     # fileChanged + directoryChanged
            reader.request_refresh("doc", loop)
        loop.run(50)
        self.assertEqual(reader.bursts, 1)
        self.assertEqual(reader.reads, 1)

    def test_two_signals_in_separate_turns_cost_two_reads(self):
        loop = _Loop()
        reader = _Reader(_VirtualFs(VALID))
        reader.request_refresh("doc", loop)
        loop.run(0)
        reader.request_refresh("doc", loop)
        loop.run(1)
        self.assertEqual(reader.reads, 2)

    def test_ten_replacements_a_second_cost_ten_reads(self):
        loop = _Loop()
        reader = _Reader(_VirtualFs(VALID))
        for replace in range(10):
            at = replace * 100
            loop.now = at
            for _ in range(3):                 # temp create, rename, file
                reader.request_refresh("doc", loop)
            loop.run(at)
        loop.run(1000)
        self.assertEqual(reader.bursts, 10)
        self.assertEqual(reader.reads, 10)     # 10 reads/s, one per replace

    def test_worst_case_under_ten_replacements_a_second_is_bounded(self):
        loop = _Loop()
        fs = _VirtualFs(b"", absent=True)      # every read is transient
        reader = _Reader(fs)
        signals = 0
        for replace in range(10):
            for offset in (0, 1, 2):           # three separate turns
                loop.now = replace * 100 + offset
                reader.request_refresh("doc", loop)
                signals += 1
                loop.advance(loop.now)
        loop.run(1000)
        self.assertEqual(reader.bursts, signals)
        # Three reads per burst is the hard ceiling. Measured cost is reported
        # in the branch note; this pins the arithmetic, not a machine.
        self.assertLessEqual(reader.reads, ATTEMPTS * signals)
        self.assertEqual(reader.reads, 90)     # 90 reads/s worst case
        self.assertEqual(reader.retries, 60)

    def test_a_real_small_document_read_is_cheap(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "canopy-classic-notification-badges.json"
            path.write_bytes(VALID)
            fs = _RealFs(path)
            for _ in range(20):
                fs.read(str(path))             # warm the OS cache
            started = time.perf_counter()
            for _ in range(200):
                text, reason = fs.read(str(path))
                self.assertIsNone(reason)
                self.assertEqual(len(text), len(VALID))
            elapsed = time.perf_counter() - started
        per_read_us = elapsed / 200 * 1e6
        self.assertLess(per_read_us, 5000)     # generous on a Windows host
        # Record the measurement for the branch note without making it a
        # flaky pass/fail threshold.
        ReadCostTests.measured_us_per_read = per_read_us

    def test_the_retry_budget_in_the_source_is_the_one_measured(self):
        self.assertIn("static constexpr int kReadAttempts = 3;", PUBLISHER)
        self.assertIn("static constexpr int kRetryDelayMs = 15;", PUBLISHER)
        self.assertEqual((ATTEMPTS, RETRY_MS), (3, 15))


# -- the source names every outcome ----------------------------------------
class SourceContractTests(unittest.TestCase):
    """The compiled reader must contain the states this file exercises."""

    def test_every_state_has_a_named_token_in_the_publisher(self):
        for token in ("file-absent", "file-empty", "read-raced",
                      "truncated-document", "wrong-schema", "key-set",
                      "counts-do-not-sum", "breakdown-does-not-sum",
                      "counts-not-the-projection", "not-regular-file",
                      "file-too-large", "not-ascii"):
            with self.subTest(token=token):
                self.assertIn(token, PUBLISHER)

    def test_a_failed_read_publishes_the_retained_document(self):
        self.assertIn("m_lastValid", PUBLISHER)
        self.assertIn("publish(retainedDocument(reason));", REFRESH)
        self.assertIn("m_haveValid", REFRESH)

    def test_a_refusal_still_reaches_publish(self):
        failed = REFRESH[REFRESH.index("if (!buildDocument("):]
        self.assertIn("publish(refusedDocument(reason));", failed)
        self.assertLess(failed.index("publish(refusedDocument(reason));"),
                        failed.index("return false;"))

    def test_the_retry_is_single_shot_and_bounded(self):
        self.assertIn("QTimer::singleShot(kRetryDelayMs", PUBLISHER)
        self.assertIn("m_attempt + 1 < kReadAttempts", REFRESH)
        self.assertNotIn("Qt::CoarseTimer", PUBLISHER)

    def test_the_read_is_one_bounded_read_and_the_size_comes_first(self):
        self.assertIn("file.read(kMaxDocumentBytes + 1)", READ_DOCUMENT)
        self.assertIn("const qint64 size = file.size();", READ_DOCUMENT)
        self.assertIn("data.size() != size", READ_DOCUMENT)
        self.assertIn("data.isEmpty()", READ_DOCUMENT)

    def test_the_parse_classifies_truncation_before_schema(self):
        for token in ("QJsonParseError::UnterminatedObject",
                      "QJsonParseError::UnterminatedArray",
                      "QJsonParseError::UnterminatedString"):
            with self.subTest(token=token):
                self.assertIn(token, MAIN_CPP)
                self.assertLess(MAIN_CPP.index(token),
                                MAIN_CPP.index('QStringLiteral("wrong-schema")'))
        self.assertIn("error.offset >= text.size() - 1", MAIN_CPP)


if __name__ == "__main__":
    unittest.main()
