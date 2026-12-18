"""Verifiable cryptographic provenance for community shell packs.

This module is a pure, offline gate. It reads a host-owned public-key
directory and a detached signature envelope and decides whether a shell-pack
manifest is authenticated. It never imports, loads, evaluates or executes pack
code, and it never opens a socket or network connection.

Trust model
-----------
* authorization requires a real Ed25519 signature made by a key whose public
  half is present in the host-owned keyring directory;
* ``declared_trust`` (the caller's ``--trust`` assertion) is deliberately
  ignored for authorization: an assertion is not evidence;
* the signature authenticates a canonical statement that binds the exact
  manifest bytes (by SHA-256) and the pack id, so tampering fails closed;
* every refusal is a bounded decision value, not free text and not an
  exception that a caller can treat as "probably fine".

Limits, honestly stated: a verified signature is provenance, not a sandbox.
It does not grant file access, capabilities, or permission to execute QML;
runtime isolation and capability enforcement remain the host's job and
high-risk use still requires independent review.
"""
from __future__ import annotations

from dataclasses import dataclass
import argparse
import base64
import binascii
import hashlib
import hmac
from itertools import islice
import json
import os
from pathlib import Path
import re
import sys
from typing import Dict, FrozenSet, Optional

from tools.check_shell_pack import (
    PackValidationError,
    require_real_path_components,
)

DOMAIN = b"canopy-shell-pack-provenance-v1"
SCHEMA_VERSION = 1
ALGORITHM = "ed25519"

MAX_MANIFEST_BYTES = 16_384
MAX_ENVELOPE_BYTES = 4_096
MAX_KEY_FILE_BYTES = 8_192
MAX_KEYRING_ENTRIES = 64

HEX64 = re.compile(r"[0-9a-f]{64}", re.ASCII)
PACK_ID = re.compile(r"[a-z][a-z0-9]*(?:\.[a-z][a-z0-9-]*){2,}", re.ASCII)
PUBLIC_DER_PREFIX = bytes.fromhex("302a300506032b6570032100")

VERIFIED = "verified"
MISSING_SIGNATURE = "missing-signature"
INVALID_SIGNATURE = "invalid-signature"
UNKNOWN_KEY = "unknown-key"
TAMPERED_MANIFEST = "tampered-manifest"
PATH_ESCAPE = "path-escape"
INVALID_KEY_SOURCE = "invalid-key-source"
MALFORMED_MANIFEST = "malformed-manifest"
MALFORMED_ENVELOPE = "malformed-envelope"
UNSUPPORTED_VERSION = "unsupported-version"
OVERSIZED = "oversized"
IO_FAILURE = "io-failure"

DECISIONS: FrozenSet[str] = frozenset({
    VERIFIED, MISSING_SIGNATURE, INVALID_SIGNATURE, UNKNOWN_KEY,
    TAMPERED_MANIFEST, PATH_ESCAPE, INVALID_KEY_SOURCE, MALFORMED_MANIFEST,
    MALFORMED_ENVELOPE, UNSUPPORTED_VERSION, OVERSIZED, IO_FAILURE,
})

ENVELOPE_FIELDS = frozenset({
    "version", "algorithm", "key_id", "manifest_sha256", "signature",
})


class GateError(ValueError):
    """A bounded refusal with a pinned decision, never a raw parse crash."""

    def __init__(self, decision: str) -> None:
        super().__init__(decision)
        self.decision = decision


@dataclass(frozen=True)
class Verification:
    """Immutable verdict. No free text, so no secret can leak through it."""

    decision: str

    def __post_init__(self) -> None:
        if self.decision not in DECISIONS:
            raise GateError(INVALID_KEY_SOURCE)

    @property
    def authorizes(self) -> bool:
        """True only for a verified signature; every refusal fails closed."""
        return self.decision == VERIFIED


@dataclass(frozen=True)
class Envelope:
    """Parsed detached signature sidecar. Inert data, never executed."""

    key_id: str
    manifest_sha256: str
    signature: bytes
    version: int = SCHEMA_VERSION


@dataclass(frozen=True)
class Keyring:
    """Host-owned public keys, indexed by the SHA-256 of the raw key bytes."""

    keys: Dict[str, bytes]

    def get(self, key_id: object) -> Optional[bytes]:
        if type(key_id) is not str:
            return None
        return self.keys.get(key_id)


# ---------------------------------------------------------------------------
# Ed25519 (RFC 8032) verify, dependency free. Public data only: no private
# key, seed or secret is ever handled by this module.
# ---------------------------------------------------------------------------

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)
_IDENTITY = (0, 1, 1, 0)


def _recover_x(y: int, sign: int) -> Optional[int]:
    if y >= _P:
        return None
    denominator = (_D * y * y + 1) % _P
    xx = ((y * y - 1) * pow(denominator, _P - 2, _P)) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _SQRT_M1) % _P
    if (x * x - xx) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    if x == 0 and sign == 1:
        return None
    return x


