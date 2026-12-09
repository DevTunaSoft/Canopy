"""Pure, reversible decision engine for installing a Canopy Shell Pack.

This module is the trusted-loader *policy* half of ROADMAP milestone 4. It
parses and validates a declared manifest, then computes the four phases
``prepare -> apply -> verify -> rollback`` as immutable data. It deliberately
performs **no I/O**: no file is opened, created, hashed, chmodded or removed,
no QML is imported, and no shell, subprocess, clock, network socket or random
source is used. A caller reads the pack bytes and applies the returned
:class:`Operation` list.

Security boundary
-----------------
* Every refusal is a member of :class:`RefusalReason` plus one bounded,
  printable sentence (at most ``MAX_MESSAGE_CHARS`` characters).
* A manifest is schema-exact. Unknown fields are refused; unknown fields whose
  name claims a capability (``capabilities``, ``permissions``, ``exec``,
  ``hooks``, ...) get the distinct ``CAPABILITY_FIELD_CLAIM`` reason.
* Declared paths are relative, canonical, ASCII and contained by the pack
  root. ``..``, absolute paths, drive letters, backslashes and empty/``.``
  components are refused.
* Digests must be lowercase SHA-256 and must match the observed pack bytes.
* A QML file with any execute bit is refused unless the pack *declares*
  ``trust == "first-party"``.
* ``api_minimum`` above the host's declared maximum is refused.
* Verify fails closed on a missing, extra, altered, wrong-mode or symlinked
  installed entry. Rollback only removes paths the manifest owns and refuses
  to delete content that changed after installation.

The ``trust`` field is a *declaration*, not proof. Authenticating that
declaration (signature or equivalent provenance check) is the caller's job;
see ``README.md`` in this package for the full caller contract.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
import json
import re
from typing import Any, Dict, Optional, Sequence, Tuple, Union

__all__ = [
    "EntryFact",
    "EntryKind",
    "Manifest",
    "ManifestFile",
    "Operation",
    "OperationKind",
    "PhaseResult",
    "PreparedPack",
    "RefusalReason",
    "apply",
    "parse_manifest",
    "prepare",
    "rollback",
    "verify",
    "MAX_FILE_BYTES",
    "MAX_FILES",
    "MAX_INVENTORY_ENTRIES",
    "MAX_MANIFEST_BYTES",
    "MAX_MESSAGE_CHARS",
    "MAX_TOTAL_BYTES",
]


# ---------------------------------------------------------------------------
# Bounds
# ---------------------------------------------------------------------------

#: Largest accepted manifest document (UTF-8 bytes).
MAX_MANIFEST_BYTES = 65_536
#: Largest number of files a single pack may install.
MAX_FILES = 256
#: Largest accepted size for one installed file.
MAX_FILE_BYTES = 1_048_576
#: Largest accepted total installed size for one pack.
MAX_TOTAL_BYTES = 8_388_608
#: Largest accepted number of observed entries in one caller inventory.
MAX_INVENTORY_ENTRIES = 4_096
#: Every refusal sentence is truncated to this many characters.
MAX_MESSAGE_CHARS = 160


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------


class RefusalReason(str, Enum):
    """Closed set of reasons a phase can refuse a pack or a transition."""

    MANIFEST_TOO_LARGE = "MANIFEST_TOO_LARGE"
    MANIFEST_MALFORMED = "MANIFEST_MALFORMED"
    DUPLICATE_FIELD = "DUPLICATE_FIELD"
    MISSING_FIELD = "MISSING_FIELD"
    UNKNOWN_FIELD = "UNKNOWN_FIELD"
    CAPABILITY_FIELD_CLAIM = "CAPABILITY_FIELD_CLAIM"
    ID_INVALID = "ID_INVALID"
    VERSION_INVALID = "VERSION_INVALID"
    API_MINIMUM_INVALID = "API_MINIMUM_INVALID"
    TRUST_INVALID = "TRUST_INVALID"
    FILES_INVALID = "FILES_INVALID"
    FILE_ENTRY_INVALID = "FILE_ENTRY_INVALID"
    DUPLICATE_PATH = "DUPLICATE_PATH"
    PATH_ESCAPE = "PATH_ESCAPE"
    DIGEST_MISSING = "DIGEST_MISSING"
    DIGEST_INVALID = "DIGEST_INVALID"
    DIGEST_MISMATCH = "DIGEST_MISMATCH"
    MODE_INVALID = "MODE_INVALID"
    EXECUTABLE_QML_UNTRUSTED = "EXECUTABLE_QML_UNTRUSTED"
    API_TOO_NEW = "API_TOO_NEW"
    HOST_API_INVALID = "HOST_API_INVALID"
    ROOT_INVALID = "ROOT_INVALID"
    PACK_SYMLINK = "PACK_SYMLINK"
    PACK_ENTRY_NOT_REGULAR = "PACK_ENTRY_NOT_REGULAR"
    PACK_FILE_MISSING = "PACK_FILE_MISSING"
    PACK_FILE_TOO_LARGE = "PACK_FILE_TOO_LARGE"
    PACK_TOO_LARGE = "PACK_TOO_LARGE"
    INVENTORY_INVALID = "INVENTORY_INVALID"
    INSTALL_VERIFY_MISSING = "INSTALL_VERIFY_MISSING"
    INSTALL_VERIFY_EXTRA = "INSTALL_VERIFY_EXTRA"
    INSTALL_VERIFY_DIGEST = "INSTALL_VERIFY_DIGEST"
    INSTALL_VERIFY_MODE = "INSTALL_VERIFY_MODE"
    INSTALL_VERIFY_SYMLINK = "INSTALL_VERIFY_SYMLINK"
    INSTALL_VERIFY_KIND = "INSTALL_VERIFY_KIND"
    ROLLBACK_UNOWNED_PATH = "ROLLBACK_UNOWNED_PATH"
    ROLLBACK_MODIFIED_FILE = "ROLLBACK_MODIFIED_FILE"


class EntryKind(str, Enum):
    """Observed kind of one pack or installed-tree entry."""

    FILE = "file"
    DIRECTORY = "directory"
    SYMLINK = "symlink"
    OTHER = "other"


class OperationKind(str, Enum):
    """Closed set of filesystem operations a caller may execute."""

    CREATE_DIRECTORY = "CREATE_DIRECTORY"
    WRITE_FILE = "WRITE_FILE"
    REMOVE_FILE = "REMOVE_FILE"
    REMOVE_DIRECTORY = "REMOVE_DIRECTORY"


# ---------------------------------------------------------------------------
# Declared and observed values
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ManifestFile:
    """One file declared by the manifest."""

    path: str
    sha256: str
    mode: int


@dataclass(frozen=True)
class Manifest:
    """A fully validated, immutable manifest."""

    pack_id: str
    version: str
    api_minimum: int
    trust: str
    files: Tuple[ManifestFile, ...]

    @property
    def is_first_party(self) -> bool:
        return self.trust == "first-party"


@dataclass(frozen=True)
class EntryFact:
    """One caller-observed entry, relative to a pack or install root.

    ``sha256`` is required for regular files and ignored otherwise. ``mode``
    holds permission bits (a full ``stat`` mode is accepted; verification
    masks it to ``0o7777``).
    """

    path: str
    kind: EntryKind
    size: int = 0
    sha256: Optional[str] = None
    mode: Optional[int] = None


@dataclass(frozen=True)
class Operation:
    """One exact filesystem operation, as data. This module never runs it."""

    kind: OperationKind
    path: str
    source: Optional[str] = None
    sha256: Optional[str] = None
    mode: Optional[int] = None


@dataclass(frozen=True)
class PreparedPack:
    """Validated inputs bound to the roots the caller supplied."""

    manifest: Manifest
    pack_root: str
    install_root: str
    host_api_max: int


@dataclass(frozen=True)
class PhaseResult:
    """Outcome of one phase: a decision, never an I/O side effect."""

    ok: bool
    reason: Optional[RefusalReason] = None
    message: str = ""
    manifest: Optional[Manifest] = None
    prepared: Optional[PreparedPack] = None
    operations: Tuple[Operation, ...] = ()


# ---------------------------------------------------------------------------
# Small validation helpers
# ---------------------------------------------------------------------------

_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_VERSION = re.compile(
    r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\Z",
    re.ASCII,
)
_PACK_ID = re.compile(
    r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?){2,}\Z",
    re.ASCII,
)
_PATH_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}\Z", re.ASCII)
_MODE_TEXT = re.compile(r"0[0-7]{3}\Z", re.ASCII)
_DRIVE_ROOT = re.compile(r"[A-Za-z]:/\Z", re.ASCII)

_TOP_FIELDS = frozenset({"id", "version", "api_minimum", "trust", "files"})
_FILE_FIELDS = frozenset({"path", "sha256", "mode"})
_TRUST_VALUES = frozenset({"first-party", "third-party"})

# Field-name tokens that assert a capability, permission or execution path.
_CAPABILITY_TOKENS = frozenset({
    "capability", "capabilities", "permission", "permissions",
    "privilege", "privileges", "exec", "execute", "executable", "command",
    "commands", "cmd", "script", "scripts", "hook", "hooks", "process",
    "spawn", "shell", "network", "socket", "mount", "sandbox", "signature",
    "signing", "key", "secret", "password", "token", "env", "environment",
    "launch", "binary", "payload", "eval", "import", "module",
})
_KEY_SEPARATOR = re.compile(r"[^A-Za-z0-9]+")
_CAMEL_LOWER_UPPER = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_ACRONYM = re.compile(r"([A-Z])([A-Z][a-z])")


def _bounded(message: str) -> str:
    """Fold to one printable line and enforce the refusal length bound."""

    text = "".join(ch if ch.isprintable() else " " for ch in str(message))
    text = " ".join(text.split())
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[: MAX_MESSAGE_CHARS - 3].rstrip() + "..."
    return text


def _fail(reason: RefusalReason, message: str) -> PhaseResult:
    return PhaseResult(ok=False, reason=reason, message=_bounded(message))


def _ok(message: str = "", **kwargs: Any) -> PhaseResult:
    return PhaseResult(ok=True, message=_bounded(message), **kwargs)


def _normalise_key(key: str) -> str:
    folded = _CAMEL_LOWER_UPPER.sub(r"\1_\2", key)
    folded = _CAMEL_ACRONYM.sub(r"\1_\2", folded)
    return _KEY_SEPARATOR.sub("_", folded).strip("_").lower()


def _claims_capability(key: str) -> bool:
    return any(token in _CAPABILITY_TOKENS
               for token in _normalise_key(key).split("_") if token)


def _safe_relative_path(value: Any) -> bool:
    """Return True only for a canonical, relative, contained path."""

    if not isinstance(value, str) or not value or len(value) > 240:
        return False
    if any(not ("!" <= ch <= "~") for ch in value):
        return False
    if "\\" in value or ":" in value:
        return False
    if value.startswith("/") or value.endswith("/"):
        return False
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return all(_PATH_PART.fullmatch(part) for part in parts)


def _normalise_root(value: Any) -> Optional[str]:
    """Validate an absolute pack/install root and use forward slashes."""

    if not isinstance(value, str) or not value or len(value) > 4_096:
        return None
    if any(not ch.isprintable() for ch in value):
        return None
    text = value.replace("\\", "/")
    if text.startswith("//"):
        return None
    if not (text == "/" or text.startswith("/")
            or re.match(r"[A-Za-z]:/", text)):
        return None
    if _DRIVE_ROOT.fullmatch(text):
        return text
    if text == "/":
        return text
    if text.endswith("/"):
        text = text[:-1]
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts[1:]):
        return None
    return text


def _join(root: str, relative: str) -> str:
    return root + relative if root.endswith("/") else root + "/" + relative


def _normalise_entries(
    entries: Any,
) -> Tuple[Optional[Dict[str, EntryFact]], Optional[PhaseResult]]:
    """Validate a caller inventory without leaking built-in exceptions."""

    if isinstance(entries, (str, bytes, bytearray)) or not isinstance(
        entries, Iterable
    ):
        return None, _fail(
            RefusalReason.INVENTORY_INVALID,
            "inventory must be an iterable of EntryFact values",
        )
    facts: Dict[str, EntryFact] = {}
    count = 0
    try:
        for fact in entries:
            count += 1
            if count > MAX_INVENTORY_ENTRIES:
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory exceeds %d entries" % MAX_INVENTORY_ENTRIES,
                )
            if not isinstance(fact, EntryFact):
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory contains a non-EntryFact value",
                )
            if not _safe_relative_path(fact.path):
                return None, _fail(
                    RefusalReason.PATH_ESCAPE,
                    "inventory path is not a contained relative path",
                )
            if not isinstance(fact.kind, EntryKind):
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory entry kind is not an EntryKind",
                )
            if type(fact.size) is not int or fact.size < 0:
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory entry size is not a non-negative integer",
                )
            if fact.sha256 is not None and (
                not isinstance(fact.sha256, str)
                or not _DIGEST.fullmatch(fact.sha256)
            ):
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory digest is not lowercase SHA-256",
                )
            if fact.mode is not None and (
                type(fact.mode) is not int
                or fact.mode < 0
                or fact.mode > 0xFFFF
            ):
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory mode is not a permission-bit integer",
                )
            if fact.path in facts:
                return None, _fail(
                    RefusalReason.INVENTORY_INVALID,
                    "inventory repeats path %s" % fact.path,
                )
            facts[fact.path] = fact
    except TypeError:
        return None, _fail(
            RefusalReason.INVENTORY_INVALID,
            "inventory is not iterable",
        )
    return facts, None


def _prepared_failure(prepared: Any) -> Optional[PhaseResult]:
    """Re-validate a PreparedPack at every public phase boundary.

    Public dataclasses can be constructed by a caller. A forged or mutated
    prepared value must not bypass the trust policy, API gate or path rules.
    """

    if not isinstance(prepared, PreparedPack):
        return _fail(
            RefusalReason.INVENTORY_INVALID,
            "phase needs a PreparedPack",
        )
    manifest = prepared.manifest
    if not isinstance(manifest, Manifest):
        return _fail(
            RefusalReason.INVENTORY_INVALID,
            "prepared manifest is not a Manifest",
        )
    if (type(manifest.api_minimum) is not int
            or not 1 <= manifest.api_minimum <= 10_000):
        return _fail(
            RefusalReason.API_MINIMUM_INVALID,
            "prepared api_minimum is invalid",
        )
    if (not isinstance(manifest.trust, str)
            or manifest.trust not in _TRUST_VALUES):
        return _fail(
            RefusalReason.TRUST_INVALID,
            "prepared trust value is invalid",
        )
    if type(prepared.host_api_max) is not int or not 1 <= prepared.host_api_max <= 10_000:
        return _fail(
            RefusalReason.HOST_API_INVALID,
            "prepared host_api_max is invalid",
        )
    if manifest.api_minimum > prepared.host_api_max:
        return _fail(
            RefusalReason.API_TOO_NEW,
            "prepared pack needs API %d but host maximum is %d"
            % (manifest.api_minimum, prepared.host_api_max),
        )
    root = _normalise_root(prepared.pack_root)
    destination = _normalise_root(prepared.install_root)
    if root is None or destination is None:
        return _fail(
            RefusalReason.ROOT_INVALID,
            "prepared roots must be absolute clean paths",
        )
    if root != prepared.pack_root or destination != prepared.install_root:
        return _fail(
            RefusalReason.ROOT_INVALID,
            "prepared roots are not in normal form",
        )
    if (destination == root.rstrip("/")
            or destination.startswith(root.rstrip("/") + "/")):
        return _fail(
            RefusalReason.ROOT_INVALID,
            "install root must not be inside the pack root",
        )

    files = manifest.files
    if not isinstance(files, tuple) or not files or len(files) > MAX_FILES:
        return _fail(
            RefusalReason.FILES_INVALID,
            "prepared files must be a non-empty bounded tuple",
        )
    seen: set[str] = set()
    for declared in files:
        if not isinstance(declared, ManifestFile):
            return _fail(
                RefusalReason.FILE_ENTRY_INVALID,
                "prepared file entry has an invalid type",
            )
        if not _safe_relative_path(declared.path):
            return _fail(
                RefusalReason.PATH_ESCAPE,
                "prepared file path is not contained by the pack root",
            )
        if declared.path in seen:
            return _fail(
                RefusalReason.DUPLICATE_PATH,
                "prepared files repeat path %s" % declared.path,
            )
        seen.add(declared.path)
        if (not isinstance(declared.sha256, str)
                or not _DIGEST.fullmatch(declared.sha256)):
            return _fail(
                RefusalReason.DIGEST_INVALID,
                "prepared sha256 is not 64 lowercase hex characters",
            )
        if type(declared.mode) is not int or not 0 <= declared.mode <= 0o777:
            return _fail(
                RefusalReason.MODE_INVALID,
                "prepared mode is not a permission value",
            )
        if (declared.path.lower().endswith(".qml")
                and declared.mode & 0o111
                and not manifest.is_first_party):
            return _fail(
                RefusalReason.EXECUTABLE_QML_UNTRUSTED,
                "%s is executable QML in an untrusted pack" % declared.path,
            )
    return None


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------


class _DuplicateField(Exception):
    pass


class _BadConstant(Exception):
    pass


def _unique_object(pairs: Any) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateField(key)
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise _BadConstant(value)


def _decode_manifest(raw: Union[str, bytes, bytearray]) -> str:
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_MANIFEST_BYTES:
            raise _ManifestTooLarge
        try:
            return bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _ManifestMalformed from exc
    if isinstance(raw, str):
        try:
            encoded = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise _ManifestMalformed from exc
        if len(encoded) > MAX_MANIFEST_BYTES:
            raise _ManifestTooLarge
        return raw
    raise _ManifestMalformed


class _ManifestTooLarge(Exception):
    pass


class _ManifestMalformed(Exception):
    pass


def _parse_mode(value: Any) -> Optional[int]:
    if not isinstance(value, str) or not _MODE_TEXT.fullmatch(value):
        return None
    return int(value, 8)


def parse_manifest(raw: Union[str, bytes, bytearray]) -> PhaseResult:
    """Parse and schema-validate a manifest document.

    Structural validation only; ``api_minimum`` against a host and trust
    policy against observed bytes are applied by :func:`prepare`.
    """

    try:
        text = _decode_manifest(raw)
    except _ManifestTooLarge:
        return _fail(
            RefusalReason.MANIFEST_TOO_LARGE,
            "manifest exceeds %d bytes" % MAX_MANIFEST_BYTES,
        )
    except _ManifestMalformed:
        return _fail(
            RefusalReason.MANIFEST_MALFORMED,
            "manifest must be UTF-8 text or bytes",
        )
    try:
        document = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except _DuplicateField as exc:
        return _fail(
            RefusalReason.DUPLICATE_FIELD,
            "manifest repeats field %r" % str(exc),
        )
    except _BadConstant:
        return _fail(
            RefusalReason.MANIFEST_MALFORMED,
            "manifest contains a non-JSON numeric constant",
        )
    except (ValueError, UnicodeError, RecursionError):
        # ValueError also covers CPython's int-string digit limit.
        return _fail(
            RefusalReason.MANIFEST_MALFORMED,
            "manifest is not valid JSON",
        )
    if not isinstance(document, dict):
        return _fail(
            RefusalReason.MANIFEST_MALFORMED,
            "manifest must be one JSON object",
        )

    missing = sorted(_TOP_FIELDS - document.keys())
    if missing:
        return _fail(
            RefusalReason.MISSING_FIELD,
            "manifest is missing %s" % ", ".join(missing),
        )
    extra = sorted(key for key in document.keys() if key not in _TOP_FIELDS)
    claiming = [key for key in extra if _claims_capability(key)]
    if claiming:
        return _fail(
            RefusalReason.CAPABILITY_FIELD_CLAIM,
            "manifest field %r claims a capability" % claiming[0],
        )
    if extra:
        return _fail(
            RefusalReason.UNKNOWN_FIELD,
            "manifest has unknown field %r" % extra[0],
        )

    pack_id = document["id"]
    if (not isinstance(pack_id, str)
            or len(pack_id) > 128
            or not _PACK_ID.fullmatch(pack_id)):
        return _fail(
            RefusalReason.ID_INVALID,
            "id must be a lowercase reverse-DNS name",
        )

    version = document["version"]
    if (not isinstance(version, str)
            or len(version) > 32
            or not _VERSION.fullmatch(version)):
        return _fail(
            RefusalReason.VERSION_INVALID,
            "version must be numeric MAJOR.MINOR.PATCH",
        )

    api_minimum = document["api_minimum"]
    if type(api_minimum) is not int or not 1 <= api_minimum <= 10_000:
        return _fail(
            RefusalReason.API_MINIMUM_INVALID,
            "api_minimum must be an integer from 1 to 10000",
        )

    trust = document["trust"]
    if not isinstance(trust, str) or trust not in _TRUST_VALUES:
        return _fail(
            RefusalReason.TRUST_INVALID,
            "trust must be first-party or third-party",
        )

    declared = document["files"]
    if type(declared) is not list or not declared:
        return _fail(
            RefusalReason.FILES_INVALID,
            "files must be a non-empty JSON array",
        )
    if len(declared) > MAX_FILES:
        return _fail(
            RefusalReason.FILES_INVALID,
            "files exceeds %d entries" % MAX_FILES,
        )

    files: list[ManifestFile] = []
    seen: set[str] = set()
    for index, item in enumerate(declared):
        if not isinstance(item, dict):
            return _fail(
                RefusalReason.FILE_ENTRY_INVALID,
                "files[%d] must be one JSON object" % index,
            )
        missing = sorted(_FILE_FIELDS - item.keys())
        if missing:
            if "sha256" in missing:
                return _fail(
                    RefusalReason.DIGEST_MISSING,
                    "files[%d] has no sha256 digest" % index,
                )
            if "mode" in missing:
                return _fail(
                    RefusalReason.MODE_INVALID,
                    "files[%d] has no file mode" % index,
                )
            return _fail(
                RefusalReason.FILE_ENTRY_INVALID,
                "files[%d] is missing %s" % (index, ", ".join(missing)),
            )
        extra = sorted(key for key in item.keys() if key not in _FILE_FIELDS)
        claiming = [key for key in extra if _claims_capability(key)]
        if claiming:
            return _fail(
                RefusalReason.CAPABILITY_FIELD_CLAIM,
                "files[%d] field %r claims a capability" % (index, claiming[0]),
            )
        if extra:
            return _fail(
                RefusalReason.UNKNOWN_FIELD,
                "files[%d] has unknown field %r" % (index, extra[0]),
            )

        path = item["path"]
        if not _safe_relative_path(path):
            return _fail(
                RefusalReason.PATH_ESCAPE,
                "files[%d] path is not contained by the pack root" % index,
            )
        if path in seen:
            return _fail(
                RefusalReason.DUPLICATE_PATH,
                "files repeat path %s" % path,
            )
        seen.add(path)

        digest = item["sha256"]
        if digest is None:
            return _fail(
                RefusalReason.DIGEST_MISSING,
                "files[%d] has no sha256 digest" % index,
            )
        if (not isinstance(digest, str)
                or not _DIGEST.fullmatch(digest)):
            return _fail(
                RefusalReason.DIGEST_INVALID,
                "files[%d] sha256 is not 64 lowercase hex characters" % index,
            )

        mode = _parse_mode(item["mode"])
        if mode is None:
            return _fail(
                RefusalReason.MODE_INVALID,
                "files[%d] mode must be an octal string such as 0644" % index,
            )

        files.append(ManifestFile(path=path, sha256=digest, mode=mode))

    return _ok(
        "manifest parsed with %d file(s)" % len(files),
        manifest=Manifest(
            pack_id=pack_id,
            version=version,
            api_minimum=api_minimum,
            trust=trust,
            files=tuple(files),
        ),
    )


# ---------------------------------------------------------------------------
# Phase 1: prepare
# ---------------------------------------------------------------------------


def prepare(
    raw_manifest: Union[str, bytes, bytearray],
    *,
    host_api_max: int,
    pack_root: str,
    install_root: str,
    pack_entries: Sequence[EntryFact],
) -> PhaseResult:
    """Validate a declared pack against observed bytes and the host API.

    ``pack_entries`` is the caller's inventory of the pack tree; each digest
    and size must have been read from disk. This function only compares the
    data and returns a :class:`PreparedPack`; it reads nothing itself.
    """

    if type(host_api_max) is not int or not 1 <= host_api_max <= 10_000:
        return _fail(
            RefusalReason.HOST_API_INVALID,
            "host_api_max must be an integer from 1 to 10000",
        )
    root = _normalise_root(pack_root)
    if root is None:
        return _fail(
            RefusalReason.ROOT_INVALID,
            "pack root must be an absolute clean path",
        )
    destination = _normalise_root(install_root)
    if destination is None:
        return _fail(
            RefusalReason.ROOT_INVALID,
            "install root must be an absolute clean path",
        )
    if (destination == root.rstrip("/")
            or destination.startswith(root.rstrip("/") + "/")):
        return _fail(
            RefusalReason.ROOT_INVALID,
            "install root must not be inside the pack root",
        )

    parsed = parse_manifest(raw_manifest)
    if not parsed.ok:
        return parsed
    manifest = parsed.manifest
    assert manifest is not None

    if manifest.api_minimum > host_api_max:
        return _fail(
            RefusalReason.API_TOO_NEW,
            "pack needs API %d but host maximum is %d"
            % (manifest.api_minimum, host_api_max),
        )

    for declared in manifest.files:
        if declared.path.lower().endswith(".qml") and declared.mode & 0o111:
            if not manifest.is_first_party:
                return _fail(
                    RefusalReason.EXECUTABLE_QML_UNTRUSTED,
                    "%s is executable QML in an untrusted pack"
                    % declared.path,
                )

    facts, failure = _normalise_entries(pack_entries)
    if failure is not None:
        return failure
    assert facts is not None

    for path in sorted(facts):
        fact = facts[path]
        if fact.kind is EntryKind.SYMLINK:
            return _fail(
                RefusalReason.PACK_SYMLINK,
                "pack contains symlink %s" % path,
            )
        if fact.kind is EntryKind.OTHER:
            return _fail(
                RefusalReason.PACK_ENTRY_NOT_REGULAR,
                "pack contains non-regular entry %s" % path,
            )

    total = 0
    for declared in manifest.files:
        fact = facts.get(declared.path)
        if fact is None or fact.kind is EntryKind.DIRECTORY:
            return _fail(
                RefusalReason.PACK_FILE_MISSING,
                "pack is missing declared file %s" % declared.path,
            )
        if fact.kind is not EntryKind.FILE:
            return _fail(
                RefusalReason.PACK_ENTRY_NOT_REGULAR,
                "declared path %s is not a regular file" % declared.path,
            )
        if fact.size > MAX_FILE_BYTES:
            return _fail(
                RefusalReason.PACK_FILE_TOO_LARGE,
                "%s exceeds %d bytes" % (declared.path, MAX_FILE_BYTES),
            )
        if fact.sha256 is None:
            return _fail(
                RefusalReason.INVENTORY_INVALID,
                "inventory has no digest for %s" % declared.path,
            )
        if fact.sha256 != declared.sha256:
            return _fail(
                RefusalReason.DIGEST_MISMATCH,
                "digest mismatch for %s" % declared.path,
            )
        total += fact.size

    if total > MAX_TOTAL_BYTES:
        return _fail(
            RefusalReason.PACK_TOO_LARGE,
            "pack totals %d bytes, above %d" % (total, MAX_TOTAL_BYTES),
        )

    return _ok(
        "prepared %d file(s) from a %s pack"
        % (len(manifest.files), manifest.trust),
        manifest=manifest,
        prepared=PreparedPack(
            manifest=manifest,
            pack_root=root,
            install_root=destination,
            host_api_max=host_api_max,
        ),
    )


# ---------------------------------------------------------------------------
# Phase 2: apply
# ---------------------------------------------------------------------------


def apply(prepared: PreparedPack) -> PhaseResult:
    """Compute the exact install operations as immutable data.

    Directories are created parent-first, then files are written in lexical
    path order. ``WRITE_FILE.source`` is the pack file to read;
    ``WRITE_FILE.path`` is the destination. Nothing is executed here.
    """

    failure = _prepared_failure(prepared)
    if failure is not None:
        return failure
    assert isinstance(prepared, PreparedPack)
    manifest = prepared.manifest
    directories: set[str] = set()
    for declared in manifest.files:
        parts = declared.path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            directories.add("/".join(parts[:index]))

    operations: list[Operation] = []
    for directory in sorted(directories, key=lambda value: (value.count("/"), value)):
        operations.append(Operation(
            kind=OperationKind.CREATE_DIRECTORY,
            path=_join(prepared.install_root, directory),
        ))
    for declared in sorted(manifest.files, key=lambda value: value.path):
        operations.append(Operation(
            kind=OperationKind.WRITE_FILE,
            path=_join(prepared.install_root, declared.path),
            source=_join(prepared.pack_root, declared.path),
            sha256=declared.sha256,
            mode=declared.mode,
        ))
    return _ok(
        "apply plan has %d operation(s)" % len(operations),
        prepared=prepared,
        operations=tuple(operations),
    )


# ---------------------------------------------------------------------------
# Phase 3: verify
# ---------------------------------------------------------------------------


def verify(
    prepared: PreparedPack,
    *,
    installed_entries: Sequence[EntryFact],
) -> PhaseResult:
    """Compare an installed tree against the manifest, failing closed.

    An installed entry that the manifest does not own (other than a
    directory) is an ``INSTALL_VERIFY_EXTRA`` refusal. Missing files, changed
    digests, changed permission bits, symlinks and non-regular entries are
    each their own refusal.
    """

    failure = _prepared_failure(prepared)
    if failure is not None:
        return failure
    assert isinstance(prepared, PreparedPack)
    facts, failure = _normalise_entries(installed_entries)
    if failure is not None:
        return failure
    assert facts is not None
    manifest = prepared.manifest
    owned = {declared.path: declared for declared in manifest.files}

    for path in sorted(facts):
        fact = facts[path]
        if path in owned:
            continue
        if fact.kind is EntryKind.DIRECTORY:
            continue
        return _fail(
            RefusalReason.INSTALL_VERIFY_EXTRA,
            "installed tree has unowned entry %s" % path,
        )

    for path in sorted(owned):
        declared = owned[path]
        fact = facts.get(path)
        if fact is None:
            return _fail(
                RefusalReason.INSTALL_VERIFY_MISSING,
                "installed file is missing: %s" % path,
            )
        if fact.kind is EntryKind.SYMLINK:
            return _fail(
                RefusalReason.INSTALL_VERIFY_SYMLINK,
                "installed path is a symlink: %s" % path,
            )
        if fact.kind is not EntryKind.FILE:
            return _fail(
                RefusalReason.INSTALL_VERIFY_KIND,
                "installed path is not a regular file: %s" % path,
            )
        if fact.sha256 != declared.sha256:
            return _fail(
                RefusalReason.INSTALL_VERIFY_DIGEST,
                "installed digest differs: %s" % path,
            )
        if fact.mode is None or (fact.mode & 0o7777) != declared.mode:
            return _fail(
                RefusalReason.INSTALL_VERIFY_MODE,
                "installed mode differs: %s" % path,
            )

    return _ok("installed tree matches %d file(s)" % len(owned))


# ---------------------------------------------------------------------------
# Phase 4: rollback
# ---------------------------------------------------------------------------


def rollback(
    prepared: PreparedPack,
    *,
    applied_paths: Sequence[str],
    installed_entries: Sequence[EntryFact],
) -> PhaseResult:
    """Compute the inverse of an apply plan without deleting unowned data.

    ``applied_paths`` is the caller's journal of pack-relative paths the
    apply phase actually wrote. Every path must be owned by the manifest;
    otherwise the whole rollback is refused with ``ROLLBACK_UNOWNED_PATH``.
    A file whose installed digest no longer matches the manifest is refused
    with ``ROLLBACK_MODIFIED_FILE``. Unrelated installed files are never
    included in the returned operations.
    """

    failure = _prepared_failure(prepared)
    if failure is not None:
        return failure
    assert isinstance(prepared, PreparedPack)
    if (isinstance(applied_paths, (str, bytes, bytearray))
            or not isinstance(applied_paths, Iterable)):
        return _fail(
            RefusalReason.INVENTORY_INVALID,
            "applied_paths must be an iterable of relative paths",
        )
    manifest = prepared.manifest
    owned = {declared.path: declared for declared in manifest.files}

    journal: set[str] = set()
    try:
        for path in applied_paths:
            if not _safe_relative_path(path):
                return _fail(
                    RefusalReason.PATH_ESCAPE,
                    "applied path is not a contained relative path",
                )
            if path not in owned:
                return _fail(
                    RefusalReason.ROLLBACK_UNOWNED_PATH,
                    "rollback would delete unowned path %s" % path,
                )
            journal.add(path)
    except TypeError:
        return _fail(
            RefusalReason.INVENTORY_INVALID,
            "applied_paths must be an iterable of relative paths",
        )

    facts, failure = _normalise_entries(installed_entries)
    if failure is not None:
        return failure
    assert facts is not None

    present: list[str] = []
    for path in sorted(journal):
        fact = facts.get(path)
        if fact is None:
            continue
        declared = owned[path]
        if fact.kind is not EntryKind.FILE:
            return _fail(
                RefusalReason.ROLLBACK_MODIFIED_FILE,
                "installed path is not the file that was written: %s" % path,
            )
        if fact.sha256 != declared.sha256:
            return _fail(
                RefusalReason.ROLLBACK_MODIFIED_FILE,
                "installed file changed after apply: %s" % path,
            )
        present.append(path)

    operations: list[Operation] = []
    for path in sorted(present, reverse=True):
        operations.append(Operation(
            kind=OperationKind.REMOVE_FILE,
            path=_join(prepared.install_root, path),
        ))

    directories: set[str] = set()
    for path in journal:
        parts = path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            directories.add("/".join(parts[:index]))
    for directory in sorted(
        directories, key=lambda value: (value.count("/"), value), reverse=True
    ):
        operations.append(Operation(
            kind=OperationKind.REMOVE_DIRECTORY,
            path=_join(prepared.install_root, directory),
        ))

    return _ok(
        "rollback plan has %d operation(s)" % len(operations),
        prepared=prepared,
        operations=tuple(operations),
    )
