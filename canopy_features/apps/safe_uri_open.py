"""Pure policy gate for one portal-backed opening request.

Decides whether a single caller-supplied target may be handed to a desktop
portal. The result is a frozen :class:`UriDecision`; refusals carry a stable
reason code and never echo the rejected text, so a refusal is safe to log
verbatim. An allowed decision carries the exact argument vector the caller may
use: ``normalized`` is always ``argv[-1]``, so the string that was checked is
the string that gets used.

Two modes, selected by the ``roots`` argument:

* URI mode (``roots`` empty, the default). This is the previous revision's
  behaviour, verdict for verdict. http(s), mailto and -- when the caller lists
  it -- ``file:`` are gated by scheme, authority, credentials, port and
  path-traversal policy.
* Local mode (``roots`` non-empty). The declared roots make local files and
  folders addressable. A bare absolute path, a drive-letter path or a
  ``file:`` URI is accepted only when its lexically normalised form stays
  inside one declared root; ``normalized`` is then that absolute path and the
  argv opens exactly it. UNC shares, reserved device names, a segment with a
  trailing space or dot, a relative path, and any ``..`` segment that climbs
  past the anchor are refused before an argument vector exists.

The module never touches the filesystem, so containment is lexical: the check
and the argv come from the same normalisation, and a test asserts they agree.
Because the filesystem is not consulted, a symlink under a root that points
outside it is not detected here; the caller's containment check must still
canonicalise before spawning. Nothing is ever normalised into a different
target: every carried segment is byte-identical to its input, or the request
is refused.

Host shape is deliberately not restricted: the previous revision allows IP
literals, ``localhost`` and single-label hosts (``http://127.0.0.1:8080/status``
is pinned as allowed), so refusing them here would break existing verdicts.
A caller that wants that policy supplies a different gate.

It does not contact a portal, launch an application, use a socket, parse
HTML, resolve DNS or keep state. The older scheme-only gate lives in
``canopy_features.security.untrusted_uri_schemes``; this module adds
authority, credential, port, traversal and local-root policy and deliberately
does not import or re-export that gate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

MAX_URI_BYTES = 4096
MAX_SCHEME_CHARS = 32
MAX_ALLOWED_SCHEMES = 16
MAX_ROOTS = 8

DEFAULT_ALLOWED_SCHEMES = frozenset({"http", "https", "mailto"})
_SCRIPT_SCHEMES = frozenset({"javascript", "vbscript", "data"})
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*\Z")
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")

LOCAL_SCHEME = "file"
#: Hosts a ``file:`` URI may name and still be a local item. Anything else is
#: an authority for a share, which is a UNC target in disguise.
LOCAL_HOSTS = frozenset({"", "localhost"})
#: Fixed argv prefix. ``--`` ends option parsing, so a target can never be read
#: as a flag; there is no shell, so the vector is the complete command.
OPEN_ARGV_PREFIX = ("gio", "open", "--")
_ARGS_MAX = len(OPEN_ARGV_PREFIX) + 1

_DRIVE_SEGMENT = re.compile(r"[A-Za-z]:\Z")
_DRIVE_PREFIX = re.compile(r"[A-Za-z]:/")
_URI_DRIVE = re.compile(r"/[A-Za-z]:/")
_ABSOLUTE = re.compile(r"(?:/|[A-Za-z]:/)")
_RESERVED_DEVICES = frozenset(
    ["con", "prn", "aux", "nul"]
    + ["com%d" % number for number in range(1, 10)]
    + ["lpt%d" % number for number in range(1, 10)]
)


class UriPolicyError(ValueError):
    """The host-supplied scheme allowlist or root set is malformed or unbounded."""


def _carries_scheme(scheme: str, normalized: str) -> bool:
    """True when ``normalized`` is the target form named by ``scheme``.

    Link targets keep their scheme prefix. A local target is an absolute path,
    which the ``file`` scheme names.
    """
    if normalized.startswith(scheme + ":"):
        return True
    return scheme == LOCAL_SCHEME and bool(_ABSOLUTE.match(normalized))


@dataclass(frozen=True)
class UriDecision:
    """Immutable answer; ``normalized`` and ``argv`` are empty for a refusal."""

    allowed: bool
    scheme: str
    normalized: str
    reason: str = ""
    argv: tuple = ()

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise UriPolicyError("allowed must be a bool")
        if type(self.scheme) is not str or len(self.scheme) > MAX_SCHEME_CHARS:
            raise UriPolicyError("scheme must be a bounded string")
        if type(self.normalized) is not str or len(self.normalized) > MAX_URI_BYTES:
            raise UriPolicyError("normalized URI is not bounded")
        if type(self.reason) is not str or len(self.reason) > 64:
            raise UriPolicyError("reason must be a bounded string")
        if type(self.argv) is not tuple or len(self.argv) > _ARGS_MAX:
            raise UriPolicyError("argv must be a bounded tuple")
        if any(type(part) is not str or not part or len(part) > MAX_URI_BYTES
               for part in self.argv):
            raise UriPolicyError("argv entries must be bounded strings")
        if self.allowed:
            if not self.scheme or self.reason:
                raise UriPolicyError("an allowed decision needs a scheme and no reason")
            if not _carries_scheme(self.scheme, self.normalized):
                raise UriPolicyError("normalized target must match its scheme")
            if not self.argv or self.argv[-1] != self.normalized:
                raise UriPolicyError("an allowed decision needs an argv ending in its target")
            if self.argv[:len(OPEN_ARGV_PREFIX)] != OPEN_ARGV_PREFIX:
                raise UriPolicyError("argv must use the fixed prefix")
        else:
            if self.normalized or self.argv:
                raise UriPolicyError("a refusal must not carry a target")
            if not self.reason:
                raise UriPolicyError("a refusal needs a reason")


def _deny(scheme: str, reason: str) -> UriDecision:
    return UriDecision(False, scheme, "", reason)


def _allow(scheme: str, target: str) -> UriDecision:
    return UriDecision(True, scheme, target, "", OPEN_ARGV_PREFIX + (target,))


def _check_policy(allowed_schemes: object) -> frozenset:
    """Validate the host allowlist; a mutable or string container is refused."""
    if type(allowed_schemes) is not frozenset:
        raise UriPolicyError("allowed_schemes must be a frozenset")
    if not allowed_schemes or len(allowed_schemes) > MAX_ALLOWED_SCHEMES:
        raise UriPolicyError("allowed_schemes must hold 1 to 16 entries")
    for scheme in allowed_schemes:
        if type(scheme) is not str or not _SCHEME.fullmatch(scheme):
            raise UriPolicyError("allowed_schemes entries must be scheme names")
    return frozenset(scheme.casefold() for scheme in allowed_schemes)


def _normalise_path(text: str) -> tuple:
    """Lexically normalise one absolute ``/``-separated path.

    Returns ``(path, escaped)``. ``escaped`` is true when a ``..`` segment
    tried to climb past the anchor (filesystem root or drive), which is the
    only way normalisation can leave the tree it started in. No other
    rewriting happens: every carried segment is byte-identical to its input,
    and a drive letter is upper-cased so two spellings of one drive agree.
    """
    parts = text.split("/")
    anchor = ""
    first = 0
    if parts and _DRIVE_SEGMENT.match(parts[0]):
        anchor = parts[0].upper() + "/"
        first = 1
    stack = []
    escaped = False
    for segment in parts[first:]:
        if segment in ("", "."):
            continue
        if segment == "..":
            if stack:
                stack.pop()
            else:
                escaped = True
            continue
        stack.append(segment)
    joined = "/".join(stack)
    return (anchor + joined if anchor else "/" + joined), escaped


def _segment_problem(segment: str) -> str:
    """Return the refusal code for one path segment, or an empty string."""
    if segment in ("", ".", ".."):
        return ""
    if segment[-1] in " .":
        # Windows silently strips a trailing dot or space, so the name the OS
        # resolves is not the name that was checked.
        return "trailing_dot_space"
    if segment.split(".")[0].casefold() in _RESERVED_DEVICES:
        # A device name is special in every directory on Windows, with or
        # without an extension.
        return "device_name"
    return ""


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def _has_parent(text: str) -> bool:
    return ".." in text.replace("\\", "/").split("/")


def _escapes_root(text: str, roots: tuple) -> bool:
    """True when a ``..`` segment takes ``text`` outside every root.

    A path can leave a root either by climbing past the anchor or by landing
    somewhere that is simply not under a declared root. With a ``..`` present,
    both are escapes rather than a plain outside-root target.
    """
    if not _has_parent(text):
        return False
    path, _ = _normalise_path(text)
    return not any(_within(path, root) for root in roots)


def _check_roots(roots: object) -> tuple:
    """Validate and normalise the host-declared local roots.

    A malformed root is a configuration error, not hostile input, so it raises
    :class:`UriPolicyError` rather than returning a refusal.
    """
    if type(roots) is not frozenset:
        raise UriPolicyError("roots must be a frozenset")
    if len(roots) > MAX_ROOTS:
        raise UriPolicyError("roots must hold at most %d entries" % MAX_ROOTS)
    normalised = set()
    for root in roots:
        if type(root) is not str or not root or len(root) > MAX_URI_BYTES:
            raise UriPolicyError("roots entries must be bounded strings")
        if "\\" in root:
            raise UriPolicyError("roots entries must use forward slashes")
        if not _ABSOLUTE.match(root):
            raise UriPolicyError("roots entries must be absolute")
        if root.startswith("//"):
            raise UriPolicyError("roots entries must not be UNC shares")
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in root):
            raise UriPolicyError("roots entries must not contain controls")
        if _has_parent(root):
            raise UriPolicyError("roots entries must not contain parent segments")
        path, escaped = _normalise_path(root)
        if escaped or path == "/" or _DRIVE_PREFIX.fullmatch(path):
            raise UriPolicyError("roots entries must be a bounded directory")
        for segment in path.split("/"):
            if _segment_problem(segment):
                raise UriPolicyError("roots entries must be plain directory names")
        normalised.add(path)
    return tuple(sorted(normalised))


def _local_verdict(raw_path: str, roots: tuple, outside_reason: str) -> UriDecision:
    """Decide one already-decoded local path against the declared roots."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw_path):
        return _deny(LOCAL_SCHEME, "control_character")
    if "\\" in raw_path:
        return _deny(LOCAL_SCHEME, "backslash")
    if not _ABSOLUTE.match(raw_path):
        return _deny(LOCAL_SCHEME, "path_not_absolute")
    for segment in raw_path.split("/"):
        problem = _segment_problem(segment)
        if problem:
            return _deny(LOCAL_SCHEME, problem)
    path, escaped = _normalise_path(raw_path)
    inside = any(_within(path, root) for root in roots)
    if inside and not escaped:
        return _allow(LOCAL_SCHEME, path)
    if _has_parent(raw_path) or escaped:
        return _deny(LOCAL_SCHEME, "path_escapes_root")
    return _deny(LOCAL_SCHEME, outside_reason)


