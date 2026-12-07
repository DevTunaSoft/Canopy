"""Read the ``canopy.quick-controls.host-status.v2`` document in Python.

PR #975 adds ``rust/canopy-status``, a bounded read-only binary that emits one
total JSON document for the same four quick-controls domains the Python
provider serves. This module is the adapter between that document and the
mapping the compiled shell already consumes; it does not change the Python
provider, the Rust crate or any QML.

Consumer shape
--------------
The shell does not ask for ``label``/``value`` pairs. ``QuickControlsHostStatus
Backend::view(domain)`` in ``prototype/classic/main.cpp`` (line 2051) returns a
``QVariantMap`` whose keys are checked by ``trustedView`` in
``prototype/classic/QuickControlsOverlay.qml`` (line 330): ``domain``,
``status``, ``status_label``, ``source``, ``observed``, ``availability``,
``control``, ``settings``, ``detail_kind`` and ``detail_value``.
:meth:`RustStatusDocument.view` produces exactly that mapping (with extra
keys, which the QML gate ignores) so the adapter can be registered where
``canopyHostStatus`` is registered today.

The extra keys keep facts the flat consumer shape cannot carry:

* ``state`` and ``reason`` are copied verbatim. ``truncated`` therefore stays
  distinguishable from ``absent`` even though both render as unobserved.
* Session ``session_type``, ``seat`` and ``locked`` stay three separate keys,
  so a split session row never has to infer a type from the absence of a seat
  or turn an unset type into ``tty`` (the defect PR #975 exists to remove).
* Power keeps the five-token ``power_status`` and raw ``power_detail`` while
  ``status`` uses the shell's published three-token vocabulary.

Rejections
----------
Every parse failure raises :class:`RustStatusRejected` with one named code:
``bad-bytes``, ``bad-json``, ``duplicate-key``, ``not-an-object``,
``wrong-schema``, ``missing-domain``, ``unknown-domain``, ``missing-field``,
``domain-mismatch``, ``unknown-state``, ``unknown-reason``, ``empty-string``,
``wrong-type``, ``invalid-string``, ``out-of-range``, ``unknown-signal``,
``unknown-power-status``, ``unknown-session-type``, ``duplicate-note``,
``notes-not-bounded`` and ``state-reason-mismatch``. There is no silent
default for an unknown token and no empty string is accepted as a value.

Availability
------------
:func:`load_status` returns a :class:`StatusUnavailable` with a named code when
the binary cannot be found or run (``binary-absent``, ``binary-not-executable``,
``binary-unlaunchable``, ``binary-failed``, ``binary-timeout``,
``output-too-large``) or when the document is rejected. It never invents a
status; a caller that received ``StatusUnavailable`` keeps whatever it renders
today.

Refresh entry
-------------
:func:`refresh` is the caller the rest of this module was missing. One call
serves all four domains from the installed binary when it resolves and speaks
this schema, and from the file-by-file reader
(:mod:`canopy_features.quick_controls.host_status_provider`) when it does not,
with the refusal named on the result. The section at the end of this module
states the per-refresh fork budget, the bounded backoff for a misbehaving
binary and exactly what a user sees differently between the two sources.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import shutil
import subprocess
import threading
from typing import Any, Callable, NoReturn, Optional

from canopy_features.system.quick_controls_state import STATUS_LABELS

__all__ = [
    "BINARY_ABSENT",
    "BINARY_SCHEMA_MISMATCH",
    "BINARY_VERSION_FAILED",
    "BINARY_VERSION_UNPARSEABLE",
    "BinaryResolution",
    "RESOLUTION_ORDER",
    "clear_resolution_cache",
    "resolution_cache_stats",
    "resolve_binary",
    "DOMAINS",
    "POWER_STATUSES",
    "REASONS",
    "SCHEMA",
    "STATES",
    "StatusUnavailable",
    "RustStatusDocument",
    "RustStatusRejected",
    "NetworkStatus",
    "AudioStatus",
    "PowerStatus",
    "SessionStatus",
    "load_status",
    "parse_document",
    "BACKOFF_REFRESHES",
    "PATH_SOURCE",
    "RUST_SOURCE",
    "RefreshResult",
    "clear_refresh_state",
    "refresh",
]

SCHEMA = "canopy.quick-controls.host-status.v2"
DOMAINS = ("network", "audio", "power", "session")
STATES = ("present", "absent", "unreadable", "unrecognised", "truncated")
PRESENT, ABSENT, UNREADABLE, UNRECOGNISED, TRUNCATED = STATES

REASONS = frozenset({
    "ok",
    "file-absent",
    "file-unreadable",
    "file-too-large",
    "malformed-content",
    "not-regular-file",
    "out-of-range",
    "no-audio-cards",
    "no-battery",
    "no-default-sink",
    "no-lock-signal",
    "session-unset",
    "seat-unset",
    "unrecognised-status",
})

# Mirrors Reason::state in rust/canopy-status/src/model.rs. A top-level reason
# cannot disagree with its state; notes are secondary and are not paired.
REASON_STATES = {
    "ok": frozenset({PRESENT}),
    "file-absent": frozenset({ABSENT}),
    "file-unreadable": frozenset({UNREADABLE}),
    "file-too-large": frozenset({TRUNCATED}),
    "malformed-content": frozenset({UNRECOGNISED}),
    "not-regular-file": frozenset({UNREADABLE}),
    "out-of-range": frozenset({UNRECOGNISED}),
    "no-audio-cards": frozenset({ABSENT}),
    "no-battery": frozenset({ABSENT}),
    "no-default-sink": frozenset({UNREADABLE}),
    "no-lock-signal": frozenset({UNREADABLE}),
    "session-unset": frozenset({ABSENT}),
    "seat-unset": frozenset({UNREADABLE}),
    "unrecognised-status": frozenset({UNRECOGNISED}),
}

POWER_STATUSES = ("charging", "discharging", "full", "not-charging", "unknown")
SESSION_TYPES = ("x11", "wayland", "tty", "mir", "unspecified")
SIGNALS = ("route", "operstate")

# The compiled shell accepts exactly these tokens (QuickControlsOverlay.qml
# knownStatus/labelForStatus). The v2 document spells the fifth kernel state
# "not-charging"; the shell vocabulary spells it "not_charging", so the hyphen
# is translated here and nowhere else. Neither "full" nor "not-charging" is a
# stand-in for "unknown": both are observations the row must be able to say.
POWER_CONSUMER_STATUS = {
    "charging": "charging",
    "discharging": "discharging",
    "full": "full",
    "not-charging": "not_charging",
    "unknown": "unknown",
}

# One label table for the whole product: the contract's STATUS_LABELS. A copy
# here would be a second place to forget, and #1092 already found the cost of
# a label table that lags the vocabulary.
LABELS = dict(STATUS_LABELS)

# Named rejection codes. They are stable strings, not exception text.
BAD_BYTES = "bad-bytes"
BAD_JSON = "bad-json"
DUPLICATE_KEY = "duplicate-key"
NOT_AN_OBJECT = "not-an-object"
WRONG_SCHEMA = "wrong-schema"
MISSING_DOMAIN = "missing-domain"
UNKNOWN_DOMAIN = "unknown-domain"
MISSING_FIELD = "missing-field"
DOMAIN_MISMATCH = "domain-mismatch"
UNKNOWN_STATE = "unknown-state"
UNKNOWN_REASON = "unknown-reason"
EMPTY_STRING = "empty-string"
WRONG_TYPE = "wrong-type"
INVALID_STRING = "invalid-string"
OUT_OF_RANGE = "out-of-range"
UNKNOWN_SIGNAL = "unknown-signal"
UNKNOWN_POWER_STATUS = "unknown-power-status"
UNKNOWN_SESSION_TYPE = "unknown-session-type"
DUPLICATE_NOTE = "duplicate-note"
NOTES_NOT_BOUNDED = "notes-not-bounded"
STATE_REASON_MISMATCH = "state-reason-mismatch"

# Named availability codes (never fabricated into a reading).
BINARY_ABSENT = "binary-absent"
BINARY_NOT_EXECUTABLE = "binary-not-executable"
BINARY_UNLAUNCHABLE = "binary-unlaunchable"
BINARY_FAILED = "binary-failed"
BINARY_TIMEOUT = "binary-timeout"
OUTPUT_TOO_LARGE = "output-too-large"

BINARY_NAME = "canopy-status"
BINARY_ENV = "CANOPY_STATUS_BIN"

# Resolution refusals. ``binary-absent``/``binary-not-executable`` already
# exist for the document read; these name the version-contract checks so an
# operator can tell "not installed" from "installed, but not the binary this
# adapter speaks to".
BINARY_VERSION_FAILED = "binary-version-failed"
BINARY_VERSION_UNPARSEABLE = "binary-version-unparseable"
BINARY_SCHEMA_MISMATCH = "binary-schema-mismatch"

# The order documented in rust/canopy-status/README.md. A source is consulted
# only when every earlier source is absent; a candidate that exists but fails
# the version contract is refused, never silently replaced by a later source.
RESOLUTION_ORDER = ("argument", "environment", "path")
VERSION_PACKAGE = "canopy-status"
VERSION_SCHEMA_KEY = "wire-schema"
# Sentinel: the default subprocess probe. ``None`` explicitly means "no probe".
_DEFAULT_PROBE: Any = object()
MAX_FIELD_BYTES = 256
MAX_NOTES = 4
MAX_OUTPUT_BYTES = 64 * 1024
DEFAULT_TIMEOUT = 3.0


class RustStatusRejected(ValueError):
    """A v2 document failed a named contract check."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else code + ": " + detail)
        self.code = code
        self.detail = detail


