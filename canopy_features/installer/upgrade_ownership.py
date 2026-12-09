"""Offline ownership and version checks for a user-level Canopy upgrade.

Two questions decide whether an upgrade may run, and both are answered from
caller-declared facts:

* the installed copy is still owned by Canopy -- the caller passes the state
  its ownership marker reported plus the marker's recorded digest, and the
  digest it measured for the installed payload;
* the candidate is internally consistent and forward-moving -- the release
  manifest must carry the right schema, a numeric version and a SHA-256
  payload digest, and that digest must equal the digest the caller measured.

The module returns a frozen :class:`UpgradeDecision` or refuses with
:class:`UpgradeError`. It never treats a missing, foreign or unreadable marker
as permission, and it never accepts an equal or older version: a rollback is
refused rather than downgraded.

It does not read, hash or copy a file, resolve a path, run a subprocess,
inspect the package manager, escalate privilege, read a clock or use
randomness. A digest match proves integrity, not authenticity: this module has
no signature, trust root or key material, and it does not install anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Tuple

SCHEMA = 1
MAX_VERSION_PARTS = 6
MAX_COMPONENT = 2_147_483_647
MAX_MANIFEST_FIELDS = 8

VERSION = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,10}){0,5}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")

OWNED = "OWNED"
FOREIGN = "FOREIGN"
MODIFIED = "MODIFIED"
UNREADABLE = "UNREADABLE"
MARKER_STATES: Tuple[str, ...] = (OWNED, FOREIGN, MODIFIED, UNREADABLE)

MANIFEST_KEYS = frozenset({"schema", "version", "payload_sha256"})


class UpgradeError(ValueError):
    """Refused upgrade: bad manifest, ownership or version (fail closed)."""


def parse_version(text: object) -> Tuple[int, ...]:
    """Return a dotted numeric version as ints, or refuse it.

    Components are bounded so a hostile manifest cannot force huge integer
    work, and leading/trailing separators are refused rather than trimmed.
    """
    if type(text) is not str or not VERSION.fullmatch(text):
        raise UpgradeError("invalid version: " + repr(text))
    parts = tuple(int(part) for part in text.split("."))
    if len(parts) > MAX_VERSION_PARTS:
        raise UpgradeError("version has too many components")
    if any(part > MAX_COMPONENT for part in parts):
        raise UpgradeError("version component out of range")
    return parts


def format_version(parts: Tuple[int, ...]) -> str:
    """Render a parsed version back to its dotted text form."""
    return ".".join(str(part) for part in parts)


@dataclass(frozen=True)
class InstalledOwnership:
    """What the installed copy's ownership marker reported.

    ``recorded_sha256`` is the digest the marker claims; ``observed_sha256``
    is the digest the caller measured from the installed payload. They must be
    equal for the copy to count as owned, so editing the payload without the
    marker (or the reverse) is refused.
    """

    state: str
    recorded_sha256: str
    observed_sha256: str

    def __post_init__(self) -> None:
        if type(self.state) is not str or self.state not in MARKER_STATES:
            raise UpgradeError("unknown installed ownership state")
        for label, digest in (
            ("recorded_sha256", self.recorded_sha256),
            ("observed_sha256", self.observed_sha256),
        ):
            if type(digest) is not str or not DIGEST.fullmatch(digest):
                raise UpgradeError(label + " must be a lowercase SHA-256")

    @property
    def intact(self) -> bool:
        """True only when the marker says owned and both digests agree."""
        return (self.state == OWNED
                and self.recorded_sha256 == self.observed_sha256)


@dataclass(frozen=True)
class ReleaseManifest:
    """A candidate release manifest, reduced to the fields that matter."""

    version: str
    payload_sha256: str
    schema: int = SCHEMA

    def __post_init__(self) -> None:
        if type(self.schema) is not int or self.schema != SCHEMA:
            raise UpgradeError("unsupported candidate manifest schema")
        parse_version(self.version)
        if type(self.payload_sha256) is not str or not DIGEST.fullmatch(
                self.payload_sha256):
            raise UpgradeError("invalid candidate payload digest")

    @classmethod
    def from_mapping(cls, raw: object) -> "ReleaseManifest":
        """Build a manifest from a plain mapping, refusing unknown fields.

        Unknown or missing fields are refused rather than ignored, so a
        manifest for a different tool cannot be read as a Canopy release.
        """
        if not isinstance(raw, Mapping):
            raise UpgradeError("candidate manifest must be a mapping")
        if len(raw) > MAX_MANIFEST_FIELDS:
            raise UpgradeError("candidate manifest has too many fields")
        if set(raw) != MANIFEST_KEYS:
            raise UpgradeError("candidate manifest has unexpected fields")
        version = raw["version"]
        digest = raw["payload_sha256"]
        schema = raw["schema"]
        if type(version) is not str or type(digest) is not str:
            raise UpgradeError("candidate manifest fields must be strings")
        return cls(version, digest, schema)

    def as_mapping(self) -> Mapping:
        """Read-only view of the canonical manifest fields."""
        return MappingProxyType({
            "schema": self.schema,
            "version": self.version,
            "payload_sha256": self.payload_sha256,
        })


@dataclass(frozen=True)
class UpgradeDecision:
    """The only value an allowed upgrade returns: old and new version text."""

    old_version: str
    new_version: str

    def __post_init__(self) -> None:
        old = parse_version(self.old_version)
        new = parse_version(self.new_version)
        if new <= old:
            raise UpgradeError("an upgrade decision must move forward")

    @property
    def replaced(self) -> Tuple[Tuple[int, ...], Tuple[int, ...]]:
        """Parsed ``(old, new)`` versions for a caller that needs ordering."""
        return parse_version(self.old_version), parse_version(self.new_version)


def verify_installed(installed: object) -> InstalledOwnership:
    """Return ``installed`` unchanged when it is intact, else refuse."""
    if not isinstance(installed, InstalledOwnership):
        raise UpgradeError("installed ownership must be an InstalledOwnership")
    if installed.state != OWNED:
        # The states are not interchangeable: FOREIGN is someone else's copy,
        # MODIFIED is ours-but-edited and UNREADABLE is a marker that could not
        # be read. "not owned" would be false for the last two, so the sentence
        # names the reported state and the rule it breaks.
        raise UpgradeError(
            "old installation ownership state is %s; only an OWNED copy may be"
            " upgraded" % installed.state)
    if installed.recorded_sha256 != installed.observed_sha256:
        raise UpgradeError("old installation payload does not match its marker")
    return installed


def verify_candidate(manifest: object, payload_sha256: object) -> ReleaseManifest:
    """Return ``manifest`` when the measured payload digest matches it."""
    if not isinstance(manifest, ReleaseManifest):
        raise UpgradeError("candidate manifest must be a ReleaseManifest")
    if type(payload_sha256) is not str or not DIGEST.fullmatch(payload_sha256):
        raise UpgradeError("candidate payload digest must be a lowercase SHA-256")
    if payload_sha256 != manifest.payload_sha256:
        raise UpgradeError(
            "candidate payload does not match its release manifest")
    return manifest


def plan_upgrade(
    installed: object,
    installed_version: object,
    manifest: object,
    payload_sha256: object,
) -> UpgradeDecision:
    """Decide one upgrade, or refuse with :class:`UpgradeError`.

    All three gates are checked: the installed copy is owned and unmodified,
    the candidate payload matches its manifest, and the candidate version is
    strictly newer than the installed one. Nothing is written; the caller
    performs the install.
    """
    verify_installed(installed)
    old = parse_version(installed_version)
    candidate = verify_candidate(manifest, payload_sha256)
    new = parse_version(candidate.version)
    if new <= old:
        raise UpgradeError(
            "version rollback refused: " + format_version(old)
            + " -> " + format_version(new))
    return UpgradeDecision(format_version(old), format_version(new))
