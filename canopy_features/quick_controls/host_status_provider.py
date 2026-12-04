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
    device exists. No battery is reported as unavailable, not as 0%.
``session``
    ``XDG_SESSION_TYPE``, ``XDG_CURRENT_DESKTOP`` and ``XDG_SEAT`` from a
    mapping the caller supplies, plus remote/local scope from the presence of
    the SSH variables against ``DISPLAY``/``WAYLAND_DISPLAY`` (their values are
    never returned) and a lock fact only when the caller declares a lock
    signal file. ``SESSION_ENV_KEYS`` is the complete set of eight variables
    this domain may read; nothing else is looked at. No portable, non-privileged
    lock file exists, so ``lock_signal=None`` reports ``no-lock-signal`` and the
    sentence says the lock state is unknown instead of guessing.

Each reading is either ``available`` with a frozen value object, or
``unavailable`` with a closed-vocabulary reason token (at most 24 ASCII
characters, drawn from :data:`REASONS`). Secondary gaps (for example a missing
default sink while cards exist) are bounded note tokens on an available
reading.

What this module does NOT do:

- It does not change anything: no write, rename, unlink, chmod, mkdir, mount,
  sysctl, D-Bus call, ioctl or device control. Every file is opened read-only
  with ``O_NOFOLLOW`` on the final component and a per-read byte cap.
- It does not spawn a process, use a shell, open a socket, poll, sleep, cache,
  start a thread or read the clock. There is no timer and no loop; one call
  performs one bounded pass.
- It reads no environment variable by itself. ``environ`` is an explicit
  argument, so a caller wires ``os.environ`` deliberately and a test can
  supply a fixed mapping.
- It does not read or return credentials, keys, SSIDs, MAC addresses, IP
  addresses, process lists, user names or file contents beyond the declared
  paths. The session domain never scans ``/proc`` or ``/run`` and never reads
  another user's runtime directory: the only session file it may open is the
  caller-declared lock signal, and the only environment keys it may look up
  are :data:`SESSION_ENV_KEYS`.
- It does not guess a lock state. No portable, non-privileged lock file exists,
  so with ``lock_signal=None`` the answer is ``no-lock-signal`` and
  :func:`describe_session` says the lock state is unknown.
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
import json
import os
import re
import stat
from types import MappingProxyType
from typing import Optional

from canopy_features.system.quick_controls_state import DOMAINS as STATE_DOMAINS

__all__ = [
    "AVAILABLE",
    "DEFAULT_PATHS",
    "DOMAINS",
    "MAX_JSON_BYTES",
    "MAX_SESSION_VALUE_BYTES",
    "REASONS",
    "SCHEMA",
    "SESSION_ENV_KEYS",
    "UNAVAILABLE",
    "AudioValue",
    "DomainReading",
    "HostPaths",
    "HostStatus",
    "HostStatusError",
    "NetworkValue",
    "PowerValue",
    "SessionValue",
    "describe_session",
    "probe",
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
    # Session-domain gaps are named per failed value, never left blank: an
    # absent variable, an over-bound value, a control character and a
    # non-ASCII value are distinct, bounded tokens.
    "seat-unset",
    "scope-unset",
    "value-too-long",
    "control-characters",
    "non-ascii",
})
MAX_REASON_BYTES = 24
# A session reading has at most five sub-facts (type, desktop, seat, scope,
# lock); the cap still leaves room for every distinct note without dropping a
# named reason.
MAX_NOTES = 12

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
# Every session value read from the supplied environment is capped at 64 bytes,
# and exactly these eight variables are the only environment keys this module
# may look at. Nothing is read from another user's runtime directory.
MAX_SESSION_VALUE_BYTES = 64
MAX_ENV_BYTES = MAX_SESSION_VALUE_BYTES
SESSION_ENV_KEYS = (
    "XDG_SESSION_TYPE",
    "XDG_CURRENT_DESKTOP",
    "XDG_SEAT",
    "SSH_CONNECTION",
    "SSH_CLIENT",
    "SSH_TTY",
    "DISPLAY",
    "WAYLAND_DISPLAY",
)
if len(SESSION_ENV_KEYS) != 8 or len(set(SESSION_ENV_KEYS)) != 8:
    raise RuntimeError("session environment allowlist changed")  # pragma: no cover