def _reject(code: str, detail: str = "") -> NoReturn:
    raise RustStatusRejected(code, detail)


def _need(obj: dict, key: str, where: str):
    if key not in obj:
        _reject(MISSING_FIELD, where + "." + key)
    return obj[key]


def _object(value, where: str) -> dict:
    if type(value) is not dict:
        _reject(WRONG_TYPE, where)
    return value


def _string(value, where: str, allow_none: bool = True) -> Optional[str]:
    """Accept a bounded printable-ASCII token, ``None``, or reject loudly."""
    if value is None:
        if allow_none:
            return None
        _reject(WRONG_TYPE, where)
    if type(value) is not str:
        _reject(WRONG_TYPE, where)
    if value == "":
        _reject(EMPTY_STRING, where)
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError:
        _reject(INVALID_STRING, where)
    if len(encoded) > MAX_FIELD_BYTES:
        _reject(INVALID_STRING, where)
    if any(byte < 0x20 or byte > 0x7E for byte in encoded):
        _reject(INVALID_STRING, where)
    return value


def _required_string(value, where: str) -> str:
    text = _string(value, where, allow_none=False)
    assert text is not None
    return text


def _boolean(value, where: str) -> Optional[bool]:
    if value is None:
        return None
    if type(value) is not bool:
        _reject(WRONG_TYPE, where)
    return value


def _integer(value, where: str, low: int, high: int) -> Optional[int]:
    if value is None:
        return None
    if type(value) is not int:
        _reject(WRONG_TYPE, where)
    if not low <= value <= high:
        _reject(OUT_OF_RANGE, where)
    return value


def _token(value, where: str, allowed, code: str) -> Optional[str]:
    value = _string(value, where)
    if value is not None and value not in allowed:
        _reject(code, where + "=" + value)
    return value


