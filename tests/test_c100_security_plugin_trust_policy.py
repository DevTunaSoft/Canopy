"""Offline unit tests for non-executing extension integrity contracts.

In-memory bytes only. No Shell Pack or QML is loaded, no background work
starts, and no Linux Mint session or compiled Qt binary is touched.
"""
import hashlib
import unittest

from canopy_features.security import plugin_trust_policy as trust

SIGNER = "canopy-official"
PAYLOAD = b"extension bytes, treated strictly as data"


class Exploding:
    """Object whose dunders raise if verification tries to run user code."""

    def __len__(self):
        raise AssertionError("verify must not length-check arbitrary objects")

    def __eq__(self, other):
        raise AssertionError("verify must not compare arbitrary objects")

    def __hash__(self):
        raise AssertionError("verify must not hash arbitrary objects")


class PluginTrustTests(unittest.TestCase):
    def setUp(self):
        self.policy = trust.TrustPolicy((SIGNER, "partner-signer"))

    def test_pin_and_accept(self):
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        self.assertEqual(contract.version, trust.CONTRACT_VERSION)
        self.assertEqual(contract.sha256, hashlib.sha256(PAYLOAD).hexdigest())
        result = trust.verify(contract, self.policy, SIGNER, PAYLOAD)
        self.assertEqual(result.decision, trust.ACCEPTED)
        self.assertTrue(result.accepted)

    def test_unknown_signer_is_rejected(self):
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        result = trust.verify(contract, self.policy, "rogue-signer", PAYLOAD)
        self.assertEqual(result.decision, trust.UNKNOWN_SIGNER)
        self.assertFalse(result.accepted)

    def test_known_but_mismatched_signer_is_rejected(self):
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        result = trust.verify(contract, self.policy, "partner-signer", PAYLOAD)
        self.assertEqual(result.decision, trust.SIGNER_MISMATCH)
        self.assertFalse(result.accepted)

    def test_contract_signer_outside_the_policy_is_unknown(self):
        contract = trust.pin("com.example.clock", "unlisted-signer", PAYLOAD)
        result = trust.verify(contract, self.policy, "unlisted-signer", PAYLOAD)
        self.assertEqual(result.decision, trust.UNKNOWN_SIGNER)

    def test_mismatched_digest_is_rejected(self):
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        result = trust.verify(contract, self.policy, SIGNER, PAYLOAD + b"tampered")
        self.assertEqual(result.decision, trust.DIGEST_MISMATCH)
        self.assertFalse(result.accepted)

    def test_payload_is_data_only(self):
        code = b"import os\nos.system('echo executed')\n"
        contract = trust.pin("com.example.clock", SIGNER, code)
        self.assertEqual(contract.sha256, hashlib.sha256(code).hexdigest())
        self.assertTrue(trust.verify(contract, self.policy, SIGNER, code).accepted)
        self.assertEqual(
            trust.verify(contract, self.policy, SIGNER, code + b"x").decision,
            trust.DIGEST_MISMATCH)

    def test_decisions_are_closed_and_verification_is_frozen(self):
        self.assertEqual(len(trust.DECISIONS), 8)
        with self.assertRaises(trust.ContractError):
            trust.Verification("maybe")
        result = trust.Verification(trust.ACCEPTED)
        with self.assertRaises(Exception):
            result.decision = trust.UNKNOWN_SIGNER


class PluginTrustRefusalTests(unittest.TestCase):
    def setUp(self):
        self.policy = trust.TrustPolicy((SIGNER,))

    def test_oversized_artifacts_are_refused_on_both_paths(self):
        big = b"x" * (trust.MAX_ARTIFACT_BYTES + 1)
        with self.assertRaisesRegex(trust.ContractError, "size bound"):
            trust.pin("com.example.clock", SIGNER, big)
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        self.assertEqual(
            trust.verify(contract, self.policy, SIGNER, big).decision,
            trust.OVERSIZED_ARTIFACT)

    def test_non_bytes_artifacts_and_arbitrary_objects_are_refused(self):
        with self.assertRaises(trust.ContractError):
            trust.pin("com.example.clock", SIGNER, "text, not bytes")
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        for observation in (Exploding(), bytearray(PAYLOAD), None):
            with self.subTest(observation=type(observation).__name__):
                self.assertEqual(
                    trust.verify(contract, self.policy, SIGNER,
                                 observation).decision,
                    trust.INVALID_OBSERVATION)
        self.assertEqual(
            trust.verify(contract, self.policy, Exploding(), PAYLOAD).decision,
            trust.INVALID_OBSERVATION)

    def test_malformed_contract_or_policy_is_refused(self):
        contract = trust.pin("com.example.clock", SIGNER, PAYLOAD)
        self.assertEqual(
            trust.verify(object(), self.policy, SIGNER, PAYLOAD).decision,
            trust.MALFORMED_CONTRACT)
        self.assertEqual(
            trust.verify(contract, object(), SIGNER, PAYLOAD).decision,
            trust.MALFORMED_CONTRACT)

    def test_contract_fields_are_validated(self):
        digest = trust.pin("com.example.clock", SIGNER, PAYLOAD).sha256
        cases = {
            "bad-extension-id": lambda: trust.IntegrityContract(
                "BAD_ID", SIGNER, digest),
            "short-extension-id": lambda: trust.IntegrityContract(
                "com.example", SIGNER, digest),
            "bad-signer": lambda: trust.IntegrityContract(
                "com.example.clock", "Bad Signer", digest),
            "bad-digest": lambda: trust.IntegrityContract(
                "com.example.clock", SIGNER, "not-a-digest"),
            "bad-version": lambda: trust.IntegrityContract(
                "com.example.clock", SIGNER, digest, version=2),
        }
        for name, call in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(trust.ContractError):
                    call()

    def test_trust_policy_requires_a_bounded_clean_tuple(self):
        with self.assertRaises(trust.ContractError):
            trust.TrustPolicy([SIGNER])
        with self.assertRaises(trust.ContractError):
            trust.TrustPolicy((SIGNER, SIGNER))
        with self.assertRaises(trust.ContractError):
            trust.TrustPolicy(("Bad Signer",))
        with self.assertRaises(trust.ContractError):
            trust.TrustPolicy(tuple("signer-%d" % index
                                    for index in range(trust.MAX_TRUSTED_SIGNERS + 1)))

    def test_module_never_imports_or_opens_anything(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/security/plugin_trust_policy.py").read_text()
        docstring = ast.get_docstring(ast.parse(source)) or ""
        code = source.replace(docstring, "")
        for token in ("importlib", "subprocess", "socket", "exec(", "eval(",
                      "open(", "__import__", "import os"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