def _file_uri_verdict(parts, roots: tuple) -> UriDecision:
    """Decide one ``file:`` URI: local only, inside a root, after one decode."""
    try:
        host = parts.hostname or ""
        parts.port
    except ValueError:
        return _deny(LOCAL_SCHEME, "malformed")
    if parts.username is not None or parts.password is not None:
        return _deny(LOCAL_SCHEME, "credentials")
    if host not in LOCAL_HOSTS:
        # ``file://server/share`` is a UNC share on Windows and a remote
        # authority everywhere else; it is not a local root item.
        return _deny(LOCAL_SCHEME, "unc_path")
    if parts.query or parts.fragment:
        return _deny(LOCAL_SCHEME, "malformed")
    if parts.path.startswith("//"):
        # ``file:////server/share``: the empty authority hides a UNC path.
        return _deny(LOCAL_SCHEME, "unc_path")
    if _BAD_PERCENT.search(parts.path):
        return _deny(LOCAL_SCHEME, "invalid_percent_encoding")
    raw_path = unquote(parts.path)
    if _URI_DRIVE.match(raw_path):
        # On a Windows host ``file:///C:/x`` names the ``C:/x`` drive path.
        raw_path = raw_path[1:]
    # A second decode round is what a double-encoded name would reach; if it
    # already leaves the roots, refuse rather than use the literal text.
    if _escapes_root(unquote(raw_path), roots):
        return _deny(LOCAL_SCHEME, "path_escapes_root")
    return _local_verdict(raw_path, roots, "file_outside_root")


