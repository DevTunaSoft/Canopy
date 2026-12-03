"""Offline tests for the portal URI-opening policy gate.

No portal, socket, browser or Qt runtime is contacted.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.apps.safe_uri_open import (
    DEFAULT_ALLOWED_SCHEMES,
    MAX_URI_BYTES,
    UriDecision,
    UriPolicyError,
    is_permitted_uri,
    validate_open_uri,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "apps"
          / "safe_uri_open.py")
FILE_ALLOWED = frozenset({"file"})


class SafeUriOpenTests(unittest.TestCase):
    def assert_refused(self, uri, reason, schemes=DEFAULT_ALLOWED_SCHEMES):
        decision = validate_open_uri(uri, schemes)
        self.assertIsInstance(decision, UriDecision)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, reason)
        self.assertEqual(decision.normalized, "")
        if type(uri) is str and uri:
            self.assertNotIn(uri, repr(decision))
        return decision

    def test_accepts_bounded_common_requests(self):
        cases = (
            "https://example.com/path?q=1#frag",
            "HTTP://Example.com/Path",
            "http://127.0.0.1:8080/status",
            "mailto:user@example.com?subject=Hello%20World",
            "https://example.com/a%2Fb",
        )
        for uri in cases:
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri)
                self.assertTrue(decision.allowed)
                self.assertEqual(decision.reason, "")
                self.assertEqual(decision.scheme, uri.split(":")[0].casefold())
                self.assertEqual(decision.normalized,
                                 decision.scheme + uri[uri.index(":"):])

    def test_script_schemes_are_refused_even_when_explicitly_allowed(self):
        cases = ("javascript:alert(1)", "JavaScript:alert(document.cookie)",
                 "data:text/html,<script>alert(1)</script>",
                 "vbscript:msgbox(1)")
        for uri in cases:
            with self.subTest(uri=uri):
                self.assert_refused(uri, "scheme_not_allowed")
                self.assert_refused(uri, "scheme_not_allowed",
                                    frozenset({uri.split(":")[0].casefold()}))

    def test_file_is_refused_by_default(self):
        decision = self.assert_refused("file:///etc/passwd", "scheme_not_allowed")
        self.assertEqual(decision.scheme, "file")

    def test_file_traversal_is_refused_even_when_file_is_allowed(self):
        for uri in ("file:///home/user/../../etc/shadow",
                    "file:///etc/%2e%2e/passwd",
                    "file:///etc/%252e%252e/passwd"):
            with self.subTest(uri=uri):
                self.assert_refused(uri, "path_traversal", FILE_ALLOWED)
        self.assert_refused(r"file:///C:\Windows\System32\config", "backslash",
                            FILE_ALLOWED)
        self.assert_refused("https://example.com/a/../b", "path_traversal")
        allowed = validate_open_uri("file:///safe/path/note.txt", FILE_ALLOWED)
        self.assertTrue(allowed.allowed)
        self.assertEqual(allowed.scheme, "file")

    def test_malformed_requests_are_refused_with_stable_reasons(self):
        cases = (
            ("", "empty"),
            ("   ", "whitespace"),
            (" https://example.com", "whitespace"),
            ("https://example.com/a b", "whitespace"),
            ("https://example.com\r\nX-Evil: 1", "control_character"),
            ("https://example.com/\x00", "control_character"),
            ("//example.com/path", "missing_scheme"),
            ("../etc/passwd", "missing_scheme"),
            ("ht^tp://example.com", "missing_scheme"),
            ("1http://example.com", "missing_scheme"),
            ("https://example.com/%ZZ", "invalid_percent_encoding"),
            ("https://example.com/%2", "invalid_percent_encoding"),
            ("https://example.com/%", "invalid_percent_encoding"),
            ("https://user:secret@example.com/", "credentials"),
            ("https://example.com:notaport/", "invalid_port"),
            ("https:///path", "invalid_authority"),
            (b"https://example.com", "invalid_type"),
            (None, "invalid_type"),
            (5, "invalid_type"),
            ("\ud800", "invalid_encoding"),
            ("https://example.com/" + "a" * MAX_URI_BYTES, "too_long"),
        )
        for uri, reason in cases:
            with self.subTest(uri=repr(uri)[:48]):
                self.assert_refused(uri, reason)

    def test_allowlist_is_explicit_frozen_and_bounded(self):
        self.assert_refused("https://example.com", "scheme_not_allowed",
                            frozenset({"mailto"}))
        for bad in ("https", set(), frozenset(), frozenset({"123"}),
                    frozenset("s%d" % index for index in range(20))):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(UriPolicyError):
                    validate_open_uri("https://example.com", bad)

    def test_boolean_wrapper_matches_the_decision(self):
        self.assertTrue(is_permitted_uri("https://example.com"))
        self.assertFalse(is_permitted_uri("javascript:alert(1)"))
        self.assertFalse(is_permitted_uri("file:///etc/passwd"))

    def test_decision_is_immutable_and_self_consistent(self):
        decision = validate_open_uri("https://example.com")
        with self.assertRaises(FrozenInstanceError):
            decision.allowed = False
        with self.assertRaises(UriPolicyError):
            UriDecision(False, "", "", "")
        with self.assertRaises(UriPolicyError):
            UriDecision(True, "https", "https://x", "reason")
        with self.assertRaises(UriPolicyError):
            UriDecision(True, "https", "http://x")

    def test_source_has_no_network_process_or_polling_hooks(self):
        code = MODULE.read_text(encoding="utf-8")
        for forbidden in ("import socket", "import subprocess", "urlopen",
                          "import requests", "QTimer", "time.sleep", "Thread(",
                          "Popen", "os.system", "while True", "open("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code)


if __name__ == "__main__":
    unittest.main()