MAX_DIR_ENTRIES = 64
MAX_NET_INTERFACES = 32
MAX_POWER_DEVICES = 8
MAX_JSON_BYTES = 8192

NETWORK_SIGNALS = frozenset({"route", "operstate"})
POWER_STATUSES = frozenset(
    {"charging", "discharging", "full", "not-charging", "unknown"})
SESSION_TYPES = frozenset({"x11", "wayland", "tty", "mir", "unspecified"})
LOCK_TOKENS = MappingProxyType({"locked": True, "unlocked": False})

_INTERFACE = re.compile(r"[A-Za-z0-9_.:-]{1,15}\Z")
_DEVICE = re.compile(r"[A-Za-z0-9_.:-]{1,32}\Z")
_SINK = re.compile(r"[A-Za-z0-9_.:-]{1,96}\Z")
_DESKTOP = re.compile(r"[A-Za-z0-9_.-]{1,32}\Z")
_SEAT = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
_CARD = re.compile(r"^\s*([0-9]{1,3})\s+\[([^\[\]]{1,64})\]\s*:")
_HEX32 = re.compile(r"[0-9A-Fa-f]{8}\Z")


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
    """Battery charge fact; ``status`` reuses the sysfs vocabulary."""

    percent: int
    status: str
    device: str

    def __post_init__(self):
        if type(self.percent) is not int or not 0 <= self.percent <= 100:
            raise HostStatusError("power.percent must be an int in 0..100")
        if type(self.status) is not str or self.status not in POWER_STATUSES:
            raise HostStatusError("power.status is not a known status")
        if type(self.device) is not str or not _DEVICE.fullmatch(self.device):
            raise HostStatusError("power.device is not a valid name")

    def to_dict(self):
        return MappingProxyType({
            "percent": self.percent,
            "status": self.status,
            "device": self.device,
        })