def _decide_local(uri: str, roots: tuple, allowed: frozenset) -> UriDecision:
    """Decide a bare path, drive path or ``file:`` URI in local mode."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in uri):
        return _deny("", "control_character")
    if not uri.strip():
        return _deny("", "whitespace")
    if LOCAL_SCHEME not in allowed:
        return _deny(LOCAL_SCHEME, "scheme_not_allowed")
    if uri.startswith("//") or uri.startswith("\\\\"):
        return _deny(LOCAL_SCHEME, "unc_path")
    try:
        parts = urlsplit(uri)
    except ValueError:
        return _deny(LOCAL_SCHEME, "malformed")
    if parts.scheme.casefold() == LOCAL_SCHEME:
        return _file_uri_verdict(parts, roots)
    return _local_verdict(uri, roots, "outside_root")


def _looks_local(uri: str) -> bool:
    """True when the text is a path or ``file:`` URI, not a network link."""
    if uri.startswith("/") or uri.startswith("\\"):
        return True
    if _DRIVE_PREFIX.match(uri):
        return True
    try:
        scheme = urlsplit(uri).scheme.casefold()
    except ValueError:
        return False
    return scheme in ("", LOCAL_SCHEME)


def _has_traversal(path: str) -> bool:
    """Detect parent segments after bounded percent decoding, on any platform."""
    for candidate in (path, unquote(path), unquote(unquote(path))):
        if ".." in candidate.replace("\\", "/").split("/"):
            return True
    return False


def validate_open_uri(
    uri: object,
    allowed_schemes: frozenset = DEFAULT_ALLOWED_SCHEMES,
    roots: frozenset = frozenset(),
) -> UriDecision:
    """Decide whether one target may be handed to a portal opener.

    Invalid policy arguments raise :class:`UriPolicyError`; invalid request
    URIs return a refusal decision. The two are kept distinct so a caller
    cannot mistake a configuration mistake for hostile input.
    """
    allowed = _check_policy(allowed_schemes)
    declared = _check_roots(roots)
    if type(uri) is not str:
        return _deny("", "invalid_type")
    if not uri:
        return _deny("", "empty")
    if len(uri) > MAX_URI_BYTES:
        return _deny("", "too_long")
    try:
        encoded = uri.encode("utf-8", "strict")
    except UnicodeError:
        return _deny("", "invalid_encoding")
    if len(encoded) > MAX_URI_BYTES:
        return _deny("", "too_long")
    if declared and _looks_local(uri):
        return _decide_local(uri, declared, allowed)
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in uri):
        return _deny("", "control_character")
    if any(char.isspace() for char in uri):
        return _deny("", "whitespace")
    if "\\" in uri:
        return _deny("", "backslash")
    if _BAD_PERCENT.search(uri):
        return _deny("", "invalid_percent_encoding")
    try:
        parts = urlsplit(uri)
    except ValueError:
        return _deny("", "malformed")

    scheme = parts.scheme.casefold()
    if not scheme:
        return _deny("", "missing_scheme")
    if not _SCHEME.fullmatch(scheme):
        return _deny(scheme, "invalid_scheme")
    if scheme in _SCRIPT_SCHEMES or scheme not in allowed:
        return _deny(scheme, "scheme_not_allowed")
    if parts.username is not None or parts.password is not None:
        return _deny(scheme, "credentials")
    if scheme in ("http", "https") and (not parts.netloc or not parts.hostname):
        return _deny(scheme, "invalid_authority")
    try:
        parts.port
    except ValueError:
        return _deny(scheme, "invalid_port")
    if _has_traversal(parts.path):
        return _deny(scheme, "path_traversal")

    return _allow(scheme, scheme + uri[uri.index(":"):])


def is_permitted_uri(
    uri: object,
    allowed_schemes: frozenset = DEFAULT_ALLOWED_SCHEMES,
    roots: frozenset = frozenset(),
) -> bool:
    """Boolean convenience wrapper around :func:`validate_open_uri`."""
    return validate_open_uri(uri, allowed_schemes, roots).allowed
