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
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import shutil
import subprocess
from typing import Callable, NoReturn, Optional

from canopy_features.system.quick_controls_state import STATUS_LABELS

__all__ = [
    "BINARY_ABSENT",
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
                timeout: float = DEFAULT_TIMEOUT,
                max_output_bytes: int = MAX_OUTPUT_BYTES):
    """Load the document from the binary, or report a named unavailability.

    ``binary`` is an injection point for tests and packagers. When it is
    omitted, ``CANOPY_STATUS_BIN`` is consulted and then ``PATH``. A missing
    binary is ``StatusUnavailable(BINARY_ABSENT)``, never a fabricated status.
    A rejected document becomes ``StatusUnavailable(<rejection code>)`` so the
    shell keeps whatever it renders today.
    """
    if binary is None:
        binary = os.environ.get(BINARY_ENV) or shutil.which(BINARY_NAME)
    if not binary:
        return StatusUnavailable(BINARY_ABSENT, "canopy-status not found")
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