@dataclass(frozen=True)
class SessionValue:
    """Session type, seat and scope; ``locked`` only with a declared signal.

    ``remote`` is tri-state on purpose: ``True`` is remote over SSH, ``False``
    is local with a display, and ``None`` means the bounded sources disagree
    with nothing, so no claim is made. ``detail`` is the bounded, printable
    string a row can show beside the type token; it never carries an
    environment value that was rejected.
    """

    session_type: str
    desktop: str = ""
    seat: str = ""
    remote: Optional[bool] = None
    locked: Optional[bool] = None

    def __post_init__(self):
        if type(self.session_type) is not str or (
                self.session_type and self.session_type not in SESSION_TYPES):
            raise HostStatusError("session.session_type is not a known type")
        if self.desktop:
            if type(self.desktop) is not str or not _DESKTOP.fullmatch(
                    self.desktop):
                raise HostStatusError("session.desktop is not a valid token")
        if self.seat:
            if type(self.seat) is not str or not _SEAT.fullmatch(self.seat):
                raise HostStatusError("session.seat is not a valid token")
        if self.remote is not None and type(self.remote) is not bool:
            raise HostStatusError("session.remote must be a bool or None")
        if self.locked is not None and type(self.locked) is not bool:
            raise HostStatusError("session.locked must be a bool or None")

    @property
    def detail(self):
        """Bounded printable-ASCII detail: seat, scope and lock state only."""
        if self.remote is True:
            scope = "remote"
        elif self.remote is False:
            scope = "local"
        else:
            scope = "unknown"
        if self.locked is True:
            lock = "locked"
        elif self.locked is False:
            lock = "unlocked"
        else:
            lock = "unknown"
        text = "%s, %s, %s" % (self.seat or "unknown", scope, lock)
        return text[:MAX_SESSION_VALUE_BYTES]

    def to_dict(self):
        return MappingProxyType({
            "session_type": self.session_type,
            "desktop": self.desktop,
            "seat": self.seat,
            "remote": self.remote,
            "locked": self.locked,
            "detail": self.detail,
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


def _list_dir(path, limit):
    """List at most ``limit`` entry names; a bounded, read-only scan."""
    _check_path(path, "directory path")
    names = []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                names.append(entry.name)
                if len(names) > limit:
                    raise _Reason("file-too-large")
    except FileNotFoundError:
        raise _Reason("file-absent") from None
    except NotADirectoryError:
        raise _Reason("file-unreadable") from None
    except _Reason:
        raise
    except OSError:
        raise _Reason("file-unreadable") from None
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
    interface_count = 0
    for name in sorted(names)[:MAX_NET_INTERFACES]:
        if name == "lo" or not _INTERFACE.fullmatch(name):
            continue
        try:
            state = _read(os.path.join(paths.sys_class_net, name, "operstate"),
                          MAX_OPERSTATE_BYTES)
        except _Reason:
            continue
        interface_count += 1
        if state.strip() == "up":
            return DomainReading("network",
                                 NetworkValue(True, name, "operstate"))
    if interface_count == 0:
        raise _Reason("file-unreadable")
    return DomainReading("network", NetworkValue(False, "", "operstate"))


def _probe_audio(paths):
    try:
        text = _read(paths.proc_asound_cards, MAX_CARDS_BYTES)
    except _Reason as exc:
        if exc.reason == "file-absent":
            raise _Reason("no-audio-cards") from None
        raise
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
        raise _Reason("no-audio-cards")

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


def _probe_power(paths):
    try:
        names = _list_dir(paths.sys_power_supply, MAX_DIR_ENTRIES)
    except _Reason as exc:
        if exc.reason == "file-absent":
            raise _Reason("no-battery") from None
        raise
    candidates = [name for name in sorted(names)
                  if _DEVICE.fullmatch(name)][:MAX_POWER_DEVICES]
    for name in candidates:
        base = os.path.join(paths.sys_power_supply, name)
        try:
            kind = _read(os.path.join(base, "type"), MAX_TYPE_BYTES).strip()
        except _Reason:
            continue
        if kind.lower() != "battery":
            continue
        raw = _read(os.path.join(base, "capacity"), MAX_CAPACITY_BYTES).strip()
        if not raw.isdigit() or len(raw) > 3:
            raise _Reason("malformed-content")
        percent = int(raw)
        if not 0 <= percent <= 100:
            raise _Reason("out-of-range")
        status = "unknown"
        try:
            candidate = _read(os.path.join(base, "status"),
                              MAX_STATUS_BYTES).strip().lower().replace(" ", "-")
        except _Reason:
            candidate = ""
        if candidate in POWER_STATUSES:
            status = candidate
        return DomainReading("power", PowerValue(percent, status, name))
    raise _Reason("no-battery")


def _env_field(environ, key):
    """One declared session variable as ``(value, reason)``.

    ``value`` is the verbatim string only when it is present, non-empty, ASCII,
    printable and within :data:`MAX_SESSION_VALUE_BYTES`; otherwise it is
    ``None`` and ``reason`` names exactly why. ``(None, None)`` means the
    variable is absent. A value is never stripped, echoed or reinterpreted.
    """
    try:
        raw = environ.get(key)
    except (KeyError, TypeError):
        return None, "malformed-content"
    if raw is None:
        return None, None
    if type(raw) is not str:
        return None, "malformed-content"
    try:
        size = len(raw.encode("utf-8", "strict"))
    except UnicodeError:
        return None, "malformed-content"
    if size > MAX_SESSION_VALUE_BYTES:
        return None, "value-too-long"
    if raw == "":
        return None, None
    if any(not char.isprintable() for char in raw):
        return None, "control-characters"
    try:
        raw.encode("ascii", "strict")
    except UnicodeError:
        return None, "non-ascii"
    return raw, None


def _probe_session(paths, environ):
    notes = []

    raw_type, type_reason = _env_field(environ, "XDG_SESSION_TYPE")
    if type_reason is not None:
        notes.append(type_reason)
    session_type = ""
    if raw_type is not None:
        candidate = raw_type.lower()
        if candidate in SESSION_TYPES:
            session_type = candidate
        else:
            notes.append("malformed-content")

    raw_desktop, reason = _env_field(environ, "XDG_CURRENT_DESKTOP")
    if reason is not None:
        notes.append(reason)
    desktop = ""
    if raw_desktop is not None:
        candidate = raw_desktop.split(":")[0]
        if _DESKTOP.fullmatch(candidate):
            desktop = candidate
        else:
            notes.append("malformed-content")

    raw_seat, seat_reason = _env_field(environ, "XDG_SEAT")
    if seat_reason is not None:
        notes.append(seat_reason)
    seat = ""
    if raw_seat is not None:
        if _SEAT.fullmatch(raw_seat):
            seat = raw_seat
        else:
            notes.append("malformed-content")

    # Scope uses presence only; an SSH or display value is never returned.
    ssh_evidence = False
    display_evidence = False
    for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
        raw, reason = _env_field(environ, key)
        if reason is not None:
            notes.append(reason)
        elif raw is not None:
            ssh_evidence = True
    for key in ("DISPLAY", "WAYLAND_DISPLAY"):
        raw, reason = _env_field(environ, key)
        if reason is not None:
            notes.append(reason)
        elif raw is not None:
            display_evidence = True
    if ssh_evidence:
        remote = True
    elif display_evidence:
        remote = False
    else:
        remote = None

    if not session_type and not desktop and not seat and remote is None:
        raise _Reason(notes[0] if notes else "session-unset")

    if raw_type is None and type_reason is None:
        notes.append("session-unset")
    if raw_seat is None and seat_reason is None:
        notes.append("seat-unset")
    if remote is None:
        notes.append("scope-unset")

    locked = None
    if paths.lock_signal is None:
        notes.append("no-lock-signal")
    else:
        try:
            text = _read(paths.lock_signal, MAX_LOCK_BYTES)
        except _Reason as exc:
            if exc.reason == "file-absent":
                notes.append("no-lock-signal")
            elif exc.reason == "file-too-large":
                notes.append("value-too-long")
            else:
                notes.append(exc.reason)
        else:
            token = text.strip()
            if any(not char.isprintable() for char in token):
                notes.append("control-characters")
            elif token.lower() in LOCK_TOKENS:
                locked = LOCK_TOKENS[token.lower()]
            else:
                notes.append("malformed-content")

    ordered = []
    for note in notes:
        if note not in ordered:
            ordered.append(note)
    return DomainReading(
        "session", SessionValue(session_type, desktop, seat, remote, locked),
        notes=tuple(ordered[:MAX_NOTES]))


_TYPE_LABELS = MappingProxyType({
    "": "Unknown session type",
    "x11": "X11",
    "wayland": "Wayland",
    "tty": "Text console",
    "mir": "Mir",
    "unspecified": "Unknown session type",
})

_REASON_SENTENCES = MappingProxyType({
    "session-unset": "Session unavailable — no session variable",
    "value-too-long":
        "Session unavailable — a session value is longer than 64 bytes",
    "control-characters":
        "Session unavailable — a session value contains control characters",
    "non-ascii": "Session unavailable — a session value is not ASCII",
    "malformed-content": "Session unavailable — malformed session value",
    "file-absent": "Session unavailable — session file absent",
    "file-unreadable": "Session unavailable — session file unreadable",
    "file-too-large":
        "Session unavailable — session file is larger than the bound",
    "not-regular-file":
        "Session unavailable — session path is not a regular file",
})


def describe_session(reading):
    """One exact, user-visible sentence for the session row.

    An available reading names the display server, seat, scope and lock state;
    an undetermined part says ``unknown`` rather than vanishing. An unavailable
    reading names its bounded reason in fixed prose, so no environment value or
    file content can reach the sentence.
    """
    if type(reading) is not DomainReading or reading.domain != "session":
        raise HostStatusError("describe_session needs a session reading")
    if not reading.available:
        return _REASON_SENTENCES.get(
            reading.reason,
            "Session unavailable — session state could not be determined")
    value = reading.value
    label = _TYPE_LABELS[value.session_type]
    seat = value.seat if value.seat else "an unknown seat"
    if value.remote is True:
        scope = "remote over SSH"
    elif value.remote is False:
        scope = "local"
    else:
        scope = "remote state unknown"
    if value.locked is True:
        lock = "locked"
    elif value.locked is False:
        lock = "unlocked"
    else:
        lock = "lock state unknown"
    return "%s on %s, %s, %s" % (label, seat, scope, lock)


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
