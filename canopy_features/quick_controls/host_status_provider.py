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
    invented name. Volume is deliberately *not* part of this reading: no file
    in ``/proc/asound`` carries a mixer value, and ALSA's saved mixer state is
    root-owned and unbounded to parse, so a number here would be an invention.
    A non-privileged read of the default sink's volume needs a PulseAudio or
    PipeWire client (``libpulse``'s ``pa_context_get_sink_info_by_name`` on
    ``@DEFAULT_SINK@``, or the ``pactl get-sink-volume`` / ``wpctl get-volume``
    commands), i.e. a socket or a spawned process. A socket client (linking
    ``libpulse``, or speaking the native protocol to a Unix socket) stays out
    of scope: this module owns no event loop and no protocol decoder. The
    spawned client is in scope and lives in :class:`MixerClient`, a second
    entry point whose reading never touches the card fact above.
``volume``
    :func:`probe_volume` asks the running mixer for the default sink's volume
    and mute state and returns one :class:`AudioVolume`. It is deliberately a
    separate entry point and not a field of ``AudioValue``: the card is a
    kernel file and the volume is a live client, so merging them would let an
    absent, dead or silent mixer erase a card fact that is still true. The
    published states are ``muted`` and ``unmuted`` (both carrying a
    percentage) and the named failures ``no-mixer``, ``no-default-sink``,
    ``mixer-error``, ``mixer-timeout``, ``volume-too-large``,
    ``volume-unparsable``, ``volume-out-of-range`` and ``mute-unreadable``. A
    muted sink still reports its percentage, because ``Muted · Volume 42%`` is
    the sentence both panels already build; a failure reports no percentage,
    so a caller falls back to the card row instead of printing a number it
    cannot label.