def _common(obj: dict, domain: str) -> tuple:
    state = _required_string(_need(obj, "state", domain), domain + ".state")
    reason = _required_string(_need(obj, "reason", domain), domain + ".reason")
    if state not in STATES:
        _reject(UNKNOWN_STATE, domain + ".state=" + state)
    if reason not in REASONS:
        _reject(UNKNOWN_REASON, domain + ".reason=" + reason)
    if state not in REASON_STATES[reason]:
        _reject(STATE_REASON_MISMATCH, domain + ":" + state + "/" + reason)
    notes_value = _need(obj, "notes", domain)
    if type(notes_value) is not list:
        _reject(WRONG_TYPE, domain + ".notes")
    if len(notes_value) > MAX_NOTES:
        _reject(NOTES_NOT_BOUNDED, domain + ".notes")
    notes = []
    for index, note in enumerate(notes_value):
        note = _required_string(note, domain + ".notes[%d]" % index)
        if note not in REASONS:
            _reject(UNKNOWN_REASON, domain + ".notes[%d]=%s" % (index, note))
        if note in notes:
            _reject(DUPLICATE_NOTE, domain + ".notes[%d]" % index)
        notes.append(note)
    return state, reason, tuple(notes)


@dataclass(frozen=True)
class NetworkStatus:
    state: str
    reason: str
    connected: Optional[bool]
    interface: Optional[str]
    signal: Optional[str]
    notes: tuple


@dataclass(frozen=True)
class AudioStatus:
    state: str
    reason: str
    card_index: Optional[int]
    card_name: Optional[str]
    default_sink: Optional[str]
    notes: tuple


@dataclass(frozen=True)
class PowerStatus:
    state: str
    reason: str
    status: Optional[str]
    detail: Optional[str]
    percent: Optional[int]
    device: Optional[str]
    notes: tuple


@dataclass(frozen=True)
class SessionStatus:
    state: str
    reason: str
    session_type: Optional[str]
    seat: Optional[str]
    desktop: Optional[str]
    locked: Optional[bool]
    notes: tuple


def _decision(allowed: bool, reason: str) -> dict:
    disclosures = {
        "ok": "Available",
        "bridge-disabled": "Unavailable — host control bridge disabled",
        "privileged-host-change": (
            "Unavailable — privileged host changes are not performed"),
        "invalid-domain": "Unavailable — unknown control domain",
    }
    return {
        "allowed": allowed,
        "reason": reason,
        "disclosure": disclosures.get(
            reason, "Unavailable — no host control interface"),
    }


def _invalid_domain_view() -> dict:
    return {
        "domain": "unknown",
        "status": "unknown",
        "status_label": LABELS["unknown"],
        "source": "none",
        "observed": False,
        "availability": "UNAVAILABLE",
        "control": _decision(False, "invalid-domain"),
        "settings": _decision(False, "invalid-domain"),
        "detail_kind": "",
        "detail_value": None,
        "state": "unknown",
        "reason": "invalid-domain",
        "notes": [],
    }


@dataclass(frozen=True)
class RustStatusDocument:
    """One validated v2 document. Four independent readings, no defaults."""

    schema: str
    network: NetworkStatus
    audio: AudioStatus
    power: PowerStatus
    session: SessionStatus

    def __post_init__(self):
        if self.schema != SCHEMA:
            _reject(WRONG_SCHEMA, repr(self.schema))
        for domain in DOMAINS:
            if type(getattr(self, domain)) is not {
                    "network": NetworkStatus, "audio": AudioStatus,
                    "power": PowerStatus, "session": SessionStatus}[domain]:
                _reject(WRONG_TYPE, "domains." + domain)

    @property
    def available(self) -> bool:
        return True

    def domain(self, name: str):
        if name not in DOMAINS:
            raise KeyError(name)
        return getattr(self, name)

    def _status_detail(self, domain: str) -> tuple:
        reading = getattr(self, domain)
        if reading.state != PRESENT:
            return "unknown", "", None
        if domain == "network":
            if reading.connected is True:
                detail = ("interface", reading.interface) if reading.interface \
                    else ("", None)
                return "connected", detail[0], detail[1]
            if reading.connected is False:
                return "disconnected", "", None
            return "unknown", "", None
        if domain == "audio":
            if reading.card_name is not None:
                return "unknown", "audio_card", reading.card_name
            return "unknown", "", None
        if domain == "power":
            status = POWER_CONSUMER_STATUS[reading.status] \
                if reading.status is not None else "unknown"
            if reading.percent is not None:
                return status, "battery", reading.percent
            return status, "", None
        # session
        status = "locked" if reading.locked is True else "active"
        if reading.desktop is not None:
            return status, "desktop", reading.desktop
        if reading.session_type is not None:
            return status, "session_type", reading.session_type
        return status, "", None

    def view(self, domain: str) -> dict:
        """Return the mapping the compiled shell expects for one domain.

        Extra keys are additive and ignored by ``trustedView``; they carry the
        facts the flat consumer shape cannot: ``state``/``reason`` keep
        ``truncated`` apart from ``absent``, and session type/seat/lock stay
        separate fields.
        """
        if domain not in DOMAINS:
            return _invalid_domain_view()
        reading = getattr(self, domain)
        status, detail_kind, detail_value = self._status_detail(domain)
        result = {
            "domain": domain,
            "status": status,
            "status_label": LABELS.get(status, LABELS["unknown"]),
            "source": "host-status" if reading.state == PRESENT else "none",
            "observed": reading.state == PRESENT,
            "availability": "UNAVAILABLE",
            "control": _decision(
                False,
                "privileged-host-change"
                if domain in ("power", "session") else "no-host-interface"),
            "settings": _decision(False, "bridge-disabled"),
            "detail_kind": detail_kind,
            "detail_value": detail_value,
            "state": reading.state,
            "reason": reading.reason,
            "notes": list(reading.notes),
        }
        if domain == "network":
            result.update({
                "connected": reading.connected,
                "interface": reading.interface,
                "signal": reading.signal,
            })
        elif domain == "audio":
            result.update({
                "card_index": reading.card_index,
                "card_name": reading.card_name,
                "default_sink": reading.default_sink,
            })
        elif domain == "power":
            result.update({
                "power_status": reading.status,
                "power_detail": reading.detail,
                "percent": reading.percent,
                "device": reading.device,
            })
        else:
            result.update({
                "session_type": reading.session_type,
                "seat": reading.seat,
                "desktop": reading.desktop,
                "locked": reading.locked,
            })
        return result

    def as_consumer_mapping(self) -> dict:
        """All four domains in the shape the shell registers today."""
        return {domain: self.view(domain) for domain in DOMAINS}


