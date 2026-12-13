"""Offline unit tests for the untrusted URI scheme gate (task c100).

Pure-Python, platform-independent checks. No Qt, no Mint, no process launch,
no network. These tests prove the validator logic, NOT a wired desktop.
"""
import unittest

from canopy_features.security.untrusted_uri_schemes import (
    DEFAULT_ALLOWED_SCHEMES,
    MAX_URI_CHARS,
    UntrustedUriError,
    is_permitted_uri,
    validate_uri_intent,
)


class PermittedSchemeTests(unittest.TestCase):
    def test_default_allowlist_is_conservative(self):
        self.assertEqual(DEFAULT_ALLOWED_SCHEMES,
                         frozenset({"http", "https", "mailto"}))

    def test_https_is_permitted_and_returns_lowercase_scheme(self):
        self.assertEqual(validate_uri_intent("https://example.com/page?q=1"),
                         "https")

    # One row per former sibling method; the label is that method's name.
    PERMITTED_SCHEME_ROWS_CASES = (
        # label, expected, v1, expected2, v3
        ('test_http_and_mailto_are_permitted', 'http', 'http://example.com', 'mailto', 'mailto:user@example.com'),
        ('test_scheme_case_is_normalised', 'https', 'HTTPS://example.com', 'mailto', 'MaIlTo:user@example.com'),
    )

    def test_permitted_scheme_rows(self):
        for label, expected, v1, expected2, v3 in self.PERMITTED_SCHEME_ROWS_CASES:
            with self.subTest(label):
                self.assertEqual(validate_uri_intent(v1), expected)
                self.assertEqual(validate_uri_intent(v3), expected2)

    def test_query_and_fragment_characters_are_allowed(self):
        uri = "https://example.com/a?x=1&y=2#frag%20ment"
        self.assertEqual(validate_uri_intent(uri), "https")

    def test_custom_allowlist_changes_the_decision(self):
        self.assertEqual(validate_uri_intent("ftp://host/x", allowed={"ftp"}),
                         "ftp")
        with self.assertRaises(UntrustedUriError):
            validate_uri_intent("https://example.com", allowed={"ftp"})

    def test_boolean_wrapper_matches_validator(self):
        self.assertTrue(is_permitted_uri("https://example.com"))
        self.assertFalse(is_permitted_uri("javascript:alert(1)"))
        self.assertFalse(is_permitted_uri("https://x\njavascript:alert(1)"))


class JavascriptSchemeTests(unittest.TestCase):
    """Explicitly exercise the javascript scheme and its obfuscations."""

    def test_javascript_is_rejected(self):
        for uri in ("javascript:alert(1)", "JAVASCRIPT:alert(1)",
                    "JavaScript:alert(1)", "javascript:",
                    "javascript:void(0)//https://example.com"):
            with self.subTest(uri=uri):
                with self.assertRaises(UntrustedUriError):
                    validate_uri_intent(uri)

    def test_javascript_with_leading_control_or_space_is_rejected(self):
        for uri in (" javascript:alert(1)", "\tjavascript:alert(1)",
                    "\njavascript:alert(1)", " java\nscript:alert(1)"):
            with self.subTest(uri=uri):
                with self.assertRaises(UntrustedUriError):
                    validate_uri_intent(uri)

    # One row per former sibling method; the label is that method's name.
    JAVASCRIPT_SCHEME_ROWS_CASES = (
        # label, v0
        # Fullwidth Latin letters and a fullwidth colon must not parse.
        ('test_unicode_lookalike_javascript_is_rejected', 'ｊａｖａｓｃｒｉｐｔ：alert(1)'),
        # No literal ':' before the payload means no valid scheme.
        ('test_encoded_colon_does_not_become_a_scheme', 'javascript%3Aalert(1)'),
    )

    def test_javascript_scheme_rows(self):
        for label, v0 in self.JAVASCRIPT_SCHEME_ROWS_CASES:
            with self.subTest(label):
                self.assertFalse(is_permitted_uri(v0))

    def test_other_dangerous_schemes_are_rejected(self):
        for uri in ("data:text/html,<script>alert(1)</script>",
                    "vbscript:msgbox(1)", "file:///etc/passwd",
                    "about:blank", "chrome://settings"):
            with self.subTest(uri=uri):
                self.assertFalse(is_permitted_uri(uri))


class NewlinePayloadTests(unittest.TestCase):
    """Explicitly exercise CRLF and Unicode newline smuggling."""

    def test_trailing_newline_after_permitted_scheme_is_rejected(self):
        for uri in ("https://example.com\n", "https://example.com\r\n",
                    "https://example.com\njavascript:alert(1)",
                    "https://example.com\r\nSet-Cookie: sid=1"):
            with self.subTest(uri=uri):
                with self.assertRaises(UntrustedUriError):
                    validate_uri_intent(uri)

    def test_leading_newline_is_rejected(self):
        for uri in ("\nhttps://example.com", "\r\nhttps://example.com"):
            with self.subTest(uri=uri):
                self.assertFalse(is_permitted_uri(uri))

    def test_newline_inside_host_is_rejected(self):
        self.assertFalse(is_permitted_uri("https://exa\nmple.com"))

    def test_nul_tab_and_unicode_separators_are_rejected(self):
        for uri in ("https://example.com\x00.evil",
                    "https://example.com\t.evil",
                    "https://example.com\u2028javascript:alert(1)",
                    "https://example.com\u2029x",
                    "https://example.com\u200b.evil"):
            with self.subTest(uri=uri):
                self.assertFalse(is_permitted_uri(uri))