``power``
    ``/sys/class/power_supply/*/capacity`` and ``status``, only when a battery
    device exists. No battery is reported as unavailable, not as 0%. A battery
    that exists but whose capacity cannot be read is reported as present with
    ``percent=None``: presence is never traded for a missing number. The status
    token is one of the five states the published vocabulary names
    (``charging``, ``discharging``, ``full``, ``not_charging``, ``unknown``);
    ``unknown`` means the kernel declined to say, never that it said something
    the product could not repeat. The raw kernel status is preserved in
    ``detail``.
``session``
    ``$XDG_SESSION_TYPE``, ``$XDG_CURRENT_DESKTOP`` and ``$XDG_SEAT`` from a
    mapping the caller supplies, plus remote/local scope from the presence of
    the SSH variables against ``DISPLAY``/``WAYLAND_DISPLAY`` (their values are
    never returned), plus a lock fact only when the caller declares a lock
    signal file; no cheap lock signal exists in stdlib without spawning a
    process. ``SESSION_ENV_KEYS`` is the complete set of eight variables this
    domain may read; nothing else is looked at. The observed session type, the
    seat, the scope and the lock state are four separate fields: an X11 session
    can never be labelled ``tty``, and a type the environment did not supply is
    the explicit token ``unspecified``, never an empty string a later consumer
    could mistake for a text console.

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

The mixer client is the only part of this module that spawns anything, and it
is bounded four ways: at most two argv launches per read (PulseAudio's own
client exposes volume and mute as separate subcommands, and a binary that is
not installed costs zero launches because its absence is cached), a hard
deadline per launch that kills the child, a byte cap on the captured output
that refuses rather than truncates an oversized answer, and ``shell=False``
with an argv vector, so no command string is ever parsed. It opens no socket,
needs no privilege, calls no D-Bus and retries nothing.

What this module does NOT do:

- It does not change anything: no write, rename, unlink, chmod, mkdir, mount,
  sysctl, D-Bus call, ioctl, device control or mixer write. Every file is
  opened read-only with ``O_NOFOLLOW`` on the final component and a per-read
  byte cap. The mixer client only ever asks a sink for a value.
- It spawns nothing for the four domains. The one exception is
  :class:`MixerClient` behind :func:`probe_volume`: at most two argv launches
  per read, no shell, a hard deadline, a captured-output cap, no retry loop and
  no background work. No socket, thread, sleep or privilege is involved.
  :func:`read_document` may *ask* the optional ``rust_status_adapter`` module
  once per read; that adapter owns the process launch, and this module never
  builds a command line or runs one per field.
- It reads no environment variable for the four domains. ``environ`` is an
  explicit argument, so a caller wires ``os.environ`` deliberately and a test
  can supply a fixed mapping. The one other read is the ``PATH`` that
  :func:`shutil.which` consults when a :class:`MixerClient` resolves
  ``pactl``/``wpctl``; the resolver is an injectable argument, so a test
  supplies a fixed answer instead.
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
import heapq
import json
import os
import re
import shutil
import stat
import subprocess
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
    "MAX_SESSION_VALUE_BYTES",
    "MAX_VOLUME_BYTES",
    "MAX_VOLUME_LAUNCHES",
    "REASONS",
    "RUST_TIMEOUT_SECONDS",
    "SCHEMA",
    "SCHEMA_V1",
    "SCHEMA_V2",
    "SESSION_ENV_KEYS",
    "SOURCE_PROVIDER",
    "SOURCE_RUST",
    "UNAVAILABLE",
    "VOLUME_STATES",
    "VOLUME_TIMEOUT_S",
    "AudioValue",
    "AudioVolume",
    "DomainReading",
    "HostPaths",
    "HostStatus",
    "HostStatusDocument",
    "HostStatusError",
    "MixerClient",
    "NetworkValue",
    "PowerValue",
    "Query",
    "SessionValue",
    "describe_session",
    "probe",
    "read_document",
    "probe_volume",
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
    # Session-domain gaps are named per failed value, never left blank: an
    # absent seat, an unprovable scope, a control character and a non-ASCII
    # value are distinct, bounded tokens.
    "seat-unset",
    "scope-unset",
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
MAX_POWER_SCAN_ENTRIES = 4096
MAX_NET_INTERFACES = 32
MAX_POWER_DEVICES = 8
MAX_JSON_BYTES = 8192

# Mixer bounds. Two launches is the floor a PulseAudio host can be read in: its
# client exposes the volume and the mute flag as separate subcommands. The cap
# is enforced in code, so a future change cannot quietly add a third.
MAX_VOLUME_BYTES = 4096
MAX_VOLUME_LAUNCHES = 2
MAX_VOLUME_ARGS = 8
MAX_VOLUME_CHANNELS = 32
VOLUME_TIMEOUT_S = 1.0
MAX_VOLUME_TIMEOUT_S = 5.0

# Every way the mixer reading can end, as a closed vocabulary. ``muted`` and
# ``unmuted`` are the only two states that carry a percentage; every other
# token names a distinct gap so the row can degrade by name instead of going
# silent. No client output, exit status or path can leak into a state token.
VOLUME_STATES = frozenset({
    "muted",
    "unmuted",
    "no-mixer",
    "no-default-sink",
    "mixer-error",
    "mixer-timeout",
    "volume-too-large",
    "volume-unparsable",
    "volume-out-of-range",
    "mute-unreadable",
})
VOLUME_AVAILABLE = frozenset({"muted", "unmuted"})
VOLUME_CLIENTS = ("pactl", "wpctl")

NETWORK_SIGNALS = frozenset({"route", "operstate"})
# Published power vocabulary: the five states the kernel can name, spelled the
# one way the contract spells them. ``full`` (plugged in, topped off) and
# ``not_charging`` (plugged in, held below full) are observations, not
# absences: collapsing them into ``unknown`` made the product say it did not
# know a fact the kernel was stating plainly. The raw kernel word stays in
# ``PowerValue.detail`` for the diagnostic line.
POWER_STATUSES = frozenset({"charging", "discharging", "full", "not_charging",
                            "unknown"})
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
    "session": ("session_type", "seat", "desktop", "remote", "locked", "detail"),
})

_INTERFACE = re.compile(r"[A-Za-z0-9_.:-]{1,15}\Z")
_DEVICE = re.compile(r"[A-Za-z0-9_.:-]{1,32}\Z")
_SINK = re.compile(r"[A-Za-z0-9_.:-]{1,96}\Z")
_DESKTOP = re.compile(r"[A-Za-z0-9_.-]{1,32}\Z")
_SEAT = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
_CARD = re.compile(r"^\s*([0-9]{1,3})\s+\[([^\[\]]{1,64})\]\s*:")
_HEX32 = re.compile(r"[0-9A-Fa-f]{8}\Z")
_SIGNED_DIGITS = re.compile(r"-?[0-9]{1,3}\Z")
# ``pactl get-sink-volume`` prints one channel list per sink, in the shape
# ``... 26214 /  40% / -23.88 dB``. Only the percentage between the slashes is
# read: the raw 0..65536 value and the dB figure are a second and third
# spelling of the same fact, and reading two of them invites a contradiction.
_PACTL_PERCENT = re.compile(r"/\s*([0-9]{1,4})\s*%")
_PACTL_MUTE = re.compile(r"^\s*Mute:\s*(yes|no)\s*$",
                         re.MULTILINE | re.IGNORECASE)
# ``wpctl get-volume`` prints ``Volume: 0.42`` and appends `` [MUTED]`` on a
# muted sink, so one launch answers both questions on a PipeWire host.
_WPCTL_VOLUME = re.compile(
    r"^Volume:\s*([0-9]{1,3}(?:\.[0-9]{1,9})?)\s*(?:\[MUTED\])?\s*$",
    re.MULTILINE | re.IGNORECASE)
# The two clients say "no such sink" in their own words; both mean the default
# sink is absent, which is a different row state from a broken mixer.
_NO_SINK = ("no such entity", "no such node", "no node found", "no such sink")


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
class AudioVolume:
    """One mixer reading: a named state, and a percentage only when it is one.

    ``state`` is drawn from :data:`VOLUME_STATES`. ``muted`` and ``unmuted`` are
    the two states that carry ``percent``; every other state names a gap and
    carries ``None``, because a percentage the caller cannot label is worse
    than no percentage at all (the panels prefix the number with the state
    label). ``client`` is the provenance of the answer: ``pactl`` or ``wpctl``,
    and the empty string only for ``no-mixer``, where no client was found.

    A muted sink keeps its percentage on purpose: the compiled sentence for a
    muted row is ``Muted · Volume 42%``, and dropping the number would make the
    mute state the only thing a muted host could report.
    """

    state: str
    percent: Optional[int] = None
    client: str = ""

    def __post_init__(self):
        if type(self.state) is not str or self.state not in VOLUME_STATES:
            raise HostStatusError("volume.state is not a known state")
        if type(self.client) is not str or self.client not in (
                "",) + VOLUME_CLIENTS:
            raise HostStatusError("volume.client is not a known client")
        if self.state in VOLUME_AVAILABLE:
            if type(self.percent) is not int or not 0 <= self.percent <= 100:
                raise HostStatusError(
                    "a muted or unmuted volume carries an int 0..100")
            if not self.client:
                raise HostStatusError(
                    "a reported volume must name the client that answered")
        else:
            if self.percent is not None:
                raise HostStatusError(
                    "an unreadable volume carries no percentage")
            if (self.state == "no-mixer") != (self.client == ""):
                raise HostStatusError(
                    "only no-mixer means no client was involved")

    @property
    def available(self) -> bool:
        """True only when the mixer reported a volume this row can label."""
        return self.state in VOLUME_AVAILABLE

    @property
    def muted(self) -> bool:
        return self.state == "muted"

    def to_dict(self):
        return MappingProxyType({
            "state": self.state,
            "percent": self.percent,
            "client": self.client,
        })


@dataclass(frozen=True)
class PowerValue:
    """Battery charge fact; ``status`` uses the published token vocabulary.

    ``detail`` keeps the raw kernel status (``Full``, ``Not charging``) next to
    the token, so a diagnostic can quote the kernel verbatim. It is ``None``
    when the kernel said nothing usable.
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
    """Observed session type, seat, scope and lock state as four facts.

    ``session_type`` is the token the environment actually reported (or the
    explicit ``unspecified`` when it reported none). It is never empty, so a
    consumer with a ``tty`` fallback can never turn an X11 session into a text
    console. ``seat`` is the seat name (``""`` when the environment supplied
    none) and ``locked`` is only set from a declared lock signal, so no field
    is inferred from another.

    ``remote`` is tri-state on purpose: ``True`` is remote over SSH, ``False``
    is local with a display, and ``None`` means neither source was supplied, so
    no claim is made. ``detail`` is the bounded, printable string a row can
    show beside the type token; it never carries an environment value that was
    rejected.
    """

    session_type: str
    desktop: str = ""
    seat: str = ""
    remote: Optional[bool] = None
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


def _list_power_candidates(path):
    """Select device names deterministically under a bounded directory scan.

    The previous probe sorted only the first ``MAX_DIR_ENTRIES`` names returned
    by ``scandir``. On Linux that made a battery invisible when a directory
    with more than 64 entries returned it after unrelated supplies. Keep the
    lexicographically smallest device names instead, so a `BAT0` cannot be
    hidden by filesystem order, while retaining a hard scan bound and bounded
    memory. A scan that hits the hard bound is reported as a gap, never as
    "no battery".
    """
    _check_path(path, "directory path")
    keep = MAX_POWER_DEVICES + 1
    largest = []
    scanned = 0
    gap = False
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                scanned += 1
                if scanned > MAX_POWER_SCAN_ENTRIES:
                    gap = True
                    break
                name = entry.name
                if not _DEVICE.fullmatch(name):
                    continue
                if len(largest) < keep:
                    heapq.heappush(largest, name)
                elif name < largest[0]:
                    heapq.heapreplace(largest, name)
    except FileNotFoundError:
        raise _Reason("file-absent") from None
    except NotADirectoryError:
        raise _Reason("file-unreadable") from None
    except OSError:
        raise _Reason("file-unreadable") from None
    candidates = sorted(largest)
    return candidates[:MAX_POWER_DEVICES], gap or len(largest) > MAX_POWER_DEVICES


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

    ``token`` is always one of :data:`POWER_STATUSES`. ``detail`` keeps the raw
    kernel spelling so a diagnostic can quote it. A word nobody has classified
    stays ``unknown`` and keeps its raw text: it is not guessed at.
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
        # "Fully charged" is the fact; "unknown" would be a refusal to repeat it.
        return "full", raw
    if normalized == "not charging":
        # On mains but held below full (a charge threshold). "Charging" would
        # be false and "On battery" would be false; the kernel named a third
        # state and the row says it.
        return "not_charging", raw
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
        candidates, over_candidates = _list_power_candidates(
            paths.sys_power_supply)
    except _Reason as exc:
        if exc.reason == "file-absent":
            raise _Reason("no-battery") from None
        raise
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
    if over_candidates:
        # Entries exist beyond the bound, so "no battery" would be a guess.
        raise _Reason("file-too-large")
    if type_failure is not None:
        raise _Reason(type_failure)
    raise _Reason("no-battery")


def _env_value(environ, key):
    """One declared environment value as ``(value, reason)``.

    ``value`` is the verbatim string only when the variable is present, ASCII,
    printable and within :data:`MAX_ENV_BYTES`; otherwise it is ``None`` and
    ``reason`` names exactly why. ``(None, None)`` means the variable is
    absent. A value is never stripped, truncated, echoed or reinterpreted.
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
    if any(not char.isprintable() for char in value):
        return None, "control-characters"
    try:
        value.encode("ascii", "strict")
    except UnicodeError:
        return None, "non-ascii"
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

    # Scope uses presence only; an SSH or display value is never returned.
    ssh_evidence = False
    display_evidence = False
    for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
        raw, reason = _env_value(environ, key)
        if reason is not None:
            notes.append(reason)
        elif raw is not None:
            ssh_evidence = True
    for key in ("DISPLAY", "WAYLAND_DISPLAY"):
        raw, reason = _env_value(environ, key)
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

    if (raw_type is None and raw_desktop is None and raw_seat is None
            and not ssh_evidence and not display_evidence):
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
        "session",
        SessionValue(session_type=session_type, desktop=desktop, seat=seat,
                     remote=remote, locked=locked),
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
    if type(value) is not SessionValue:
        raise HostStatusError("describe_session needs a session reading")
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


# --- the mixer reading ----------------------------------------------------
#
# The only part of this module that spawns a process. Everything it may do is
# bounded before a byte is read: an argv vector (never a command string), at
# most one launch per fact, a hard deadline, and a captured-output cap that
# refuses an oversized answer instead of parsing a prefix of it.


@dataclass(frozen=True)
class _Launch:
    """The bounded result of exactly one child process."""

    returncode: int
    output: bytes
    stderr: bytes
    timed_out: bool
    oversized: bool


def _launch(argv, *, timeout_s=VOLUME_TIMEOUT_S, max_bytes=MAX_VOLUME_BYTES):
    """Spawn one child from an argv vector and capture a bounded answer.

    ``shell`` is never used, so no argument is re-split, globbed, substituted
    or interpreted: a sink name containing ``;`` reaches the client as one
    argument. The deadline is enforced by ``communicate(timeout=...)`` and the
    child is killed when it expires; an answer larger than ``max_bytes`` is
    reported as ``oversized``, and its prefix is kept only so a caller can see
    that something arrived — no parser in this module reads it.
    """
    if type(argv) not in (tuple, list):
        raise HostStatusError("a launch takes an argv vector, not a command")
    if not 1 <= len(argv) <= MAX_VOLUME_ARGS:
        raise HostStatusError("launch argv length is out of bounds")
    for part in argv:
        if type(part) is not str or not 1 <= len(part) <= MAX_PATH_BYTES:
            raise HostStatusError("launch argument is not a bounded string")
        if any(ord(char) < 0x20 or ord(char) == 0x7f for char in part):
            raise HostStatusError("launch argument has a control character")
    if not _absolute(argv[0]):
        raise HostStatusError("launch program must be an absolute path")
    if (type(timeout_s) not in (int, float)
            or not 0 < timeout_s <= MAX_VOLUME_TIMEOUT_S):
        raise HostStatusError("launch deadline is out of bounds")
    if type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
        raise HostStatusError("launch byte cap is out of bounds")
    process = subprocess.Popen(
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        close_fds=True,
    )
    timed_out = False
    try:
        out, err = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        try:
            out, err = process.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:  # pragma: no cover - killed child
            out, err = b"", b""
    code = process.returncode
    if type(code) is not int:  # pragma: no cover - killed before it reaped
        code = -1
    return _Launch(
        returncode=code,
        output=out[:max_bytes],
        stderr=err[:max_bytes],
        timed_out=timed_out,
        oversized=len(out) > max_bytes or len(err) > max_bytes,
    )


def _which(name):
    """Resolve one client on ``PATH`` without spawning anything."""
    return shutil.which(name)


def _absolute(value):
    """True for a POSIX or Windows absolute path, whichever host this runs on.

    A fixture resolves ``/usr/bin/pactl`` on a Windows test runner, where
    ``os.path.isabs`` says no; the module accepts both spellings everywhere
    else (:func:`_check_path`), so the mixer does too.
    """
    return type(value) is str and (value.startswith("/") or os.path.isabs(value))


def _decode(payload):
    """ASCII view of captured bytes: the digits are ASCII, sink names may not be."""
    return payload.decode("ascii", "replace")


def _names_no_sink(launch):
    """True when the client's own words say the default sink does not exist."""
    text = (_decode(launch.output) + _decode(launch.stderr)).lower()
    return any(token in text for token in _NO_SINK)


def _pactl_volume(launch):
    """The highest channel percentage from ``get-sink-volume``, or a gap name.

    PulseAudio reports one percentage per channel. A sink row holds one number,
    so the loudest channel is reported: it is the number the user is turning
    down, and the quietest would describe a sink as silent while one channel is
    at 100%. A percentage above 100 is possible (over-amplification up to
    153%) and is *not* clamped: the published contract is 0..100, so the
    reading becomes ``volume-out-of-range`` rather than a plausible lie.
    """
    if launch.timed_out:
        return "mixer-timeout"
    if launch.oversized:
        return "volume-too-large"
    text = _decode(launch.output)
    if launch.returncode != 0:
        return "no-default-sink" if _names_no_sink(launch) else "mixer-error"
    if "volume:" not in text.lower():
        return "volume-unparsable"
    values = [int(match) for match in _PACTL_PERCENT.findall(text)]
    if not values or len(values) > MAX_VOLUME_CHANNELS:
        return "volume-unparsable"
    if max(values) > 100:
        return "volume-out-of-range"
    return max(values)


def _pactl_mute(launch):
    """``muted``/``unmuted`` from ``get-sink-mute``, or ``None`` when unreadable."""
    if launch.timed_out or launch.oversized or launch.returncode != 0:
        return None
    match = _PACTL_MUTE.search(_decode(launch.output))
    if match is None:
        return None
    return "muted" if match.group(1).lower() == "yes" else "unmuted"


def _mute_gap(launch):
    """Name the reason a mute answer could not be read, without inventing one."""
    if launch.timed_out:
        return "mixer-timeout"
    if launch.oversized:
        return "volume-too-large"
    if launch.returncode != 0:
        return "mixer-error"
    return "mute-unreadable"


def _wpctl_reading(launch):
    """``(percent, state)`` from ``wpctl get-volume``, or a gap name.

    WirePlumber prints a 0..1 level and appends ``[MUTED]`` on a muted sink, so
    one launch answers both questions: the percentage is rounded to the nearest
    whole percent (halves up) because the published contract is an integer.
    """
    if launch.timed_out:
        return "mixer-timeout"
    if launch.oversized:
        return "volume-too-large"
    text = _decode(launch.output)
    if launch.returncode != 0:
        return "no-default-sink" if _names_no_sink(launch) else "mixer-error"
    match = _WPCTL_VOLUME.search(text)
    if match is None:
        return "volume-unparsable"
    level = float(match.group(1))
    percent = int(level * 100.0 + 0.5)
    if percent > 100:
        return "volume-out-of-range"
    state = "muted" if "[muted]" in match.group(0).lower() else "unmuted"
    return percent, state


class MixerClient:
    """One bounded mixer reader: ``pactl`` first, then ``wpctl``.

    Why that order: ``pactl`` is PulseAudio's own client and the canonical
    answer on a PulseAudio host, where PipeWire's client need not be installed
    at all; ``wpctl`` is WirePlumber's client and is the answer on a PipeWire
    host whose PulseAudio compatibility layer is missing or broken. Both are
    ordinary unprivileged user processes talking to the session mixer over its
    own socket: neither needs root, a group, a D-Bus policy change, a udev rule
    or a credential. A host with neither binary is not an error -- it is the
    named ``no-mixer`` state -- and that absence is cached for the life of the
    client, so a refresh costs no lookup and no fork.

    The client caches only that absence. An answered reading is never cached:
    every :meth:`read` asks the mixer again, so a volume the user changed is
    visible on the next refresh. The failure vocabulary is closed
    (:data:`VOLUME_STATES`) and no client output, path or exit status is ever
    returned to a caller.
    """

    __slots__ = ("_resolver", "_launcher", "timeout_s", "max_bytes",
                 "_resolved", "_launches")

    def __init__(self, *, resolver=None, launcher=None,
                 timeout_s=VOLUME_TIMEOUT_S, max_bytes=MAX_VOLUME_BYTES):
        self._resolver = _which if resolver is None else resolver
        self._launcher = _launch if launcher is None else launcher
        if not callable(self._resolver) or not callable(self._launcher):
            raise HostStatusError("mixer resolver and launcher must be callable")
        if (type(timeout_s) not in (int, float)
                or not 0 < timeout_s <= MAX_VOLUME_TIMEOUT_S):
            raise HostStatusError("mixer deadline is out of bounds")
        if type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
            raise HostStatusError("mixer byte cap is out of bounds")
        self.timeout_s = float(timeout_s)
        self.max_bytes = max_bytes
        self._resolved = {}
        self._launches = 0

    @property
    def launches(self) -> int:
        """Child processes the most recent :meth:`read` started."""
        return self._launches

    def read(self):
        """Read the default sink once and return one total :class:`AudioVolume`."""
        self._launches = 0
        primary = None
        binary = self._binary("pactl")
        if binary is not None:
            primary = self._pactl(binary)
            if primary.available:
                return primary
        binary = self._binary("wpctl")
        if binary is not None:
            fallback = self._wpctl(binary)
            if fallback.available:
                return fallback
            if primary is None:
                # Nothing was tried before this client, so its gap is the row's
                # gap: a PipeWire host that cannot answer says so in its own
                # client's terms.
                return fallback
        if primary is not None:
            return primary
        return AudioVolume("no-mixer", None, "")

    def _binary(self, name):
        """Resolve a client once; a missing binary stays missing."""
        if name in self._resolved:
            return self._resolved[name]
        found = None
        try:
            candidate = self._resolver(name)
        except Exception:  # a resolver that fails means no usable binary
            candidate = None
        if (type(candidate) is str and candidate and _absolute(candidate)
                and "\x00" not in candidate):
            found = candidate
        self._resolved[name] = found
        return found

    def _run(self, argv):
        """Spend one launch from the budget and hand the argv to the launcher."""
        if self._launches >= MAX_VOLUME_LAUNCHES:
            raise HostStatusError("mixer reading exceeded its launch budget")
        self._launches += 1
        return self._launcher(tuple(argv), timeout_s=self.timeout_s,
                              max_bytes=self.max_bytes)

    def _pactl(self, binary):
        """Read a PulseAudio sink: volume first, mute only if volume parsed."""
        parsed = _pactl_volume(
            self._run((binary, "get-sink-volume", "@DEFAULT_SINK@")))
        if type(parsed) is str:
            return AudioVolume(parsed, None, "pactl")
        mute = self._run((binary, "get-sink-mute", "@DEFAULT_SINK@"))
        state = _pactl_mute(mute)
        if state is None:
            # The volume is real but cannot be labelled, and the panels prefix
            # a percentage with its state: withhold both rather than print a
            # number the row cannot explain.
            return AudioVolume(_mute_gap(mute), None, "pactl")
        return AudioVolume(state, parsed, "pactl")

    def _wpctl(self, binary):
        """Read a PipeWire sink: one launch returns level and mute together."""
        parsed = _wpctl_reading(
            self._run((binary, "get-volume", "@DEFAULT_AUDIO_SINK@")))
        if type(parsed) is str:
            return AudioVolume(parsed, None, "wpctl")
        percent, state = parsed
        return AudioVolume(state, percent, "wpctl")


def probe_volume(*, client=None):
    """Read the default sink's volume and mute state, or name why not.

    Returns one :class:`AudioVolume` for every outcome: no mixer, no default
    sink, a mixer that exits non-zero, times out, answers oversized, answers
    nothing usable, answers above 100%, a mute flag that cannot be read, or a
    valid muted/unmuted reading. This call never raises for any of them and
    never returns an empty string, because the volume is row detail and a mixer
    failure must not take the Sound row with it.

    ``client`` may be a long-lived :class:`MixerClient`, so a host without
    ``pactl``/``wpctl`` pays one PATH lookup for the life of the process
    instead of one per refresh; the default builds a throwaway client.
    """
    if client is None:
        client = MixerClient()
    if not isinstance(client, MixerClient):
        raise HostStatusError("client must be a MixerClient")
    return client.read()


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
