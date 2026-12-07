"""Pure redaction of launch-environment and failure-report data.

A diagnostics path that prints an environment or a failure report leaks
credentials unless the data is scrubbed first. This module is that scrubber,
and it is deliberately small: it reads no real environment, opens no file or
socket, polls nothing, keeps no state and never mutates its input.

Two passes exist because one is not enough. Name-based redaction refuses to
copy the value of a field whose *name* is credential-bearing; value-based
scrubbing rewrites secrets that appear inside a free-form string, so a secret
pasted into a benign field does not survive either. The sensitive-name
vocabulary is derived from the public ``canopy_core.host_events`` deny list
plus common key spellings.

It does not decide what is private. Paths, hostnames, usernames and personal
identifiers are not secret-shaped and pass through untouched; a caller that
needs them gone must allowlist fields before calling. It also does not write a
log, install a handler, redact a live process's memory or prove that a report
is safe to publish.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Tuple

from canopy_core.host_events import FORBIDDEN_FIELDS

REDACTED = "[REDACTED]"
TRUNCATED = "[TRUNCATED]"

MAX_TEXT_BYTES = 512
MAX_ITEMS = 64
MAX_DEPTH = 6
MAX_ENV_ITEMS = 256
MAX_THRESHOLD_BYTES = 64 * 1024

SENSITIVE_TOKENS = frozenset({
    "key", "apikey", "passwd", "pwd", "auth", "bearer", "cred", "credentials",
    "xauthority",
})


class RedactionError(ValueError):
    """Refused input: not a mapping, an unsafe key, or an oversized record."""


def _tokens(name: object) -> frozenset:
    """Split an identifier into lowercase alphanumeric tokens."""
    if type(name) is not str:
        raise RedactionError("field name must be a string")
    if "\x00" in name:
        raise RedactionError("field name contains NUL")
    return frozenset(part for part in re.split(r"[^a-z0-9]+", name.lower()) if part)


def _vocabulary() -> frozenset:
    tokens = set(SENSITIVE_TOKENS)
    for field in FORBIDDEN_FIELDS:
        tokens |= _tokens(field)
    return frozenset(tokens)


SENSITIVE_NAMES = _vocabulary()

_SECRET_ASSIGNMENT = re.compile(
    # A preceding underscore is a word character, so \b would miss OPENAI_API_KEY.
    r"(?i)(?<![A-Za-z0-9])(api[_-]?key|apikey|token|secret|password|passwd|pwd|"
    r"credential(?:s)?|authorization|cookie|private[_-]?key|access[_-]?key|bearer)\b"
    r"(\s*[:=]\s*)([\"']?)(?!\[REDACTED\])(?!bearer\b)(?!basic\b)([^\s\"'&,;]+)"
)
_BEARER_CREDENTIAL = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{1,256}")
_URL_USERINFO = re.compile(
    r"(?i)\b([a-z][a-z0-9+.-]{1,15}://)([^/\s:@]+):([^/\s@]{1,256})@"
)


def is_sensitive_name(name: object) -> bool:
    """True when an environment or report field name looks credential-like."""
    return bool(_tokens(name) & SENSITIVE_NAMES)


def _replace_assignment(match) -> str:
    return match.group(1) + match.group(2) + match.group(3) + REDACTED


def _replace_bearer(match) -> str:
    return match.group(1) + " " + REDACTED


def _replace_userinfo(match) -> str:
    return match.group(1) + match.group(2) + ":" + REDACTED + "@"


def _as_text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    raise RedactionError("only scalar values can be redacted as text")


def redact_text(value: object) -> str:
    """Return a bounded, secret-scrubbed string from any scalar value.

    Scheme credentials are stripped before assignments: otherwise the
    assignment pass can consume the word "Bearer" and leave the credential
    token itself untouched.
    """
    text = _as_text(value)
    text = _BEARER_CREDENTIAL.sub(_replace_bearer, text)
    text = _SECRET_ASSIGNMENT.sub(_replace_assignment, text)
    text = _URL_USERINFO.sub(_replace_userinfo, text)
    encoded = text.encode("utf-8", "replace")
    if len(encoded) > MAX_TEXT_BYTES:
        return encoded[:MAX_TEXT_BYTES].decode("utf-8", "ignore") + TRUNCATED
    return text


@dataclass(frozen=True)
class RedactedReport:
    """A redacted report plus the truncation notice a caller may log.

    Keeping the notice separate means a truncated report is never mistaken for
    a complete one: ``truncated`` is True when either bound was hit.
    """

    data: object
    truncated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.data, (Mapping, list, str)):
            raise RedactionError("redacted report data must be a mapping, list or str")
        if type(self.truncated) is not bool:
            raise RedactionError("truncated must be a bool")

    def as_dict(self) -> dict:
        """Plain copy of the redacted mapping; refused for a scalar report."""
        if not isinstance(self.data, Mapping):
            raise RedactionError("this report is not a mapping")
        return dict(self.data)


def _items(value: object, what: str) -> Tuple:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise RedactionError(what + " must be a list or tuple")
    return tuple(value)


def redact_environment(env: object) -> dict:
    """Copy an environment mapping with sensitive values replaced.

    Non-sensitive values are still scrubbed, so a secret pasted into a benign
    field cannot survive. The input mapping is never mutated, and a hostile
    mapping larger than :data:`MAX_ENV_ITEMS` is refused instead of truncated:
    an environment dump is a fixed-size input, not a stream.
    """
    if not isinstance(env, Mapping):
        raise RedactionError("environment must be a mapping")
    if len(env) > MAX_ENV_ITEMS:
        raise RedactionError("environment exceeds the item bound")
    result = {}
    total = 0
    for name, value in env.items():
        if type(name) is not str:
            raise RedactionError("environment variable name must be a string")
        if is_sensitive_name(name):
            result[name] = REDACTED
            total += len(REDACTED)
            continue
        safe = redact_text(value)
        if "\x00" in name:
            raise RedactionError("environment variable name contains NUL")
        result[name] = safe
        total += len(name.encode("utf-8")) + len(safe.encode("utf-8"))
    if total > MAX_THRESHOLD_BYTES:
        raise RedactionError("environment output exceeds the byte bound")
    return result


def _redact_report(report: object, depth: int) -> Tuple[object, bool]:
    if depth >= MAX_DEPTH:
        return TRUNCATED, True
    if isinstance(report, Mapping):
        result = {}
        truncated = False
        for index, (key, value) in enumerate(report.items()):
            if index >= MAX_ITEMS:
                result[TRUNCATED] = True
                truncated = True
                break
            safe_key = redact_text(key)
            if is_sensitive_name(key):
                result[safe_key] = REDACTED
                continue
            result[safe_key], child = _redact_report(value, depth + 1)
            truncated = truncated or child
        return result, truncated
    if isinstance(report, (list, tuple)):
        items = []
        truncated = len(report) > MAX_ITEMS
        for item in list(report)[:MAX_ITEMS]:
            safe, child = _redact_report(item, depth + 1)
            items.append(safe)
            truncated = truncated or child
        if truncated and len(report) > MAX_ITEMS:
            items.append(TRUNCATED)
        return items, truncated
    return redact_text(report), False


def redact_report(report: object) -> RedactedReport:
    """Return a bounded, JSON-friendly copy of a structured failure report.

    ``report`` may be a mapping, a sequence or a scalar. Nesting deeper than
    :data:`MAX_DEPTH` and sequences longer than :data:`MAX_ITEMS` are cut with
    a visible marker rather than silently shortened.
    """
    data, truncated = _redact_report(report, 0)
    return RedactedReport(data, truncated)