class MalformedIntentTests(unittest.TestCase):

    # One row per former sibling method; the label is that method's name.
    MALFORMED_SCHEME_ROWS_CASES = (
        # label, v0, v1, v2, v3, v4
        ('test_empty_and_schemeless_uris_are_rejected', '', 'example.com/path', '//example.com/path', '/etc/passwd', ':https://example.com'),
        ('test_malformed_scheme_is_rejected', '1http://example.com', 'ht tp://example.com', 'http+evil://example.com:', '++://example.com', 'http@example.com'),
    )

    def test_malformed_scheme_rows(self):
        for label, v0, v1, v2, v3, v4 in self.MALFORMED_SCHEME_ROWS_CASES:
            with self.subTest(label):
                for uri in (v0, v1, v2, v3, v4):
                    with self.subTest(uri=uri):
                        self.assertFalse(is_permitted_uri(uri))

    def test_non_string_types_are_rejected(self):
        for uri in (None, 123, b"https://example.com", ["https://example.com"]):
            with self.subTest(uri=uri):
                with self.assertRaises(UntrustedUriError):
                    validate_uri_intent(uri)

    def test_oversized_uri_is_rejected(self):
        self.assertFalse(is_permitted_uri("https://example.com/" + "a" * MAX_URI_CHARS))
        self.assertEqual(validate_uri_intent("https://x/" + "a" * 10), "https")

    def test_invalid_allowlist_fails_closed(self):
        for allowed in ("https", ["javascript"], ["https", "bad scheme"],
                        ["https", 5]):
            with self.subTest(allowed=allowed):
                with self.assertRaises(UntrustedUriError):
                    validate_uri_intent("https://example.com", allowed=allowed)

    def test_error_message_does_not_echo_input(self):
        marker = "SECRET_PAYLOAD_MARKER"
        with self.assertRaises(UntrustedUriError) as ctx:
            validate_uri_intent("javascript:" + marker)
        self.assertNotIn(marker, str(ctx.exception))


class OtherCategoryBoundaryTests(unittest.TestCase):
    """Unicode 'Other' categories must fail closed, not yield a safe scheme.

    Surrogates (Cs), unassigned/noncharacters (Cn) and private-use code
    points (Co) are not valid URI content. The gate previously scanned only
    Cc/Cf/Zl/Zp/Zs, so a lone surrogate in the authority or path was
    classified as a permitted https URI; encoding that string downstream
    then raised a raw UnicodeEncodeError instead of a controlled denial.
    """

    @staticmethod
    def _label(uri):
        return uri.encode("unicode_escape").decode("ascii")

    # One row per former sibling method; the label is that method's name.
    UNASSIGNED_AND_PRIVATE_USE_ROWS_CASES = (
        # label, v0, v1, v2
        ('test_lone_surrogate_in_authority_or_path_is_rejected', 'https://exa\ud800mple.com', 'https://example.com/\ud800', 'https://example.com/?x=\udfff'),
        ('test_unassigned_private_use_and_noncharacter_are_rejected', 'https://example.com/\u0378', 'https://example.com/\ue000', 'https://example.com/\ufffe'),
    )

    def test_unassigned_and_private_use_rows(self):
        for label, v0, v1, v2 in self.UNASSIGNED_AND_PRIVATE_USE_ROWS_CASES:
            with self.subTest(label):
                for uri in (v0, v1, v2):
                    with self.subTest(uri=self._label(uri)):
                        with self.assertRaises(UntrustedUriError):
                            validate_uri_intent(uri)
                        self.assertFalse(is_permitted_uri(uri))

    def test_combining_mark_is_not_over_rejected(self):
        # Mn is not an 'Other' category; keep ordinary content permitted.
        self.assertEqual(validate_uri_intent("https://example.com/\u0301"),
                         "https")


class WrongTypeAllowlistTests(unittest.TestCase):
    """Wrong-type ``allowed`` values must fail closed, never claim "safe".

    ``allowed`` is host-owned configuration required to be a collection of
    scheme strings. A mapping is the wrong type here: ``tuple(mapping)``
    yields only the KEYS, so a scheme whose value is explicitly ``False``
    (disabled) is silently promoted into the allowlist and produces a false
    "permitted" decision. Likewise, a container that fails while being
    materialised must not leak a raw exception past the boolean wrapper.
    """

    def test_mapping_allowlist_cannot_permit_a_disabled_scheme(self):
        # "javascript" is present as a KEY but explicitly disabled by value.
        allowed = {"javascript": False}
        with self.assertRaises(UntrustedUriError):
            validate_uri_intent("javascript:alert(1)", allowed=allowed)
        self.assertFalse(is_permitted_uri("javascript:alert(1)", allowed=allowed))

    def test_mapping_allowlist_is_rejected_for_ordinary_schemes(self):
        # Even a benign mapping must be rejected: its type breaks the contract.
        with self.assertRaises(UntrustedUriError):
            validate_uri_intent("https://example.com", allowed={"https": True})
        self.assertFalse(is_permitted_uri("https://example.com",
                                          allowed={"https": True}))

    def test_iteration_failure_is_translated_to_domain_error(self):
        class BrokenIterable:
            def __iter__(self):
                raise RuntimeError("iteration failed")

        with self.assertRaises(UntrustedUriError):
            validate_uri_intent("https://example.com", allowed=BrokenIterable())
        # The boolean convenience wrapper must never leak a raw exception.
        self.assertFalse(is_permitted_uri("https://example.com",
                                          allowed=BrokenIterable()))


if __name__ == "__main__":
    unittest.main()
