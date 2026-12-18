"""Fail-closed cryptographic provenance gate for community shell packs.

The fixtures use real Ed25519 keys and signatures produced by OpenSSL through
``run_bounded``; no mock and no caller assertion can satisfy the signature
check. RFC 8032 vector 1 is the independent correctness oracle for the
verifier primitive, so a self-consistent but wrong implementation cannot pass.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from tests.test_c100_subprocess_bounds import run_bounded

DOMAIN = b"canopy-shell-pack-provenance-v1"
OPENSSL = shutil.which("openssl") or "openssl"
PACK_ID = "io.canopy.community.demo"

# RFC 8032, section 7.1, test vector 1 (public data, not a secret).
RFC_PUBLIC = (
    "d75a980182b10ab7d54bfed3c964073a"
    "0ee172f3daa62325af021a68f707511a"
)
RFC_SIGNATURE = (
    "e5564300c360ac729086e2cc806e828a"
    "84877f1eb8e5d974d873e0652249015"
    "55fb8821590a33bacc61e39701cf9b46"
    "bd25bf5f0595bbe24655141438e7a100b"
)


def signing_payload(manifest: bytes, pack_id: str) -> bytes:
    """Independent reconstruction of the bytes the signer authenticates."""
    return (DOMAIN + b"\nid=" + pack_id.encode("ascii") + b"\n"
            + b"manifest_sha256=" + hashlib.sha256(manifest).hexdigest().encode("ascii")
            + b"\n")


def public_key_from_pem(path: Path) -> bytes:
    lines = path.read_bytes().splitlines()
    der = base64.b64decode(b"".join(lines[1:-1]), validate=True)
    prefix = bytes.fromhex("302a300506032b6570032100")
    assert der.startswith(prefix) and len(der) == len(prefix) + 32
    return der[len(prefix):]


class _Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.keyring = self.work / "keys"
        self.keyring.mkdir()
        self.manifest_bytes = json.dumps(
            {"id": PACK_ID, "manifest_version": 1, "name": "Demo"},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        self.private = self.work / "issuer.pem"
        self._run(["genpkey", "-algorithm", "ED25519", "-out", str(self.private)])
        published = self.work / "issuer.pub.pem"
        self._run(["pkey", "-in", str(self.private), "-pubout", "-out", str(published)])
        self.public = public_key_from_pem(published)
        self.key_id = hashlib.sha256(self.public).hexdigest()
        shutil.copyfile(published, self.keyring / "issuer.pem")

    def _run(self, args, *, label="openssl"):
        result = run_bounded([OPENSSL, *args], timeout=30, label=label)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def signature(self, payload):
        message = self.work / "payload.bin"
        message.write_bytes(payload)
        signature = self.work / "payload.sig"
        self._run(["pkeyutl", "-sign", "-inkey", str(self.private), "-rawin",
                   "-in", str(message), "-out", str(signature)])
        return signature.read_bytes()

    def envelope_bytes(self, manifest=None, signature=None, key_id=None):
        manifest = self.manifest_bytes if manifest is None else manifest
        signature = self.signature(signing_payload(manifest, PACK_ID)) if signature is None else signature
        key_id = self.key_id if key_id is None else key_id
        return json.dumps({
            "version": 1,
            "algorithm": "ed25519",
            "key_id": key_id,
            "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
            "signature": base64.b64encode(signature).decode("ascii"),
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def verify(self, manifest=None, envelope=None, trust=None, keyring=None):
        from canopy_features.security import pack_provenance as mod
        return mod.verify(
            self.manifest_bytes if manifest is None else manifest,
            self.envelope_bytes() if envelope is None else envelope,
            self.keyring if keyring is None else keyring,
            declared_trust=trust,
        )

    def cli(self, envelope_path, trust=None):
        root = Path(__file__).resolve().parents[1]
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(root)
        argv = [sys.executable, "-m", "canopy_features.security.pack_provenance",
                "verify", "--manifest", str(self.work / "manifest.json"),
                "--envelope", str(envelope_path), "--keyring", str(self.keyring)]
        if trust is not None:
            argv += ["--trust", trust]
        return run_bounded(argv, timeout=90, cwd=str(root), env=environment,
                           label="provenance gate CLI")


class ProvenanceCryptoTests(unittest.TestCase):
    def test_rfc8032_vector_verifies_and_tampered_message_does_not(self):
        from canopy_features.security.pack_provenance import verify_signature
        public = bytes.fromhex(RFC_PUBLIC)
        signature = bytes.fromhex(RFC_SIGNATURE)
        self.assertTrue(verify_signature(public, b"", signature))
        self.assertFalse(verify_signature(public, b"tampered", signature))


class ProvenanceAcceptTests(_Fixture):
    def test_real_signature_from_keyring_authorizes_regardless_of_declared_trust(self):
        decision = self.verify(trust="third-party")
        self.assertTrue(decision.authorizes)
        self.assertEqual(decision.decision, "verified")

    def test_declared_first_party_claim_does_not_replace_signature_check(self):
        decision = self.verify(trust="first-party")
        self.assertTrue(decision.authorizes)
        self.assertEqual(decision.decision, "verified")


class ProvenanceRefusalTests(_Fixture):
    def test_caller_constructed_keyring_cannot_authorize(self):
        from canopy_features.security.pack_provenance import Keyring
        private = self.work / "attacker.pem"
        self._run(["genpkey", "-algorithm", "ED25519", "-out", str(private)])
        published = self.work / "attacker.pub.pem"
        self._run(["pkey", "-in", str(private), "-pubout", "-out", str(published)])
        attacker_key = public_key_from_pem(published)
        attacker_id = hashlib.sha256(attacker_key).hexdigest()
        message = self.work / "attacker-payload.bin"
        message.write_bytes(signing_payload(self.manifest_bytes, PACK_ID))
        signature = self.work / "attacker.sig"
        self._run(["pkeyutl", "-sign", "-inkey", str(private), "-rawin",
                   "-in", str(message), "-out", str(signature)])
        envelope = self.envelope_bytes(signature=signature.read_bytes(),
                                       key_id=attacker_id)
        injected = Keyring({attacker_id: attacker_key})
        decision = self.verify(envelope=envelope, keyring=injected)
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "invalid-key-source")

    def test_missing_signature_never_authorizes_even_with_asserted_trust(self):
        decision = self.verify(envelope=b"", trust="trusted")
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "missing-signature")

    def test_unknown_key_never_authorizes(self):
        stranger = RFC_PUBLIC
        decision = self.verify(envelope=self.envelope_bytes(key_id=stranger))
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "unknown-key")

    def test_tampered_manifest_fails_closed_before_signature(self):
        tampered = self.manifest_bytes.replace(b"Demo", b"Evil")
        decision = self.verify(manifest=tampered)
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "tampered-manifest")

    def test_signature_mutation_fails_closed_with_matching_digest(self):
        signature = bytearray(self.signature(signing_payload(self.manifest_bytes, PACK_ID)))
        signature[0] ^= 1
        decision = self.verify(envelope=self.envelope_bytes(signature=bytes(signature)))
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "invalid-signature")

    def test_symlinked_keyring_component_fails_closed(self):
        alias = self.work / "alias"
        alias.symlink_to(self.keyring, target_is_directory=True)
        decision = self.verify(keyring=alias)
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "path-escape")

    def test_dotdot_keyring_path_fails_closed(self):
        decision = self.verify(keyring=str(self.keyring / ".." / "keys"))
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "path-escape")

    def test_malformed_envelope_is_refused(self):
        envelope = self.envelope_bytes().replace(b'"algorithm":"ed25519"',
                                                 b'"algorithm":"ed25519","algorithm":"ed25519"')
        decision = self.verify(envelope=envelope, trust="trusted")
        self.assertFalse(decision.authorizes)
        self.assertEqual(decision.decision, "malformed-envelope")


class ProvenanceCliTests(_Fixture):
    def test_cli_authorizes_a_real_signature(self):
        (self.work / "manifest.json").write_bytes(self.manifest_bytes)
        envelope = self.work / "provenance.sig"
        envelope.write_bytes(self.envelope_bytes())
        result = self.cli(envelope, trust="third-party")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PROVENANCE_DECISION verified", result.stdout)
        self.assertIn("PROVENANCE_AUTHORIZE yes", result.stdout)

    def test_cli_asserted_trust_never_authorizes_a_missing_signature(self):
        (self.work / "manifest.json").write_bytes(self.manifest_bytes)
        result = self.cli(self.work / "absent.sig", trust="trusted")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PROVENANCE_DECISION missing-signature", result.stdout)
        self.assertIn("PROVENANCE_AUTHORIZE no", result.stdout)


if __name__ == "__main__":
    unittest.main()