def _base_point():
    y = (4 * pow(5, _P - 2, _P)) % _P
    x = _recover_x(y, 0)
    assert x is not None
    return (x, y, 1, (x * y) % _P)


_BASE = _base_point()


def _add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * _D * t1 * t2) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _mul(point, scalar: int):
    result = _IDENTITY
    addend = point
    while scalar:
        if scalar & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        scalar >>= 1
    return result


def _decode(data: bytes):
    if type(data) is not bytes or len(data) != 32:
        return None
    raw = int.from_bytes(data, "little")
    sign = raw >> 255
    y = raw & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _P)


def _affine(point):
    x, y, z, _ = point
    inverse = pow(z, _P - 2, _P)
    return ((x * inverse) % _P, (y * inverse) % _P)


def verify_signature(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Return True only for a valid Ed25519 signature over *message*.

    Uses the cofactored check from RFC 8032 section 5.1.7: [8][S]B must equal
    [8]R + [8][h]A. Invalid encodings and non-canonical scalars return False.
    """
    if type(public_key) is not bytes or type(message) is not bytes:
        return False
    if type(signature) is not bytes or len(signature) != 64:
        return False
    public = _decode(public_key)
    encoded_r = signature[:32]
    r_point = _decode(encoded_r)
    if public is None or r_point is None:
        return False
    scalar_s = int.from_bytes(signature[32:], "little")
    if scalar_s >= _L:
        return False
    digest = hashlib.sha512(encoded_r + public_key + message).digest()
    scalar_h = int.from_bytes(digest, "little") % _L
    left = _mul(_BASE, scalar_s)
    right = _add(r_point, _mul(public, scalar_h))
    return _affine(_mul(left, 8)) == _affine(_mul(right, 8))


# ---------------------------------------------------------------------------
# Strict, bounded parsing. Every malformed input has a pinned decision.
# ---------------------------------------------------------------------------

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GateError(MALFORMED_ENVELOPE)
        result[key] = value
    return result


def _no_constant(value):
    raise GateError(MALFORMED_ENVELOPE)


def parse_envelope(data: object) -> Envelope:
    if type(data) is not bytes:
        raise GateError(MALFORMED_ENVELOPE)
    if not data:
        raise GateError(MISSING_SIGNATURE)
    if len(data) > MAX_ENVELOPE_BYTES:
        raise GateError(OVERSIZED)
    try:
        document = json.loads(data.decode("utf-8"),
                              object_pairs_hook=_unique_object,
                              parse_constant=_no_constant)
    except (UnicodeError, ValueError) as exc:
        raise GateError(MALFORMED_ENVELOPE) from exc
    if not isinstance(document, dict) or document.keys() != ENVELOPE_FIELDS:
        raise GateError(MALFORMED_ENVELOPE)
    if type(document["version"]) is not int or document["version"] != SCHEMA_VERSION:
        raise GateError(UNSUPPORTED_VERSION)
    if document["algorithm"] != ALGORITHM:
        raise GateError(UNSUPPORTED_VERSION)
    for field in ("key_id", "manifest_sha256"):
        value = document[field]
        if type(value) is not str or not HEX64.fullmatch(value):
            raise GateError(MALFORMED_ENVELOPE)
    encoded = document["signature"]
    if type(encoded) is not str:
        raise GateError(MALFORMED_ENVELOPE)
    try:
        signature = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (UnicodeError, binascii.Error, ValueError) as exc:
        raise GateError(MALFORMED_ENVELOPE) from exc
    if len(signature) != 64:
        raise GateError(MALFORMED_ENVELOPE)
    return Envelope(document["key_id"], document["manifest_sha256"], signature)


def _parse_manifest(data: object) -> str:
    if type(data) is not bytes:
        raise GateError(MALFORMED_MANIFEST)
    if len(data) > MAX_MANIFEST_BYTES:
        raise GateError(OVERSIZED)
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise GateError(MALFORMED_MANIFEST) from exc
    if not isinstance(document, dict):
        raise GateError(MALFORMED_MANIFEST)
    pack_id = document.get("id")
    version = document.get("manifest_version")
    if (type(pack_id) is not str or len(pack_id) > 128
            or not PACK_ID.fullmatch(pack_id)
            or type(version) is not int or version != SCHEMA_VERSION):
        raise GateError(MALFORMED_MANIFEST)
    return pack_id


def signing_payload(manifest_bytes: bytes, pack_id: str) -> bytes:
    """Canonical statement authenticated by the signer."""
    digest = hashlib.sha256(manifest_bytes).hexdigest().encode("ascii")
    return DOMAIN + b"\nid=" + pack_id.encode("ascii") + b"\nmanifest_sha256=" + digest + b"\n"


def _public_key_from_pem(data: bytes) -> bytes:
    try:
        text = data.decode("ascii")
        lines = text.splitlines()
        while lines and not lines[-1].strip():
            lines.pop()
        if (len(lines) != 3
                or lines[0] != "-----BEGIN PUBLIC KEY-----"
                or lines[2] != "-----END PUBLIC KEY-----"):
            raise GateError(INVALID_KEY_SOURCE)
        der = base64.b64decode(lines[1].encode("ascii"), validate=True)
    except (UnicodeError, binascii.Error, ValueError) as exc:
        raise GateError(INVALID_KEY_SOURCE) from exc
    if not der.startswith(PUBLIC_DER_PREFIX) or len(der) != len(PUBLIC_DER_PREFIX) + 32:
        raise GateError(INVALID_KEY_SOURCE)
    key = der[len(PUBLIC_DER_PREFIX):]
    if _decode(key) is None:
        raise GateError(INVALID_KEY_SOURCE)
    return key


def load_keyring(directory) -> Keyring:
    """Load real public keys from a bounded, symlink-free host directory."""
    message = "keyring must be a real directory"
    try:
        require_real_path_components(directory, message)
    except PackValidationError as exc:
        raise GateError(PATH_ESCAPE) from exc
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise GateError(PATH_ESCAPE)
    try:
        # Bounded before sorting: a hostile keyring directory must not make
        # this gate materialize an unbounded directory listing.
        entries = sorted(islice(root.iterdir(), MAX_KEYRING_ENTRIES + 1))
    except OSError as exc:
        raise GateError(PATH_ESCAPE) from exc
    if len(entries) > MAX_KEYRING_ENTRIES:
        raise GateError(OVERSIZED)
    keys: Dict[str, bytes] = {}
    anchor = os.path.realpath(os.fspath(root))
    for entry in entries:
        if entry.is_symlink():
            raise GateError(PATH_ESCAPE)
        if not entry.is_file():
            raise GateError(INVALID_KEY_SOURCE)
        try:
            resolved = os.path.realpath(os.fspath(entry))
            if os.path.commonpath((anchor, resolved)) != anchor:
                raise GateError(PATH_ESCAPE)
            if entry.stat().st_size > MAX_KEY_FILE_BYTES:
                raise GateError(OVERSIZED)
            data = entry.read_bytes()
        except OSError as exc:
            raise GateError(INVALID_KEY_SOURCE) from exc
        key = _public_key_from_pem(data)
        keys[hashlib.sha256(key).hexdigest()] = key
    return Keyring(keys)


def verify(manifest_bytes, envelope_bytes, keyring, *, declared_trust=None) -> Verification:
    """Return a fail-closed verdict. ``declared_trust`` never grants access.

    The caller's ``--trust`` value is accepted only so a CLI can pass it
    through for diagnostics; it is intentionally absent from every decision.
    The key source must be a real host directory path: a caller-constructed
    ``Keyring`` object is refused, because injected key material is not a key
    source and would let a signer authorize itself.
    """
    del declared_trust
    try:
        envelope = parse_envelope(envelope_bytes)
        pack_id = _parse_manifest(manifest_bytes)
        if isinstance(keyring, Keyring):
            return Verification(INVALID_KEY_SOURCE)
        os.fspath(keyring)
        keyring = load_keyring(keyring)
    except GateError as exc:
        return Verification(exc.decision)
    except (OSError, TypeError, ValueError) as exc:
        return Verification(INVALID_KEY_SOURCE)
    key = keyring.get(envelope.key_id)
    if key is None:
        return Verification(UNKNOWN_KEY)
    actual_digest = hashlib.sha256(manifest_bytes).hexdigest()
    if not hmac.compare_digest(envelope.manifest_sha256, actual_digest):
        return Verification(TAMPERED_MANIFEST)
    payload = signing_payload(manifest_bytes, pack_id)
    if not verify_signature(key, payload, envelope.signature):
        return Verification(INVALID_SIGNATURE)
    return Verification(VERIFIED)


def _bounded_read(path: object, limit: int) -> bytes:
    with open(os.fspath(path), "rb") as stream:
        return stream.read(limit + 1)


def main(argv=None) -> int:
    """Offline CLI gate. Exit 0 means an authenticated signature, nothing more."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("verify", help="verify a detached manifest signature")
    check.add_argument("--manifest", required=True, help="exact manifest bytes")
    check.add_argument("--envelope", required=True, help="detached signature sidecar")
    check.add_argument("--keyring", required=True, help="host-owned public-key directory")
    check.add_argument("--trust", default=None,
                       help="declared trust claim; accepted but never authorizes")
    args = parser.parse_args(argv)

    try:
        manifest_bytes = _bounded_read(args.manifest, MAX_MANIFEST_BYTES)
    except OSError:
        decision = Verification(IO_FAILURE)
    else:
        try:
            envelope_bytes = _bounded_read(args.envelope, MAX_ENVELOPE_BYTES)
        except OSError:
            envelope_bytes = b""
        decision = verify(manifest_bytes, envelope_bytes, args.keyring,
                          declared_trust=args.trust)

    print("PROVENANCE_DECISION " + decision.decision)
    print("PROVENANCE_AUTHORIZE " + ("yes" if decision.authorizes else "no"))
    return 0 if decision.authorizes else 1


if __name__ == "__main__":
    raise SystemExit(main())