@dataclass(frozen=True)
class StatusUnavailable:
    """The binary or its document could not answer. Never a fabricated row."""

    code: str
    detail: str = ""

    @property
    def available(self) -> bool:
        return False


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise RustStatusRejected(DUPLICATE_KEY, key)
        obj[key] = value
    return obj


def parse_document(payload: bytes) -> RustStatusDocument:
    """Parse and validate one v2 document from bytes.

    Raises :class:`RustStatusRejected` with a named code for every contract
    violation; a missing field is never replaced by ``None``.
    """
    if type(payload) is not bytes:
        _reject(BAD_BYTES, "payload is not bytes")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        _reject(BAD_BYTES, "payload is not UTF-8")
    try:
        root = json.loads(text, object_pairs_hook=_pairs)
    except RustStatusRejected:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        _reject(BAD_JSON, str(exc))
    if type(root) is not dict:
        _reject(NOT_AN_OBJECT, type(root).__name__)
    root = _object(root, "root")
    if root.get("schema") != SCHEMA or type(root.get("schema")) is not str:
        _reject(WRONG_SCHEMA, repr(root.get("schema")))
    if "domains" not in root:
        _reject(MISSING_DOMAIN, "domains")
    domains = _object(root["domains"], "domains")
    for required in DOMAINS:
        if required not in domains:
            _reject(MISSING_DOMAIN, required)
    for supplied in domains:
        if supplied not in DOMAINS:
            _reject(UNKNOWN_DOMAIN, str(supplied))

    parsed = {}
    for domain in DOMAINS:
        obj = _object(domains[domain], "domains." + domain)
        declared = _required_string(
            _need(obj, "domain", "domains." + domain), domain + ".domain")
        if declared != domain:
            _reject(DOMAIN_MISMATCH, declared)
        state, reason, notes = _common(obj, domain)
        if domain == "network":
            parsed[domain] = NetworkStatus(
                state=state, reason=reason,
                connected=_boolean(_need(obj, "connected", domain),
                                   "network.connected"),
                interface=_string(_need(obj, "interface", domain),
                                  "network.interface"),
                signal=_token(_need(obj, "signal", domain), "network.signal",
                              SIGNALS, UNKNOWN_SIGNAL),
                notes=notes,
            )
        elif domain == "audio":
            parsed[domain] = AudioStatus(
                state=state, reason=reason,
                card_index=_integer(_need(obj, "card_index", domain),
                                    "audio.card_index", 0, 255),
                card_name=_string(_need(obj, "card_name", domain),
                                  "audio.card_name"),
                default_sink=_string(_need(obj, "default_sink", domain),
                                     "audio.default_sink"),
                notes=notes,
            )
        elif domain == "power":
            parsed[domain] = PowerStatus(
                state=state, reason=reason,
                status=_token(_need(obj, "status", domain), "power.status",
                              POWER_STATUSES, UNKNOWN_POWER_STATUS),
                detail=_string(_need(obj, "detail", domain), "power.detail"),
                percent=_integer(_need(obj, "percent", domain),
                                 "power.percent", 0, 100),
                device=_string(_need(obj, "device", domain), "power.device"),
                notes=notes,
            )
        else:
            parsed[domain] = SessionStatus(
                state=state, reason=reason,
                session_type=_token(
                    _need(obj, "session_type", domain), "session.session_type",
                    SESSION_TYPES, UNKNOWN_SESSION_TYPE),
                seat=_string(_need(obj, "seat", domain), "session.seat"),
                desktop=_string(_need(obj, "desktop", domain),
                                "session.desktop"),
                locked=_boolean(_need(obj, "locked", domain),
                                "session.locked"),
                notes=notes,
            )

    return RustStatusDocument(
        schema=SCHEMA,
        network=parsed["network"], audio=parsed["audio"],
        power=parsed["power"], session=parsed["session"],
    )


