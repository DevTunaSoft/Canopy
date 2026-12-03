"""Pure policy gate for one portal-backed URI opening request.

Decides whether a single caller-supplied URI may be handed to a desktop
OpenURI portal. The result is a frozen :class:`UriDecision`; refusals carry a
stable reason code and never echo the rejected text, so a refusal is safe to
log verbatim. Script-bearing schemes are refused even when a caller lists
them, credentials and malformed authorities are refused, and parent-directory
segments are detected after bounded percent decoding.

It does not contact a portal, launch an application, open a socket, parse
HTML, resolve DNS or keep state. The older scheme-only gate lives in
``canopy_features.security.untrusted_uri_schemes``; this module adds
authority, credential, port and path-traversal policy and deliberately does
not import or re-export that gate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

MAX_URI_BYTES = 4096
MAX_SCHEME_CHARS = 32
MAX_ALLOWED_SCHEMES = 16

DEFAULT_ALLOWED_SCHEMES = frozenset({"http", "https", "mailto"})
_SCRIPT_SCHEMES = frozenset({"javascript", "vbscript", "data"})
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*\Z")
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")


class UriPolicyError(ValueError):
    """The host-supplied scheme allowlist is malformed or unbounded."""


@dataclass(frozen=True)
class UriDecision:
    """Immutable answer; ``normalized`` is empty for every refusal."""

    allowed: bool
    scheme: str
    normalized: str
    reason: str = ""

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise UriPolicyError("allowed must be a bool")
        if type(self.scheme) is not str or len(self.scheme) > MAX_SCHEME_CHARS:
            raise UriPolicyError("scheme must be a bounded string")
        if type(self.normalized) is not str or len(self.normalized) > MAX_URI_BYTES:
            raise UriPolicyError("normalized URI is not bounded")
        if type(self.reason) is not str or len(self.reason) > 64:
            raise UriPolicyError("reason must be a bounded string")
        if self.allowed:
            if not self.scheme or self.reason:
                raise UriPolicyError("an allowed decision needs a scheme and no reason")
            if not self.normalized.startswith(self.scheme + ":"):
                raise UriPolicyError("normalized URI must keep its scheme")
        else:
            if self.normalized:
                raise UriPolicyError("a refusal must not carry a URI")
            if not self.reason:
                raise UriPolicyError("a refusal needs a reason")


def _deny(scheme: str, reason: str) -> UriDecision:
    return UriDecision(False, scheme, "", reason)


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


def _has_traversal(path: str) -> bool:
    """Detect parent segments after bounded percent decoding, on any platform."""
    for candidate in (path, unquote(path), unquote(unquote(path))):
        if ".." in candidate.replace("\\", "/").split("/"):
            return True
    return False


def validate_open_uri(
    uri: object,
    allowed_schemes: frozenset = DEFAULT_ALLOWED_SCHEMES,
) -> UriDecision:
    """Decide whether one URI may be handed to a portal opener.

    Invalid policy arguments raise :class:`UriPolicyError`; invalid request
    URIs return a refusal decision. The two are kept distinct so a caller
    cannot mistake a configuration mistake for hostile input.
    """
    allowed = _check_policy(allowed_schemes)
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

    return UriDecision(True, scheme, scheme + uri[uri.index(":"):])


def is_permitted_uri(
    uri: object,
    allowed_schemes: frozenset = DEFAULT_ALLOWED_SCHEMES,
) -> bool:
    """Boolean convenience wrapper around :func:`validate_open_uri`."""
    return validate_open_uri(uri, allowed_schemes).allowed
