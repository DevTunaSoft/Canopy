"""Bounded, read-only host status provider for Canopy quick controls.

The quick-controls panel currently says "Unavailable - no host control
interface" for every row because no trusted source supplies a reading. Most of
that information is already visible on Linux without root: the kernel route
table, ALSA card list, power-supply capacity and the session environment. This
module reads those declared files and returns one immutable, bounded reading
per domain.

Contract (every domain is independent and optional):

``network``
    ``/proc/net/route`` default route, or ``/sys/class/net/*/operstate`` as a
    fallback when the route table is absent. Never reads a key, credential,
    ESSID, address or packet; only the interface name and an up/down fact.
``audio``
    ``/proc/asound/cards`` presence plus an optional default-sink name read
    from a caller-declared file. The sink is detail only: a readable card list
    is already a real answer, and a missing sink is a bounded note, never an
    invented name.
``power``
    ``/sys/class/power_supply/*/capacity`` and ``status``, only when a battery
    device exists. No battery is reported as unavailable, not as 0%. A battery
    that exists but whose capacity cannot be read is reported as present with
    ``percent=None``: presence is never traded for a missing number. The status
    token stays inside the published vocabulary the compiled mapper already
    renders (``charging``/``discharging``, plus ``unknown`` when no honest
    token exists); the raw kernel status is preserved in ``detail`` so a
    ``Full`` or ``Not charging`` battery is explained instead of dropped.
``session``
    ``$XDG_SESSION_TYPE``, ``$XDG_CURRENT_DESKTOP`` and ``$XDG_SEAT`` from a
    mapping the caller supplies, plus a lock fact only when the caller declares
    a lock signal file; no cheap lock signal exists in stdlib without spawning a
    process. The observed session type, the seat and the lock state are three
    separate fields: an X11 session can never be labelled ``tty``, and a type
    the environment did not supply is the explicit token ``unspecified``, never
    an empty string a later consumer could mistake for a text console.

Every row is total. For each source the module defines an output for present,
absent, unreadable, unrecognised and truncated content; none of those outputs
is an empty string and none is a fabricated negative fact. Reads are bounded by
*bytes actually read* (one byte past the cap proves truncation). A bound is
never taken from ``st_size``: on ``/proc`` and ``/sys`` the reported size is a
page (4096) regardless of the few bytes the attribute returns, so a stat-size
bound rejects every healthy attribute as ``file-too-large``. ``_read`` stats
only to prove the target is a regular file.

Each reading is either ``available`` with a frozen value object, or
``unavailable`` with a closed-vocabulary reason token (at most 24 ASCII
characters, drawn from :data:`REASONS`). Secondary gaps (for example a missing
default sink while cards exist) are bounded note tokens on an available
reading.

What this module does NOT do:

- It does not change anything: no write, rename, unlink, chmod, mkdir, mount,
  sysctl, D-Bus call, ioctl or device control. Every file is opened read-only
  with ``O_NOFOLLOW`` on the final component and a per-read byte cap.
- It does not launch a process, use a shell, open a socket, poll, sleep, cache,
  start a thread or read the clock. There is no timer and no loop; one call
  performs one bounded pass. :func:`read_document` may *ask* the optional
  ``rust_status_adapter`` module once per read; that adapter owns the process
  launch, and this module never builds a command line or runs one per field.
- It reads no environment variable by itself. ``environ`` is an explicit
  argument, so a caller wires ``os.environ`` deliberately and a test can
  supply a fixed mapping.
- It does not read or return credentials, keys, SSIDs, MAC addresses, IP
  addresses, process lists, user names or file contents beyond the declared
  paths.
- It does not decide what the UI shows, grant a control action, or claim
  NetworkManager/PulseAudio/UPower/Plasma acceptance. A caller maps available
  values onto the existing quick-controls vocabulary; unavailable domains keep
  their existing fail-closed disclosure.

Paths are injection points: :class:`HostPaths` defaults to the Linux locations
and a test supplies a fixture tree. A path is accepted only when it is
absolute, free of ``..``/``.``/empty components, control characters and
overlong byte length; a hostile shape raises :class:`HostStatusError` before
any file is opened.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import importlib
import json
import os
import re
import stat
from types import MappingProxyType
from typing import Optional

from canopy_features.system.quick_controls_state import DOMAINS as STATE_DOMAINS

__all__ = [
    "ADAPTER_ABSENT",
    "ADAPTER_ERROR",
    "ATTEMPTS_PER_READ",
    "AVAILABLE",
    "BINARY_TIMEOUT",
    "DEFAULT_PATHS",
    "DOMAINS",
    "DOMAIN_MISSING",
    "FACT_KEYS",
    "MAX_JSON_BYTES",
    "MAX_RUST_TIMEOUT_SECONDS",
    "REASONS",
    "RUST_TIMEOUT_SECONDS",
    "SCHEMA",
    "SCHEMA_V1",
    "SCHEMA_V2",
    "SOURCE_PROVIDER",
    "SOURCE_RUST",
    "UNAVAILABLE",
    "AudioValue",
    "DomainReading",
    "HostPaths",
    "HostStatus",
    "HostStatusDocument",
    "HostStatusError",
    "NetworkValue",
    "PowerValue",
    "Query",
    "SessionValue",
    "probe",
    "read_document",
]

SCHEMA = "canopy.quick-controls.host-status.v1"
AVAILABLE = "available"
UNAVAILABLE = "unavailable"

# The four tokens are the existing quick-controls vocabulary; a drift fails at
# import instead of quietly inventing a fifth row or renaming a domain.
DOMAINS = ("network", "audio", "power", "session")
if DOMAINS != STATE_DOMAINS:  # pragma: no cover - guard, not a branch
    raise RuntimeError("quick-controls domain vocabulary changed")

# Closed reason vocabulary. Every unavailable reading and every secondary note
# must be one of these tokens, so no file content, path or environment value
# can leak into a reason string.
REASONS = frozenset({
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
    # A supplied session value longer than its byte cap: a truncated value is
    # never silently cut down and presented as the real token.
    "value-too-long",
})
MAX_REASON_BYTES = 24
MAX_NOTES = 4

# Every read has an absolute cap; a growing file cannot exceed it because the
# read loop asks for at most one byte past the cap.
MAX_PATH_BYTES = 4096
MAX_ROUTE_BYTES = 8192
MAX_CARDS_BYTES = 4096
MAX_OPERSTATE_BYTES = 32
MAX_TYPE_BYTES = 32
MAX_CAPACITY_BYTES = 16
MAX_STATUS_BYTES = 32
MAX_SINK_BYTES = 256
MAX_LOCK_BYTES = 32
MAX_ENV_BYTES = 64
MAX_DIR_ENTRIES = 64
MAX_NET_INTERFACES = 32
MAX_POWER_DEVICES = 8
MAX_JSON_BYTES = 8192

NETWORK_SIGNALS = frozenset({"route", "operstate"})
# Published power vocabulary, exactly the tokens the compiled mapper and QML
# understand: ``labelFor("charging")``/"Charging", ``labelFor("discharging")``/
# "On battery", and ``unknown`` (rendered as "Battery present · N%" when a
# percentage exists). ``full`` and ``not-charging`` are deliberately absent:
# main.cpp recognises neither, so emitting them makes QML reject the whole view
# and the row loses its detail. Raw kernel statuses that have no token are
# decided in :func:`_battery_status` and preserved in ``PowerValue.detail``.
POWER_STATUSES = frozenset({"charging", "discharging", "unknown"})
SESSION_TYPES = frozenset({"x11", "wayland", "tty", "mir", "unspecified"})
LOCK_TOKENS = MappingProxyType({"locked": True, "unlocked": False})

# ---------------------------------------------------------------------------
# Source precedence. The Rust binary's v2 document outranks this provider's v1
# read wholesale: one document, one source token, no field-level merge.
# ---------------------------------------------------------------------------
SCHEMA_V1 = SCHEMA
SCHEMA_V2 = "canopy.quick-controls.host-status.v2"
SOURCE_PROVIDER = "host-status-provider"
SOURCE_RUST = "canopy-status"

# The attempt is bounded once per read. Low seconds, no retry: a slow or absent
# binary costs one bounded wait, never a per-domain or per-field launch.
RUST_TIMEOUT_SECONDS = 3.0
MAX_RUST_TIMEOUT_SECONDS = 5.0
ATTEMPTS_PER_READ = 1

# Adapter outcomes that are not one of the adapter's own named codes. A missing
# adapter module is not a binary failure: it means this tree has no Rust lane
# wired yet, and the v1 read answers exactly as it does today.
ADAPTER_ABSENT = "adapter-absent"
ADAPTER_ERROR = "adapter-error"
ADAPTER_MODULE = "canopy_features.quick_controls.rust_status_adapter"
BINARY_TIMEOUT = "binary-timeout"

# v1 has no `state` field; the closed reason token decides the state so a
# caller reading either source sees the same vocabulary.
V1_STATE_BY_REASON = MappingProxyType({
    "file-absent": "absent",
    "file-unreadable": "unreadable",
    "file-too-large": "truncated",
    "malformed-content": "unrecognised",
    "not-regular-file": "unreadable",
    "out-of-range": "unrecognised",
    "no-audio-cards": "absent",
    "no-battery": "absent",
    "no-default-sink": "unreadable",
    "no-lock-signal": "unreadable",
    "session-unset": "absent",
})
V2_STATES = frozenset({"present", "absent", "unreadable", "unrecognised",
                       "truncated"})
# A v2 document that lacks a domain (or carries an unreadable one) leaves that
# domain unavailable; it is never filled from the v1 read.
DOMAIN_MISSING = "missing-domain"

# The factual keys each entry always carries. A key is present with `None` when
# the winning source has no fact, so a caller never guesses from an absent key.
FACT_KEYS = MappingProxyType({
    "network": ("connected", "interface", "signal"),
    "audio": ("card_index", "card_name", "default_sink"),
    "power": ("percent", "status", "device", "detail"),
    "session": ("session_type", "seat", "desktop", "locked"),
})

_INTERFACE = re.compile(r"[A-Za-z0-9_.:-]{1,15}\Z")
_DEVICE = re.compile(r"[A-Za-z0-9_.:-]{1,32}\Z")
_SINK = re.compile(r"[A-Za-z0-9_.:-]{1,96}\Z")
_DESKTOP = re.compile(r"[A-Za-z0-9_.-]{1,32}\Z")
_SEAT = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
_CARD = re.compile(r"^\s*([0-9]{1,3})\s+\[([^\[\]]{1,64})\]\s*:")
_HEX32 = re.compile(r"[0-9A-Fa-f]{8}\Z")
_SIGNED_DIGITS = re.compile(r"-?[0-9]{1,3}\Z")


class HostStatusError(ValueError):
    """Invalid path, environment container or reading construction."""


class _Reason(Exception):
    """Internal control flow: this domain cannot answer, with a reason token."""

    __slots__ = ("reason",)

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _check_reason(value):
    if type(value) is not str or value not in REASONS:
        raise HostStatusError("unbounded reason token")
    if len(value.encode("ascii", "strict")) > MAX_REASON_BYTES:
        raise HostStatusError("reason token exceeds its byte bound")
    return value


def _printable(value, limit, what):
    """Accept a bounded printable-ASCII token or raise ``HostStatusError``."""
    if type(value) is not str:
        raise HostStatusError(what + " must be a string")
    try:
        size = len(value.encode("utf-8", "strict"))
    except UnicodeError:
        raise HostStatusError(what + " has an invalid encoding") from None
    if not 1 <= size <= limit:
        raise HostStatusError(what + " exceeds its byte bound")
    if any(ord(char) < 0x20 or ord(char) > 0x7e for char in value):
        raise HostStatusError(what + " contains a non-printable character")
    return value


@dataclass(frozen=True)
class NetworkValue:
    """Connectivity fact plus the interface that carries it."""

    connected: bool
    interface: str
    signal: str

    def __post_init__(self):
        if type(self.connected) is not bool:
            raise HostStatusError("network.connected must be an exact bool")
        if type(self.signal) is not str or self.signal not in NETWORK_SIGNALS:
            raise HostStatusError("network.signal is not a known signal")
        if self.connected:
            if type(self.interface) is not str or not _INTERFACE.fullmatch(
                    self.interface):
                raise HostStatusError("network.interface is not a valid name")
        elif self.interface != "":
            raise HostStatusError("a disconnected host carries no interface")

    def to_dict(self):
        return MappingProxyType({
            "connected": self.connected,
            "interface": self.interface,
            "signal": self.signal,
        })


@dataclass(frozen=True)
class AudioValue:
    """First readable ALSA card and an optional default sink name."""

    card_index: int
    card_name: str
    default_sink: Optional[str] = None

    def __post_init__(self):
        if type(self.card_index) is not int or not 0 <= self.card_index <= 255:
            raise HostStatusError("audio.card_index must be an int in 0..255")
        _printable(self.card_name, 64, "audio.card_name")
        if self.default_sink is not None:
            if type(self.default_sink) is not str or not _SINK.fullmatch(
                    self.default_sink):
                raise HostStatusError("audio.default_sink is not a valid name")

    def to_dict(self):
        return MappingProxyType({
            "card_index": self.card_index,
            "card_name": self.card_name,
            "default_sink": self.default_sink,
        })


@dataclass(frozen=True)
class PowerValue:
    """Battery charge fact; ``status`` uses the published token vocabulary.

    ``detail`` preserves the raw kernel status (for example ``Full`` or
    ``Not charging``) when that state has no published token, so the caller can
    explain the reading without a new wire token. It is ``None`` when the
    kernel said nothing usable.
    """

    percent: Optional[int]
    status: str
    device: str
    detail: Optional[str] = None

    def __post_init__(self):
        if self.percent is not None and (
                type(self.percent) is not int or not 0 <= self.percent <= 100):
            raise HostStatusError("power.percent must be an int in 0..100 or None")
        if type(self.status) is not str or self.status not in POWER_STATUSES:
            raise HostStatusError("power.status is not a known status")
        if type(self.device) is not str or not _DEVICE.fullmatch(self.device):
            raise HostStatusError("power.device is not a valid name")
        if self.detail is not None:
            _printable(self.detail, MAX_STATUS_BYTES, "power.detail")

    def to_dict(self):
        return MappingProxyType({
            "percent": self.percent,
            "status": self.status,
            "device": self.device,
            "detail": self.detail,
        })


@dataclass(frozen=True)
class SessionValue:
    """Observed session type, seat and lock state as three separate facts.

    ``session_type`` is the token the environment actually reported (or the
    explicit ``unspecified`` when it reported none). It is never empty, so a
    consumer with a ``tty`` fallback can never turn an X11 session into a text
    console. ``seat`` is the seat name (``""`` when the environment supplied
    none) and ``locked`` is only set from a declared lock signal, so no field
    is inferred from another.
    """

    session_type: str
    desktop: str
    seat: str = ""
    locked: Optional[bool] = None

    def __post_init__(self):
        if type(self.session_type) is not str or (
                self.session_type not in SESSION_TYPES):
            raise HostStatusError("session.session_type is not a known type")
        if self.desktop:
            if type(self.desktop) is not str or not _DESKTOP.fullmatch(
                    self.desktop):
                raise HostStatusError("session.desktop is not a valid token")
        if self.seat:
            if type(self.seat) is not str or not _SEAT.fullmatch(self.seat):
                raise HostStatusError("session.seat is not a valid token")
        if self.locked is not None and type(self.locked) is not bool:
            raise HostStatusError("session.locked must be a bool or None")

    def to_dict(self):
        return MappingProxyType({
            "session_type": self.session_type,
            "desktop": self.desktop,
            "seat": self.seat,
            "locked": self.locked,
        })


_VALUE_TYPES = MappingProxyType({
    "network": NetworkValue,
    "audio": AudioValue,
    "power": PowerValue,
    "session": SessionValue,
})


@dataclass(frozen=True)
class DomainReading:
    """Exactly one of a frozen value object or a bounded reason token.

    ``notes`` carries secondary gaps on an available reading. It is a bounded,
    duplicate-free tuple of the same closed reason vocabulary, so a consumer can
    render "card present, no default sink" without parsing free text.
    """

    domain: str
    value: object = None
    reason: str = ""
    notes: tuple = ()

    def __post_init__(self):
        if type(self.domain) is not str or self.domain not in DOMAINS:
            raise HostStatusError("invalid reading domain")
        expected = _VALUE_TYPES[self.domain]
        if self.reason:
            _check_reason(self.reason)
            if self.value is not None:
                raise HostStatusError("an unavailable reading carries no value")
        else:
            if type(self.value) is not expected:
                raise HostStatusError("reading value has the wrong type")
        if type(self.notes) is not tuple or len(self.notes) > MAX_NOTES:
            raise HostStatusError("reading notes must be a bounded tuple")
        seen = set()
        for note in self.notes:
            _check_reason(note)
            if note in seen:
                raise HostStatusError("duplicate reading note")
            seen.add(note)

    @property
    def available(self) -> bool:
        return self.reason == ""

    def to_dict(self):
        return MappingProxyType({
            "domain": self.domain,
            "available": self.available,
            "value": None if self.value is None else dict(self.value.to_dict()),
            "reason": self.reason,
            "notes": list(self.notes),
        })


@dataclass(frozen=True)
class HostPaths:
    """Declared read-only inputs. Every field is a validated absolute path.

    ``default_sink`` and ``lock_signal`` are optional because neither has a
    single portable location; leaving them ``None`` reports a bounded note
    instead of guessing. Directories are listed (never written) and joined with
    validated device names only.
    """

    proc_route: str = "/proc/net/route"
    sys_class_net: str = "/sys/class/net"
    proc_asound_cards: str = "/proc/asound/cards"
    sys_power_supply: str = "/sys/class/power_supply"
    default_sink: Optional[str] = None
    lock_signal: Optional[str] = None

    def __post_init__(self):
        _check_path(self.proc_route, "proc_route")
        _check_path(self.sys_class_net, "sys_class_net")
        _check_path(self.proc_asound_cards, "proc_asound_cards")
        _check_path(self.sys_power_supply, "sys_power_supply")
        if self.default_sink is not None:
            _check_path(self.default_sink, "default_sink")
        if self.lock_signal is not None:
            _check_path(self.lock_signal, "lock_signal")


@dataclass(frozen=True)
class HostStatus:
    """Four independent readings; one domain never hides another."""

    network: DomainReading
    audio: DomainReading
    power: DomainReading
    session: DomainReading

    def __post_init__(self):
        for domain in DOMAINS:
            reading = getattr(self, domain)
            if type(reading) is not DomainReading or reading.domain != domain:
                raise HostStatusError("host status reading is out of place")

    def to_dict(self):
        return MappingProxyType({
            "schema": SCHEMA,
            "domains": MappingProxyType(
                {domain: dict(getattr(self, domain).to_dict())
                 for domain in DOMAINS}),
        })

    def to_json_bytes(self):
        """Deterministic compact ASCII JSON with an enforced byte cap."""
        payload = {
            "schema": SCHEMA,
            "domains": {domain: dict(getattr(self, domain).to_dict())
                        for domain in DOMAINS},
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True).encode("utf-8")
        if len(encoded) > MAX_JSON_BYTES:
            raise HostStatusError("host status exceeds its byte bound")
        return encoded


def _check_path(value, what):
    """Refuse a hostile path shape before any file is opened."""
    if type(value) is not str:
        raise HostStatusError(what + " must be a string")
    try:
        size = len(value.encode("utf-8", "strict"))
    except UnicodeError:
        raise HostStatusError(what + " has an invalid encoding") from None
    if not 1 <= size <= MAX_PATH_BYTES:
        raise HostStatusError(what + " exceeds its byte bound")
    if "\x00" in value or any(ord(char) < 0x20 or ord(char) == 0x7f
                              for char in value):
        raise HostStatusError(what + " contains a control character")
    if not (value.startswith("/") or os.path.isabs(value)):
        raise HostStatusError(what + " must be absolute")
    normalized = value.replace("\\", "/") if os.name == "nt" else value
    parts = normalized.split("/")
    head, rest = parts[0], parts[1:]
    if head != "":
        if not (os.name == "nt" and len(head) == 2 and head[1] == ":"
                and head[0].isalpha()):
            raise HostStatusError(what + " has an invalid root")
    for part in rest:
        if part in ("", ".", ".."):
            raise HostStatusError(what + " has an invalid component")
        if ":" in part:
            raise HostStatusError(what + " has an invalid component")
    return value


def _read(path, limit):
    """Read at most ``limit`` bytes from a regular file, read-only.

    Returns ASCII text. Absence, a non-regular target, an oversized file and
    undecodable bytes are distinct bounded reasons. No descriptor survives this
    function and nothing is ever written.
    """
    _check_path(path, "read path")
    try:
        pre = os.stat(path)
    except FileNotFoundError:
        raise _Reason("file-absent") from None
    except OSError:
        raise _Reason("file-unreadable") from None
    if not stat.S_ISREG(pre.st_mode):
        raise _Reason("not-regular-file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(
        os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise _Reason("file-absent") from None
    except OSError:
        raise _Reason("file-unreadable") from None
    try:
        try:
            info = os.fstat(descriptor)
        except OSError:
            raise _Reason("file-unreadable") from None
        if not stat.S_ISREG(info.st_mode):
            raise _Reason("not-regular-file")
        # Deliberately never consult ``info.st_size``. A /proc or /sys
        # attribute reports one page (typically 4096) while returning a handful
        # of bytes, so a bound taken from the stat size rejects every healthy
        # attribute as file-too-large. The bound below counts bytes actually
        # read and asks for one byte past it to prove truncation.
        chunks = []
        total = 0
        while total <= limit:
            try:
                chunk = os.read(descriptor, limit + 1 - total)
            except OSError:
                raise _Reason("file-unreadable") from None
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limit:
                raise _Reason("file-too-large")
        data = b"".join(chunks)
    finally:
        os.close(descriptor)
    try:
        return data.decode("ascii", "strict")
    except UnicodeDecodeError:
        raise _Reason("malformed-content") from None


def _list_dir_limited(path, limit):
    """List at most ``limit + 1`` names and report whether the bound was hit.

    ``(names, truncated)``. A bounded, read-only scan: callers that can still
    answer from the entries they saw (the power probe) use ``truncated`` as a
    gap note instead of discarding the whole domain.
    """
    _check_path(path, "directory path")
    names = []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                names.append(entry.name)
                if len(names) > limit:
                    return names[:limit], True
    except FileNotFoundError:
        raise _Reason("file-absent") from None
    except NotADirectoryError:
        raise _Reason("file-unreadable") from None
    except OSError:
        raise _Reason("file-unreadable") from None
    return names, False


def _list_dir(path, limit):
    """List at most ``limit`` entry names; a bounded, read-only scan."""
    names, truncated = _list_dir_limited(path, limit)
    if truncated:
        raise _Reason("file-too-large")
    return names


def _default_route(text):
    """Return the default-route interface, or ``None`` for a parsed empty set.

    A file with no parseable data row at all is malformed, not "disconnected":
    an empty or hostile table must not be read as a negative fact.
    """
    default = None
    rows = 0
    for line in text.splitlines():
        fields = line.split()
        if len(fields) != 11:
            continue
        interface, destination, _gateway, flags, _ref, _use, _metric, mask = (
            fields[0], fields[1], fields[2], fields[3], fields[4], fields[5],
            fields[6], fields[7])
        if destination.lower() == "destination":
            continue
        if not _HEX32.fullmatch(destination) or not _HEX32.fullmatch(mask):
            continue
        rows += 1
        if destination != "00000000" or mask != "00000000":
            continue
        try:
            flag_bits = int(flags, 16)
        except ValueError:
            continue
        if not flag_bits & 0x1:
            continue
        if not _INTERFACE.fullmatch(interface):
            continue
        if default is None:
            default = interface
    if rows == 0:
        raise _Reason("malformed-content")
    return default


def _probe_network(paths):
    try:
        text = _read(paths.proc_route, MAX_ROUTE_BYTES)
    except _Reason as exc:
        if exc.reason in ("file-absent", "file-unreadable",
                          "not-regular-file"):
            return _network_from_operstate(paths)
        raise
    interface = _default_route(text)
    if interface is None:
        return DomainReading("network", NetworkValue(False, "", "route"))
    return DomainReading("network", NetworkValue(True, interface, "route"))


def _network_from_operstate(paths):
    names = _list_dir(paths.sys_class_net, MAX_DIR_ENTRIES)
    saw_down = False
    unrecognised = False
    failures = []
    for name in sorted(names)[:MAX_NET_INTERFACES]:
        if name == "lo" or not _INTERFACE.fullmatch(name):
            continue
        try:
            state = _read(os.path.join(paths.sys_class_net, name, "operstate"),
                          MAX_OPERSTATE_BYTES)
        except _Reason as exc:
            failures.append(exc.reason)
            continue
        token = state.strip().lower()
        if token == "up":
            return DomainReading("network",
                                 NetworkValue(True, name, "operstate"))
        if token == "down":
            saw_down = True
        else:
            # ``unknown``, ``dormant``, ``lowerlayerdown`` and vendor spellings
            # are not a negative connectivity fact; remember the gap instead of
            # reporting "Not connected" from bytes the module did not recognise.
            unrecognised = True
    if saw_down:
        notes = ("malformed-content",) if unrecognised else ()
        return DomainReading("network", NetworkValue(False, "", "operstate"),
                             notes=notes)
    if unrecognised:
        raise _Reason("malformed-content")
    if failures:
        # An unreadable or truncated operstate is not "no interface": carry
        # the first concrete failure so the row explains itself.
        raise _Reason(failures[0])
    raise _Reason("file-unreadable")


def _probe_audio(paths):
    try:
        text = _read(paths.proc_asound_cards, MAX_CARDS_BYTES)
    except _Reason as exc:
        if exc.reason == "file-absent":
            raise _Reason("no-audio-cards") from None
        raise
    stripped = text.strip()
    if not stripped or stripped.lower() == "--- no soundcards ---":
        # A present, empty list or the kernel's own no-cards marker is the
        # kernel's "no cards" answer, not an unreadable file.
        raise _Reason("no-audio-cards")
    card = None
    for line in text.splitlines():
        match = _CARD.match(line)
        if match is None:
            continue
        index = int(match.group(1))
        name = match.group(2).strip()
        if not 0 <= index <= 255 or not name or len(name) > 64:
            continue
        if any(ord(char) < 0x20 or ord(char) > 0x7e for char in name):
            continue
        card = (index, name)
        break
    if card is None:
        # Bytes were supplied but no card line was understood: that is an
        # unrecognised answer, not an absent sound card.
        raise _Reason("malformed-content")

    notes = []
    sink = None
    if paths.default_sink is None:
        notes.append("no-default-sink")
    else:
        try:
            raw = _read(paths.default_sink, MAX_SINK_BYTES)
        except _Reason as exc:
            notes.append("no-default-sink" if exc.reason == "file-absent"
                         else exc.reason)
        else:
            candidate = raw.strip()
            if _SINK.fullmatch(candidate):
                sink = candidate
            else:
                notes.append("malformed-content")
    return DomainReading("audio", AudioValue(card[0], card[1], sink),
                         notes=tuple(notes))


def _capacity_percent(raw):
    """Return ``(percent, note)`` from a capacity file body.

    A missing or hostile number never hides the battery: percent becomes
    ``None`` and the gap is reported with one bounded reason token.
    """
    if not raw or len(raw) > 4 or _SIGNED_DIGITS.fullmatch(raw) is None:
        return None, "malformed-content"
    value = int(raw)
    if not 0 <= value <= 100:
        return None, "out-of-range"
    return value, ""


def _battery_status(base):
    """Decide the kernel ``status`` value for a person; return (token, detail).

    ``token`` is always one of :data:`POWER_STATUSES`, the vocabulary the
    compiled mapper and QML already understand. ``detail`` keeps the raw kernel
    spelling when the state has no token, so nothing is dropped and no new
    token is invented here.
    """
    path = os.path.join(base, "status")
    if os.path.islink(path):
        return "unknown", None
    try:
        raw = _read(path, MAX_STATUS_BYTES)
    except _Reason:
        return "unknown", None
    raw = raw.strip()
    if not raw:
        # An empty status file says nothing; do not invent "Charging".
        return "unknown", None
    if any(ord(char) < 0x20 or ord(char) > 0x7e for char in raw):
        # Undecodable or control-bearing text cannot be shown truthfully.
        return "unknown", None
    normalized = " ".join(raw.lower().split())
    if normalized == "charging":
        # A user would understand "Charging · 87%".
        return "charging", raw
    if normalized == "discharging":
        # A user would understand "On battery · 87%".
        return "discharging", raw
    if normalized == "full":
        # Plugged in and topped off: it is neither charging nor on battery.
        # No published token exists, so keep the honest "unknown" and carry
        # "Full" in detail; the row reads "Battery present · 100%".
        return "unknown", raw
    if normalized == "not charging":
        # On mains but held below full (a charge threshold). "Charging" would
        # be false and "On battery" would be false; unknown + "Not charging".
        return "unknown", raw
    if normalized == "unknown":
        # The kernel itself declines to say; the published token is the same.
        return "unknown", raw
    # Any other kernel/firmware spelling: report that it was not understood
    # instead of guessing, and preserve the bounded raw value.
    return "unknown", raw


def _battery_reading(base, name):
    """Build the available reading for one confirmed battery device."""
    notes = []
    percent = None
    capacity = os.path.join(base, "capacity")
    if os.path.islink(capacity):
        notes.append("file-unreadable")
    else:
        try:
            raw_capacity = _read(capacity, MAX_CAPACITY_BYTES).strip()
        except _Reason as exc:
            notes.append(exc.reason)
        else:
            percent, note = _capacity_percent(raw_capacity)
            if note:
                notes.append(note)
    status, detail = _battery_status(base)
    return DomainReading("power", PowerValue(percent, status, name, detail),
                         notes=tuple(notes))


def _probe_power(paths):
    try:
        names, truncated = _list_dir_limited(paths.sys_power_supply,
                                             MAX_DIR_ENTRIES)
    except _Reason as exc:
        if exc.reason == "file-absent":
            raise _Reason("no-battery") from None
        raise
    candidates = [name for name in sorted(names)
                  if _DEVICE.fullmatch(name)]
    over_candidates = len(candidates) > MAX_POWER_DEVICES
    type_failure = None
    for name in candidates[:MAX_POWER_DEVICES]:
        base = os.path.join(paths.sys_power_supply, name)
        type_path = os.path.join(base, "type")
        # A symlinked device entry or type file can escape the declared tree;
        # it is not trusted as a battery at all.
        if os.path.islink(base) or os.path.islink(type_path):
            continue
        try:
            kind = _read(type_path, MAX_TYPE_BYTES).strip()
        except _Reason as exc:
            # An unreadable type does not prove the device is not a battery.
            # Remember the gap so the row cannot claim "no battery" instead of
            # naming the read that failed.
            if exc.reason != "file-absent" and type_failure is None:
                type_failure = exc.reason
            continue
        if kind.lower() != "battery":
            continue
        return _battery_reading(base, name)
    if truncated or over_candidates:
        # Entries exist beyond the bound, so "no battery" would be a guess.
        raise _Reason("file-too-large")
    if type_failure is not None:
        raise _Reason(type_failure)
    raise _Reason("no-battery")


def _env_value(environ, key):
    """One declared environment value as ``(value, reason)``.

    ``value`` is the verbatim string only when the variable is present and
    within :data:`MAX_ENV_BYTES`; otherwise it is ``None`` and ``reason`` names
    exactly why. ``(None, None)`` means the variable is absent. A value is
    never stripped, truncated, echoed or reinterpreted.
    """
    try:
        value = environ.get(key)
    except (KeyError, TypeError):
        return None, "malformed-content"
    if value is None:
        return None, None
    if type(value) is not str:
        return None, "malformed-content"
    try:
        size = len(value.encode("utf-8", "strict"))
    except UnicodeError:
        return None, "malformed-content"
    if value == "":
        return None, None
    if size > MAX_ENV_BYTES:
        return None, "value-too-long"
    return value, None


def _env_token(raw, limit):
    """A supplied environment value is used verbatim or not at all."""
    if any(ord(char) < 0x20 or ord(char) == 0x7f for char in raw):
        return None
    candidate = raw.strip()
    if not candidate or candidate != raw or len(candidate) > limit:
        return None
    return candidate


def _probe_session(paths, environ):
    notes = []

    raw_type, type_reason = _env_value(environ, "XDG_SESSION_TYPE")
    if type_reason is not None:
        notes.append(type_reason)
    session_type = ""
    if raw_type is not None:
        candidate = _env_token(raw_type, 16)
        if candidate is not None and candidate.lower() in SESSION_TYPES:
            session_type = candidate.lower()
        else:
            notes.append("malformed-content")

    raw_desktop, desktop_reason = _env_value(environ, "XDG_CURRENT_DESKTOP")
    if desktop_reason is not None:
        notes.append(desktop_reason)
    desktop = ""
    if raw_desktop is not None:
        candidate = _env_token(raw_desktop, 64)
        if candidate is not None:
            candidate = candidate.split(":")[0]
            if _DESKTOP.fullmatch(candidate):
                desktop = candidate
            else:
                notes.append("malformed-content")
        else:
            notes.append("malformed-content")

    raw_seat, seat_reason = _env_value(environ, "XDG_SEAT")
    if seat_reason is not None:
        notes.append(seat_reason)
    seat = ""
    if raw_seat is not None:
        candidate = _env_token(raw_seat, 64)
        if candidate is not None and _SEAT.fullmatch(candidate):
            seat = candidate
        else:
            notes.append("malformed-content")

    if (raw_type is None and raw_desktop is None and raw_seat is None):
        # Nothing at all was supplied; name the most specific failed value.
        raise _Reason(type_reason or desktop_reason or seat_reason
                      or "session-unset")

    # The token reported by the environment is the only source of the session
    # type. When it is absent or unrecognised the row says ``unspecified``:
    # an empty string would let a consumer's "tty" fallback relabel an X11
    # session, and guessing a type would be a fabricated fact.
    if not session_type:
        session_type = "unspecified"
    if raw_type is None and type_reason is None:
        notes.append("session-unset")

    locked = None
    if paths.lock_signal is None:
        notes.append("no-lock-signal")
    else:
        try:
            text = _read(paths.lock_signal, MAX_LOCK_BYTES)
        except _Reason as exc:
            notes.append("no-lock-signal" if exc.reason == "file-absent"
                         else exc.reason)
        else:
            token = text.strip().lower()
            if token in LOCK_TOKENS:
                locked = LOCK_TOKENS[token]
            else:
                notes.append("malformed-content")

    ordered = []
    for note in notes:
        if note not in ordered:
            ordered.append(note)
    return DomainReading(
        "session",
        SessionValue(session_type, desktop, seat, locked),
        notes=tuple(ordered[:MAX_NOTES]))


DEFAULT_PATHS = HostPaths()


def _guard(domain, probe, *args):
    try:
        reading = probe(*args)
    except _Reason as exc:
        return DomainReading(domain, reason=exc.reason)
    except OSError:
        return DomainReading(domain, reason="file-unreadable")
    if type(reading) is not DomainReading or reading.domain != domain:
        raise HostStatusError("host status provider returned a bad reading")
    return reading


def probe(*, environ=None, paths=None):
    """Read the four domains once and return one immutable snapshot.

    ``environ`` is an explicit mapping (typically ``os.environ``); it is not
    read from the process by default, so a caller owns that decision and a test
    is deterministic. ``paths`` is a :class:`HostPaths`; each domain is probed
    independently, so a missing or hostile file downgrades only that domain.
    No clock value is needed or produced: the caller stamps its own time.
    """
    if environ is None:
        environ = {}
    if not isinstance(environ, Mapping):
        raise HostStatusError("environment must be a mapping")
    resolved = DEFAULT_PATHS if paths is None else paths
    if type(resolved) is not HostPaths:
        raise HostStatusError("paths must be a HostPaths")
    return HostStatus(
        network=_guard("network", _probe_network, resolved),
        audio=_guard("audio", _probe_audio, resolved),
        power=_guard("power", _probe_power, resolved),
        session=_guard("session", _probe_session, resolved, environ),
    )


# ---------------------------------------------------------------------------
# One document, one source.
#
# Two producers exist for the same four domains. The Rust binary's v2 document
# outranks this provider's v1 read wholesale, so :func:`read_document` tries
# the optional adapter once, serves the v2 document when it answered, and
# falls back to the untouched :func:`probe` read. The document carries the
# winning source token; a domain the winner cannot answer stays unavailable and
# is never filled from the loser. The v1 fallback deliberately keeps every v1
# gap (no seat, empty-string sentinels), which is why the source is visible.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Query:
    """How one document was obtained: one bounded attempt, never a retry."""

    code: str
    attempts: int = ATTEMPTS_PER_READ
    timeout_seconds: float = RUST_TIMEOUT_SECONDS

    def __post_init__(self):
        if type(self.code) is not str or not self.code:
            raise HostStatusError("query code must be a bounded token")
        if self.attempts != ATTEMPTS_PER_READ:
            raise HostStatusError("a read performs exactly one attempt")
        if type(self.timeout_seconds) not in (int, float) or not (
                0 < self.timeout_seconds <= MAX_RUST_TIMEOUT_SECONDS):
            raise HostStatusError("query timeout must be in the low seconds")

    @property
    def fell_back(self) -> bool:
        return self.code != "ok"


@dataclass(frozen=True)
class HostStatusDocument:
    """One validated document from exactly one producer.

    ``source`` is the producer that answered (:data:`SOURCE_RUST` or
    :data:`SOURCE_PROVIDER`); ``query`` says why the v2 attempt did or did not
    win. Entries share one shape for both producers: ``state``, ``reason``,
    ``notes`` and the factual keys in :data:`FACT_KEYS` (``None`` when the
    winning source has no fact).
    """

    source: str
    schema: str
    query: Query
    domains: MappingProxyType

    def __post_init__(self):
        expected = {SOURCE_RUST: SCHEMA_V2, SOURCE_PROVIDER: SCHEMA_V1}
        if self.source not in expected:
            raise HostStatusError("document source is not a known producer")
        if self.schema != expected[self.source]:
            raise HostStatusError("document schema does not match its source")
        if type(self.query) is not Query:
            raise HostStatusError("document query must be a Query")
        if (type(self.domains) is not MappingProxyType
                or tuple(self.domains) != DOMAINS):
            raise HostStatusError(
                "document must carry exactly the four contract domains")
        for domain in DOMAINS:
            entry = self.domains[domain]
            if type(entry) is not MappingProxyType:
                raise HostStatusError("domain entry must be immutable")
            if set(entry) != frozenset(FACT_KEYS[domain]) | {
                    "state", "reason", "notes"}:
                raise HostStatusError("domain entry has an unexpected key set")
            if (type(entry["state"]) is not str
                    or entry["state"] not in V2_STATES):
                raise HostStatusError("domain entry has an unknown state")
            if type(entry["reason"]) is not str or not entry["reason"]:
                raise HostStatusError("domain entry has no reason token")
            if type(entry["notes"]) is not list:
                raise HostStatusError("domain entry notes must be a list")

    def entry(self, domain) -> Mapping:
        if domain not in DOMAINS:
            raise HostStatusError("unknown domain")
        return self.domains[domain]

    def fact(self, domain, key):
        if domain not in DOMAINS or key not in FACT_KEYS[domain]:
            raise HostStatusError("unknown domain fact")
        return self.domains[domain][key]

    def to_dict(self) -> Mapping:
        """One immutable snapshot; ``source`` names the producer."""
        return MappingProxyType({
            "source": self.source,
            "schema": self.schema,
            "query": MappingProxyType({
                "code": self.query.code,
                "attempts": self.query.attempts,
                "timeout_seconds": self.query.timeout_seconds,
                "fell_back": self.query.fell_back,
            }),
            "domains": MappingProxyType({
                domain: MappingProxyType(dict(self.domains[domain]))
                for domain in DOMAINS
            }),
        })


def _make_entry(domain, state, reason, notes, facts):
    entry = {"state": state, "reason": reason, "notes": list(notes)}
    for key in FACT_KEYS[domain]:
        entry[key] = None if facts is None else facts.get(key)
    return MappingProxyType(entry)


def _v1_entry(domain, reading):
    """v1 facts as-is. ``""`` sentinels are deliberately not repaired."""
    reason = reading.reason or "ok"
    if reading.available:
        state = "present"
        facts = dict(reading.value.to_dict())
    else:
        state = V1_STATE_BY_REASON.get(reason, "unreadable")
        facts = None
    return _make_entry(domain, state, reason, reading.notes, facts)


def _bounded_fact(value):
    """A v2 fact is bounded or the whole entry is refused; never coerced."""
    if value is None or type(value) is bool or type(value) is int:
        return True
    if type(value) is not str or not value:
        return False
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError:
        return False
    return len(encoded) <= 256 and all(
        0x20 <= byte <= 0x7E for byte in encoded)


def _v2_entry(domain, reading):
    """One v2 domain entry, or an unavailable entry when it is absent."""
    state = getattr(reading, "state", None)
    reason = getattr(reading, "reason", None)
    notes = getattr(reading, "notes", ())
    usable = (
        type(state) is str and state in V2_STATES
        and type(reason) is str and bool(reason)
        and type(notes) in (tuple, list) and len(notes) <= MAX_NOTES
        and all(type(note) is str and note for note in notes)
    )
    if not usable:
        return _make_entry(domain, "absent", DOMAIN_MISSING, (), None)
    facts = None
    if state == "present":
        facts = {key: getattr(reading, key, None) for key in FACT_KEYS[domain]}
        if not all(_bounded_fact(value) for value in facts.values()):
            return _make_entry(domain, "absent", DOMAIN_MISSING, (), None)
    return _make_entry(domain, state, reason, notes, facts)


def _rust_document(result, timeout):
    entries = {domain: _v2_entry(domain, getattr(result, domain, None))
               for domain in DOMAINS}
    return HostStatusDocument(
        source=SOURCE_RUST, schema=SCHEMA_V2,
        query=Query(code="ok", timeout_seconds=timeout),
        domains=MappingProxyType(entries),
    )


def _provider_document(status, code, timeout):
    entries = {domain: _v1_entry(domain, getattr(status, domain))
               for domain in DOMAINS}
    return HostStatusDocument(
        source=SOURCE_PROVIDER, schema=SCHEMA_V1,
        query=Query(code=code, timeout_seconds=timeout),
        domains=MappingProxyType(entries),
    )


def _rust_adapter_module():
    """The optional adapter module, or ``None`` when this tree has none.

    A trunk without the Rust lane simply has no module. Any other import
    failure is a broken adapter and is reported as ``adapter-error``.
    """
    try:
        return importlib.import_module(ADAPTER_MODULE)
    except ModuleNotFoundError as exc:
        if exc.name == ADAPTER_MODULE:
            return None
        raise


def _attempt_rust(module, timeout):
    """One bounded attempt. Returns ``(document, code)``; never raises."""
    loader = getattr(module, "load_status", None)
    if getattr(module, "SCHEMA", None) != SCHEMA_V2 or not callable(loader):
        return None, ADAPTER_ERROR
    try:
        result = loader(timeout=timeout)
    except Exception as exc:  # a broken adapter must not take the shell down
        if type(exc).__name__ == "TimeoutExpired":
            return None, BINARY_TIMEOUT
        return None, ADAPTER_ERROR
    if getattr(result, "available", False) is not True:
        code = getattr(result, "code", None)
        if type(code) is str and code:
            return None, code
        return None, ADAPTER_ERROR
    return result, "ok"


def read_document(*, environ=None, paths=None, adapter=None,
                  timeout=RUST_TIMEOUT_SECONDS):
    """Serve the v2 document when the Rust adapter answered, else v1.

    Exactly one adapter attempt and at most one v1 read happen per call; there
    is no retry, and the adapter is asked once for the whole document, never
    once per domain or per field. ``timeout`` bounds that single attempt to the
    low seconds. ``adapter`` is an injection point for tests and packagers;
    when
    it is omitted the optional ``rust_status_adapter`` module is used if the
    tree ships it.

    The returned :class:`HostStatusDocument` names its producer. A v2 winner is
    used whole: a domain the document cannot answer stays unavailable and is
    never filled from the v1 read. On fallback the v1 read runs untouched, so
    its known gaps remain visible next to ``source="host-status-provider"``.
    """
    if type(timeout) not in (int, float) or not (
            0 < timeout <= MAX_RUST_TIMEOUT_SECONDS):
        raise HostStatusError("adapter timeout must be in the low seconds")

    if adapter is not None:
        module, code = adapter, None
    else:
        try:
            module = _rust_adapter_module()
        except Exception:  # an unimportable adapter is not a broken shell
            module, code = None, ADAPTER_ERROR
        else:
            code = ADAPTER_ABSENT if module is None else None

    result = None
    if module is not None:
        result, code = _attempt_rust(module, timeout)
    if result is not None:
        return _rust_document(result, timeout)
    status = probe(environ=environ, paths=paths)
    return _provider_document(status, code, timeout)