class _BinaryProblem(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class BinaryResolution:
    """One resolution attempt, accepted or refused, with its source named.

    ``binary`` is set only when the candidate exists, is executable and
    answered ``--version`` with this module's wire schema. ``source`` is one of
    :data:`RESOLUTION_ORDER`, or ``"none"`` when no source held a candidate at
    all. ``reason`` is the named refusal code; ``detail`` never carries a
    reading.
    """

    binary: Optional[str]
    source: str
    reason: Optional[str] = None
    detail: str = ""
    version: Optional[str] = None


def _run_binary(argv, timeout: float) -> bytes:
    completed = subprocess.run(
        argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=timeout, check=False)
    if completed.returncode != 0:
        raise _BinaryProblem(BINARY_FAILED,
                             "exit status %d" % completed.returncode)
    return completed.stdout


def load_status(binary: Optional[str] = None, *,
                runner: Optional[Callable[[list, float], bytes]] = None,
                probe: Optional[Callable[[str], bytes]] = _DEFAULT_PROBE,
                timeout: float = DEFAULT_TIMEOUT,
                max_output_bytes: int = MAX_OUTPUT_BYTES):
    """Load the document from the binary, or report a named unavailability.

    ``binary`` is an injection point for tests and packagers. When it is
    omitted, ``CANOPY_STATUS_BIN`` is consulted and then ``PATH`` (see
    :func:`resolve_binary`). A candidate is accepted only when the same
    executable answers ``--version`` with ``canopy-status <version>`` and
    ``wire-schema canopy.quick-controls.host-status.v2``; a binary that answers
    otherwise is refused with a named code and is not replaced by a later
    source. A missing binary is ``StatusUnavailable(BINARY_ABSENT)``, never a
    fabricated status. A rejected document becomes
    ``StatusUnavailable(<rejection code>)`` so the shell keeps whatever it
    renders today.

    ``runner`` overrides the ``--json`` launch. Because that seam owns process
    launch for a test or packager fixture, supplying it also suppresses the
    ``--version`` probe; a caller that keeps the real launch channel gets the
    contract check. ``probe`` replaces only the ``--version`` probe.
    """
    resolution = resolve_binary(
        binary, probe=None if runner is not None else probe)
    if resolution.binary is None:
        return StatusUnavailable(resolution.reason or BINARY_ABSENT,
                                 resolution.detail)
    binary = resolution.binary
    if not os.path.isfile(binary):
        return StatusUnavailable(BINARY_ABSENT, binary)
    if not os.access(binary, os.X_OK):
        return StatusUnavailable(BINARY_NOT_EXECUTABLE, binary)
    call = runner or _run_binary
    try:
        payload = call([binary, "--json"], timeout)
    except _BinaryProblem as exc:
        return StatusUnavailable(exc.code, exc.detail)
    except subprocess.TimeoutExpired:
        return StatusUnavailable(BINARY_TIMEOUT, binary)
    except OSError as exc:
        return StatusUnavailable(BINARY_UNLAUNCHABLE, str(exc))
    if type(payload) is not bytes:
        return StatusUnavailable(BINARY_FAILED, "runner did not return bytes")
    if len(payload) > max_output_bytes:
        return StatusUnavailable(OUTPUT_TOO_LARGE,
                                 "%d bytes" % len(payload))
    try:
        return parse_document(payload)
    except RustStatusRejected as exc:
        return StatusUnavailable(exc.code, exc.detail)


def _identity(path):
    """Identity of one file, or ``None`` when it is not there.

    A cached resolution is reused only while this marker is unchanged, so a
    replaced binary at the same path is probed again instead of trusted.
    """
    if not path:
        return None
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _path_stamp(path_env):
    """Filesystem fingerprint of every ``PATH`` entry; no process is spawned.

    An install or an uninstall inside a directory that is already on ``PATH``
    changes this fingerprint even though the ``PATH`` string did not move, so
    the cached decision cannot outlive the file it described.
    """
    marks = []
    for entry in path_env.split(os.pathsep):
        if not entry:
            continue
        candidate = os.path.join(entry, BINARY_NAME)
        marks.append((entry, _identity(candidate)))
        if os.name == "nt":
            marks.append((entry, _identity(candidate + ".exe")))
    return tuple(marks)


def _version_probe(binary: str) -> bytes:
    """Run ``--version`` and return its stdout; a non-zero exit is named."""
    completed = subprocess.run(
        [binary, "--version"], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=DEFAULT_TIMEOUT, check=False)
    if completed.returncode != 0:
        raise _BinaryProblem(BINARY_VERSION_FAILED,
                             "exit status %d" % completed.returncode)
    return completed.stdout


def _key_value(line, key):
    """Return the single token after ``key``, or ``None`` for any other shape."""
    prefix = key + " "
    if not line.startswith(prefix):
        return None
    value = line[len(prefix):]
    if not value or any(char.isspace() for char in value):
        return None
    return value


def _version_contract(candidate, source, payload):
    """Accept exactly the two-line contract, or refuse it by name."""
    def refuse(reason, detail):
        return BinaryResolution(None, source, reason, detail or candidate)

    if type(payload) is not bytes:
        return refuse(BINARY_VERSION_UNPARSEABLE, "not bytes")
    try:
        text = payload.decode("ascii")
    except UnicodeDecodeError:
        return refuse(BINARY_VERSION_UNPARSEABLE, "not ascii")
    lines = text.splitlines()
    if len(lines) != 2:
        return refuse(BINARY_VERSION_UNPARSEABLE,
                      "%d lines" % len(lines))
    version = _key_value(lines[0], VERSION_PACKAGE)
    schema = _key_value(lines[1], VERSION_SCHEMA_KEY)
    if version is None or schema is None:
        return refuse(BINARY_VERSION_UNPARSEABLE, "not key value")
    if schema != SCHEMA:
        # A binary of another schema is documented proof of a mismatch, not a
        # missing binary, so it keeps its own code and is never substituted.
        return BinaryResolution(None, source, BINARY_SCHEMA_MISMATCH, schema)
    return BinaryResolution(candidate, source, None, "", version)


def _gate(candidate, source, probe):
    """Accept one candidate only when it is executable and speaks the schema."""
    if not candidate:
        return BinaryResolution(None, source, BINARY_ABSENT,
                                "canopy-status not found")
    if not os.path.isfile(candidate):
        return BinaryResolution(None, source, BINARY_ABSENT, candidate)
    if not os.access(candidate, os.X_OK):
        return BinaryResolution(None, source, BINARY_NOT_EXECUTABLE, candidate)
    if probe is None:
        return BinaryResolution(candidate, source)
    try:
        payload = probe(candidate)
    except _BinaryProblem as exc:
        return BinaryResolution(None, source, exc.code,
                                exc.detail or candidate)
    except subprocess.TimeoutExpired:
        return BinaryResolution(None, source, BINARY_TIMEOUT, candidate)
    except OSError as exc:
        return BinaryResolution(None, source, BINARY_UNLAUNCHABLE, str(exc))
    return _version_contract(candidate, source, payload)


_RESOLUTION_CACHE = {}
_RESOLUTION_LOCK = threading.Lock()
_RESOLUTION_STATS = {"hits": 0, "misses": 0}


def clear_resolution_cache():
    """Forget every cached decision (used by tests and after an upgrade)."""
    with _RESOLUTION_LOCK:
        _RESOLUTION_CACHE.clear()
        _RESOLUTION_STATS["hits"] = 0
        _RESOLUTION_STATS["misses"] = 0


def resolution_cache_stats():
    """Return a copy of the hit/miss counters; a hit forks nothing."""
    with _RESOLUTION_LOCK:
        stats = dict(_RESOLUTION_STATS)
        stats["entries"] = len(_RESOLUTION_CACHE)
    return stats


def resolve_binary(binary: Optional[str] = None, *,
                   probe: Optional[Callable[[str], bytes]] = _DEFAULT_PROBE,
                   which: Optional[Callable[[str], Optional[str]]] = None
                   ) -> BinaryResolution:
    """Resolve the status binary in the documented order and prove its schema.

    Order (``RESOLUTION_ORDER``): the ``binary`` argument, then
    ``CANOPY_STATUS_BIN``, then ``PATH`` through ``shutil.which``. The first
    source that holds anything decides: a candidate that exists but answers
    ``--version`` with another package, another wire schema or an unparseable
    shape is refused with that named code, and a later source is not consulted,
    so a wrong binary is never silently replaced. Only a source that is empty
    falls through to the next one.

    ``probe`` runs ``--version`` for one candidate; the default runs the real
    executable. ``None`` means the caller owns process launch (a test runner
    seam) and the contract is not checked; such a decision is never cached.

    Decisions are cached per (argument, environment value, ``PATH``, lookup
    callable) and invalidated when the argument/environment file identity or
    any ``PATH`` candidate's identity changes, so a refresh that renders many
    rows forks ``--version`` once per binary, not once per row.
    """
    requested = binary
    if binary is None:
        binary = os.environ.get(BINARY_ENV) or None
        if binary is not None:
            source = "environment"
        else:
            binary = (shutil.which(BINARY_NAME) if which is None
                      else which(BINARY_NAME))
            source = "path"
    else:
        source = "argument"
    env_binary = os.environ.get(BINARY_ENV) or None
    path_env = os.environ.get("PATH") or ""
    key = (requested, env_binary, path_env, which)
    stamp = (_identity(requested), _identity(env_binary),
             _path_stamp(path_env))
    with _RESOLUTION_LOCK:
        cached = _RESOLUTION_CACHE.get(key)
        if cached is not None and cached[1] == stamp:
            _RESOLUTION_STATS["hits"] += 1
            return cached[0]
    effective = _version_probe if probe is _DEFAULT_PROBE else probe
    resolution = _gate(binary, source, effective)
    if probe is not None:
        with _RESOLUTION_LOCK:
            _RESOLUTION_STATS["misses"] += 1
            _RESOLUTION_CACHE[key] = (resolution, stamp)
    return resolution


# ---------------------------------------------------------------------------
# The one refresh entry
# ---------------------------------------------------------------------------
#
# ``refresh()`` is the caller the rest of this module was missing: the quick
# controls panel asks for a reading, and gets one from the installed binary when
# that binary proves the version contract, otherwise from the file-by-file path
# reader (``host_status_provider.probe``). It is deliberately a *single* entry
# point -- one call, four domains, one decision about which source served them.
# Mixing sources inside one refresh is impossible by construction, which is what
# keeps a row from claiming a fact the other source contradicts in the same
# paint.
#
# Cost
# ----
# A refresh performs exactly one document launch (``--json``). No domain, row,
# detail or note triggers another process: the four views are projected from the
# one document that was read. On top of that, a *cold* resolution costs one
# ``--version`` launch; the resolution cache in :func:`resolve_binary` keeps that
# to once per binary identity, so N refreshes of an installed binary cost N + 1
# launches in total, and the steady state is one fork per refresh. A refresh
# that falls back because no binary is installed forks nothing at all after the
# first refusal is cached.
#
# Degradation
# -----------
# Every refusal keeps its own name. ``refresh().reason`` is ``"ok"`` only when
# the Rust document served the refresh; otherwise it is the exact adapter or
# rejection code (``binary-absent``, ``binary-schema-mismatch``,
# ``binary-timeout``, ``wrong-schema``, ``bad-json``, ...) and ``detail`` is the
# refusal's detail. The fallback is a *reported* degradation, never a silent
# one: a caller can log, count or display the reason, and the four rows still
# render.
#
# A binary that misbehaves is not re-probed on every refresh. A refused schema
# (either the ``--version`` contract or the document itself), an unparseable
# version or a timeout arms a bounded backoff: the next ``BACKOFF_REFRESHES``
# refreshes serve the fallback immediately, without a fork, and the refresh
# after that tries the binary again. The backoff is keyed on the candidate's
# identity, so replacing the file (an upgrade) retries at once instead of
# waiting out a window that described a different binary. A timeout is included
# because retrying a hung binary every refresh would spend the whole timeout
# budget on every paint; the bounded retry still recovers when the stall clears.
#
# What the user sees
# ------------------
# Both sources render through the same shell keys, so a row looks the same when
# it is served by either: same ``status`` token, same ``status_label``, same
# ``detail_kind``/``detail_value`` and the same denied ``control``/``settings``
# decisions. The differences that remain are the ones a user can actually
# notice:
#
# * on the Rust path the four readings come from one process reading the host
#   once, so a battery percentage and a route cannot be a second apart; on the
#   fallback they are four independent file reads;
# * the fallback has no ``truncated`` state (its reader refuses an oversized
#   file as ``file-too-large``/``value-too-long``), which maps to the Rust
#   ``truncated`` state, so the two agree that such a domain is unobserved even
#   though their reason tokens differ;
# * ``session_type`` is never empty in the fallback (it says ``unspecified``)
#   while the Rust document can carry ``None``; both render the same row, but
#   only the extra ``session_type`` key distinguishes them.
#
# The two sources *can* disagree about a value: they are separate readers of a
# host that changes, and they map a few edge cases differently (an ALSA card
# name the Rust parser rejects but the Python one accepts, or a route flag
# change between the two reads). When they disagree the user sees whichever
# source won this refresh -- never a blend -- and ``RefreshResult.source`` plus
# ``.reason`` say which one it was, so a disagreement is attributable rather
# than mysterious.

RUST_SOURCE = "rust"
PATH_SOURCE = "path"

# How many refreshes serve the fallback without touching a refused binary
# before one refresh is allowed to try it again. Five is short enough that a
# corrected install is picked up within seconds of normal panel use and long
# enough that a permanently wrong binary costs one probe per six refreshes
# instead of one per refresh.
BACKOFF_REFRESHES = 5

# Refusals that describe *this installed file* rather than a transient launch
# problem, plus the timeout whose retry would otherwise be paid on every paint.
_BACKOFF_CODES = frozenset({
    BINARY_SCHEMA_MISMATCH,
    BINARY_VERSION_UNPARSEABLE,
    WRONG_SCHEMA,
    BINARY_TIMEOUT,
})

_BACKOFF = {}
_BACKOFF_LOCK = threading.Lock()


@dataclass(frozen=True)
class RefreshResult:
    """One refresh: which source served it, why, and the four shell views.

    ``document`` is the validated Rust document when the binary served the
    refresh and ``None`` otherwise; ``fallback`` is the path reader's immutable
    snapshot in the other case. ``views`` is always the four-domain mapping the
    compiled shell consumes, built from exactly one of the two sources.
    ``backoff_remaining`` is non-zero only while a refused binary is being
    skipped, and names how many more refreshes will skip it.
    """

    source: str
    reason: str
    views: dict
    detail: str = ""
    binary: Optional[str] = None
    version: Optional[str] = None
    document: Optional[RustStatusDocument] = None
    fallback: Optional[object] = None
    backoff_remaining: int = 0

    @property
    def fell_back(self) -> bool:
        return self.source != RUST_SOURCE

    def view(self, domain: str) -> dict:
        return self.views.get(domain, _invalid_domain_view())

    def as_consumer_mapping(self) -> dict:
        return dict(self.views)


@dataclass(frozen=True)
class _Backoff:
    remaining: int
    code: str
    detail: str


def _bounded_probe(timeout: float):
    """A ``--version`` probe bounded by the refresh timeout, not a default."""

    def probe(binary):
        completed = subprocess.run(
            [binary, "--version"], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=timeout, check=False)
        if completed.returncode != 0:
            raise _BinaryProblem(BINARY_VERSION_FAILED,
                                 "exit status %d" % completed.returncode)
        return completed.stdout

    return probe


def _refresh_key(binary, which):
    """Identity of the candidate this refresh would probe.

    The path and environment strings alone would keep a backoff armed after the
    file was replaced; the identity of the file on disk ends it at once, so an
    upgrade is retried on the next refresh instead of after the window.
    """
    env_binary = os.environ.get(BINARY_ENV) or None
    path_env = os.environ.get("PATH") or ""
    if binary is not None:
        candidate = binary
    elif env_binary is not None:
        candidate = env_binary
    else:
        lookup = shutil.which if which is None else which
        candidate = lookup(BINARY_NAME)
    return (binary, env_binary, path_env, which, _identity(candidate))


def _arm_backoff(key, code, detail):
    with _BACKOFF_LOCK:
        _BACKOFF[key] = _Backoff(BACKOFF_REFRESHES, code, detail)
    return BACKOFF_REFRESHES


def _disarm_backoff(key):
    with _BACKOFF_LOCK:
        _BACKOFF.pop(key, None)


def _take_backoff(key):
    """Spend one skipped refresh, or return ``None`` when the binary is due.

    When the last skip is spent the stored refusal is cleared and the
    resolution cache is dropped, so the next refresh performs one real probe
    instead of reading back the refusal it cached the first time.
    """
    with _BACKOFF_LOCK:
        entry = _BACKOFF.get(key)
        if entry is None:
            return None
        left = entry.remaining - 1
        if left > 0:
            _BACKOFF[key] = _Backoff(left, entry.code, entry.detail)
        else:
            _BACKOFF.pop(key, None)
    if left == 0:
        clear_resolution_cache()
    detail = entry.detail
    if left:
        detail = "%s; %d refresh(es) left before retry" % (detail or entry.code,
                                                           left)
    else:
        detail = "%s; retrying next refresh" % (detail or entry.code)
    return _Backoff(left, entry.code, detail)


def clear_refresh_state():
    """Forget every backoff window (used by tests and after an upgrade)."""
    with _BACKOFF_LOCK:
        _BACKOFF.clear()


# The path reader's closed reason vocabulary mapped onto the Rust document's
# state names. ``value-too-long`` is the v1 reader's refusal to present a
# truncated value; the Rust document calls that same condition ``truncated``.
_PATH_STATES = {
    "file-absent": ABSENT,
    "no-audio-cards": ABSENT,
    "no-battery": ABSENT,
    "session-unset": ABSENT,
    "file-unreadable": UNREADABLE,
    "not-regular-file": UNREADABLE,
    "no-default-sink": UNREADABLE,
    "no-lock-signal": UNREADABLE,
    "seat-unset": UNREADABLE,
    "malformed-content": UNRECOGNISED,
    "out-of-range": UNRECOGNISED,
    "file-too-large": TRUNCATED,
    "value-too-long": TRUNCATED,
}

_EMPTY_EXTRA = {
    "network": {"connected": None, "interface": None, "signal": None},
    "audio": {"card_index": None, "card_name": None, "default_sink": None},
    "power": {"power_status": None, "power_detail": None, "percent": None,
              "device": None},
    "session": {"session_type": None, "seat": None, "desktop": None,
                "locked": None},
}


def _path_status_detail(domain: str, value) -> tuple:
    """The same status/detail decision :meth:`RustStatusDocument.view` makes."""
    if domain == "network":
        if value.connected is True:
            if value.interface:
                return "connected", "interface", value.interface
            return "connected", "", None
        return "disconnected", "", None
    if domain == "audio":
        if value.card_name:
            return "unknown", "audio_card", value.card_name
        return "unknown", "", None
    if domain == "power":
        status = POWER_CONSUMER_STATUS.get(value.status, "unknown")
        if value.percent is not None:
            return status, "battery", value.percent
        return status, "", None
    status = "locked" if value.locked is True else "active"
    if value.desktop:
        return status, "desktop", value.desktop
    if value.session_type:
        return status, "session_type", value.session_type
    return status, "", None


def _path_extra(domain: str, value) -> dict:
    if value is None:
        return dict(_EMPTY_EXTRA[domain])
    if domain == "network":
        return {"connected": value.connected,
                "interface": value.interface or None,
                "signal": value.signal}
    if domain == "audio":
        return {"card_index": value.card_index, "card_name": value.card_name,
                "default_sink": value.default_sink}
    if domain == "power":
        return {"power_status": value.status, "power_detail": value.detail,
                "percent": value.percent, "device": value.device}
    return {"session_type": value.session_type,
            "seat": value.seat or None,
            "desktop": value.desktop or None,
            "locked": value.locked}


def _path_view(reading) -> dict:
    """Project one path-reader reading into the shell's consumer mapping.

    The ten keys ``trustedView`` checks are produced exactly as the compiled
    backend produces them, so a row does not change shape when the Rust path is
    unavailable. ``state`` is the Rust document's vocabulary so the two sources
    are comparable; the fallback's own ``reason`` token is kept verbatim.
    """
    domain = reading.domain
    privileged = domain in ("power", "session")
    result = {
        "domain": domain,
        "availability": "UNAVAILABLE",
        "control": _decision(
            False,
            "privileged-host-change" if privileged else "no-host-interface"),
        "settings": _decision(False, "bridge-disabled"),
        "notes": list(reading.notes),
    }
    if reading.available:
        status, detail_kind, detail_value = _path_status_detail(
            domain, reading.value)
        result.update({
            "status": status,
            "status_label": LABELS.get(status, LABELS["unknown"]),
            "source": "host-status",
            "observed": True,
            "detail_kind": detail_kind,
            "detail_value": detail_value,
            "state": PRESENT,
            "reason": "ok",
        })
        result.update(_path_extra(domain, reading.value))
        return result
    result.update({
        "status": "unknown",
        "status_label": LABELS["unknown"],
        "source": "none",
        "observed": False,
        "detail_kind": "",
        "detail_value": None,
        "state": _PATH_STATES.get(reading.reason, UNRECOGNISED),
        "reason": reading.reason,
    })
    result.update(_path_extra(domain, None))
    return result


def _read_paths(environ, paths):
    """One bounded pass of the file-by-file reader, plus its four views."""
    from canopy_features.quick_controls import host_status_provider as provider

    if environ is None:
        environ = os.environ
    snapshot = provider.probe(environ=environ, paths=paths)
    views = {domain: _path_view(getattr(snapshot, domain))
             for domain in DOMAINS}
    return snapshot, views


def _fallback(reason, detail, environ, paths, *, backoff_remaining=0):
    snapshot, views = _read_paths(environ, paths)
    return RefreshResult(
        source=PATH_SOURCE, reason=reason, detail=detail, views=views,
        fallback=snapshot, backoff_remaining=backoff_remaining)


def refresh(binary: Optional[str] = None, *, timeout: float = DEFAULT_TIMEOUT,
            environ=None, paths=None,
            probe: Optional[Callable[[str], bytes]] = None,
            which: Optional[Callable[[str], Optional[str]]] = None,
            runner: Optional[Callable[[list, float], bytes]] = None
            ) -> RefreshResult:
    """Serve one refresh from the Rust binary, or from the path reader.

    The binary is resolved in the documented order (``binary`` argument,
    ``CANOPY_STATUS_BIN``, ``PATH``) and must answer ``--version`` with this
    module's wire schema. When it does, its single ``--json`` document supplies
    all four domains and :attr:`RefreshResult.document` holds it; when it does
    not, the file-by-file reader supplies all four domains and the refusal is
    recorded in :attr:`RefreshResult.reason`/``.detail`` rather than swallowed.

    ``timeout`` bounds both launches (the ``--version`` probe and the document
    read), so a hung binary costs at most that long and then degrades to the
    fallback with ``binary-timeout``. ``environ`` is the mapping handed to the
    path reader (``os.environ`` by default, the same source the compiled panel
    reads); ``paths`` is a ``HostPaths`` fixture for tests. ``probe``, ``which``
    and ``runner`` are injection seams for those same two launches.

    A refused schema, an unparseable version or a timeout arms
    :data:`BACKOFF_REFRESHES` skipped refreshes; see the module section above
    for the cost, degradation and user-visible consequences.
    """
    key = _refresh_key(binary, which)
    skipped = _take_backoff(key)
    if skipped is not None:
        return _fallback(skipped.code, skipped.detail, environ, paths,
                         backoff_remaining=skipped.remaining)

    resolution = resolve_binary(
        binary, probe=_bounded_probe(timeout) if probe is None else probe,
        which=which)
    if resolution.binary is None:
        reason = resolution.reason or BINARY_ABSENT
        remaining = 0
        if reason in _BACKOFF_CODES:
            remaining = _arm_backoff(key, reason, resolution.detail)
        return _fallback(reason, resolution.detail, environ, paths,
                         backoff_remaining=remaining)

    status = load_status(resolution.binary, runner=runner, probe=None,
                         timeout=timeout)
    if isinstance(status, RustStatusDocument):
        _disarm_backoff(key)
        return RefreshResult(
            source=RUST_SOURCE, reason="ok", views=status.as_consumer_mapping(),
            binary=resolution.binary, version=resolution.version,
            document=status)
    reason = getattr(status, "code", BINARY_FAILED)
    detail = getattr(status, "detail", "")
    remaining = 0
    if reason in _BACKOFF_CODES:
        remaining = _arm_backoff(key, reason, detail)
    return _fallback(reason, detail, environ, paths,
                     backoff_remaining=remaining)
