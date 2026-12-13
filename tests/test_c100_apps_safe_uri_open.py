"""Offline tests for the portal URI-opening policy gate.

No portal, socket, browser or Qt runtime is contacted. The suite has three
layers: the pre-existing vectors, replayed verbatim as a differential pass;
the hardened local mode, one test per refusal code; and the argument-vector
agreement proofs, which show the decision and the returned argv name the same
target.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.apps.safe_uri_open import (
    DEFAULT_ALLOWED_SCHEMES,
    LOCAL_SCHEME,
    MAX_ROOTS,
    MAX_URI_BYTES,
    OPEN_ARGV_PREFIX,
    UriDecision,
    UriPolicyError,
    is_permitted_uri,
    validate_open_uri,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "apps"
          / "safe_uri_open.py")
FILE_ALLOWED = frozenset({"file"})
ROOT = "/home/user"
OTHER_ROOT = "C:/Users/Public"
ROOTS = frozenset({ROOT, OTHER_ROOT})
LOCAL_ALLOWED = frozenset({"file", "http", "https", "mailto"})

# Every refusal code the module can return. A refusal code that is not listed
# here is a new verdict the caller was never told about.
REFUSAL_CODES = frozenset({
    "invalid_type", "empty", "too_long", "invalid_encoding",
    "control_character", "whitespace", "backslash",
    "invalid_percent_encoding", "malformed", "missing_scheme", "invalid_scheme",
    "scheme_not_allowed", "credentials", "invalid_authority", "invalid_port",
    "path_traversal", "unc_path", "outside_root", "file_outside_root",
    "path_escapes_root", "path_not_absolute", "trailing_dot_space",
    "device_name",
})

# Pre-existing behavioural vectors: the verdicts the previous revision pinned.
# Replayed unchanged by test_pre_existing_verdicts_are_replayed.
PRE_EXISTING = (
    # allowed shapes
    ("https://example.com/path?q=1#frag", True, "", DEFAULT_ALLOWED_SCHEMES),
    ("HTTP://Example.com/Path", True, "", DEFAULT_ALLOWED_SCHEMES),
    ("http://127.0.0.1:8080/status", True, "", DEFAULT_ALLOWED_SCHEMES),
    ("mailto:user@example.com?subject=Hello%20World", True, "",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/a%2Fb", True, "", DEFAULT_ALLOWED_SCHEMES),
    # script-bearing schemes, refused even when the caller lists them
    ("javascript:alert(1)", False, "scheme_not_allowed", DEFAULT_ALLOWED_SCHEMES),
    ("JavaScript:alert(document.cookie)", False, "scheme_not_allowed",
     DEFAULT_ALLOWED_SCHEMES),
    ("data:text/html,<script>alert(1)</script>", False, "scheme_not_allowed",
     DEFAULT_ALLOWED_SCHEMES),
    ("vbscript:msgbox(1)", False, "scheme_not_allowed", DEFAULT_ALLOWED_SCHEMES),
    ("javascript:alert(1)", False, "scheme_not_allowed", frozenset({"javascript"})),
    # file scheme, with and without an explicit allowlist
    ("file:///etc/passwd", False, "scheme_not_allowed", DEFAULT_ALLOWED_SCHEMES),
    ("file:///home/user/../../etc/shadow", False, "path_traversal", FILE_ALLOWED),
    ("file:///etc/%2e%2e/passwd", False, "path_traversal", FILE_ALLOWED),
    ("file:///etc/%252e%252e/passwd", False, "path_traversal", FILE_ALLOWED),
    ("file:///C:\\Windows\\System32\\config", False, "backslash", FILE_ALLOWED),
    ("file:///safe/path/note.txt", True, "", FILE_ALLOWED),
    ("https://example.com/a/../b", False, "path_traversal", DEFAULT_ALLOWED_SCHEMES),
    # malformed requests
    ("", False, "empty", DEFAULT_ALLOWED_SCHEMES),
    ("   ", False, "whitespace", DEFAULT_ALLOWED_SCHEMES),
    (" https://example.com", False, "whitespace", DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/a b", False, "whitespace", DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com\r\nX-Evil: 1", False, "control_character",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/\x00", False, "control_character", DEFAULT_ALLOWED_SCHEMES),
    ("//example.com/path", False, "missing_scheme", DEFAULT_ALLOWED_SCHEMES),
    ("../etc/passwd", False, "missing_scheme", DEFAULT_ALLOWED_SCHEMES),
    ("ht^tp://example.com", False, "missing_scheme", DEFAULT_ALLOWED_SCHEMES),
    ("1http://example.com", False, "missing_scheme", DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/%ZZ", False, "invalid_percent_encoding",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/%2", False, "invalid_percent_encoding",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/%", False, "invalid_percent_encoding",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://user:secret@example.com/", False, "credentials",
     DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com:notaport/", False, "invalid_port", DEFAULT_ALLOWED_SCHEMES),
    ("https:///path", False, "invalid_authority", DEFAULT_ALLOWED_SCHEMES),
    (b"https://example.com", False, "invalid_type", DEFAULT_ALLOWED_SCHEMES),
    (None, False, "invalid_type", DEFAULT_ALLOWED_SCHEMES),
    (5, False, "invalid_type", DEFAULT_ALLOWED_SCHEMES),
    ("\ud800", False, "invalid_encoding", DEFAULT_ALLOWED_SCHEMES),
    ("https://example.com/" + "a" * MAX_URI_BYTES, False, "too_long",
     DEFAULT_ALLOWED_SCHEMES),
)


class GateTestBase(unittest.TestCase):
    """Shared assertions; holds no tests of its own."""

    def assert_refused(self, uri, reason, schemes=DEFAULT_ALLOWED_SCHEMES,
                       roots=frozenset()):
        decision = validate_open_uri(uri, schemes, roots)
        self.assertIsInstance(decision, UriDecision)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, reason)
        self.assertEqual(decision.normalized, "")
        self.assertEqual(decision.argv, ())
        if type(uri) is str and uri.strip():
            self.assertNotIn(uri, repr(decision))
        return decision

    def assert_allowed(self, uri, target, schemes=LOCAL_ALLOWED, roots=ROOTS,
                       scheme=LOCAL_SCHEME):
        decision = validate_open_uri(uri, schemes, roots)
        self.assertTrue(decision.allowed, "refused with %r" % (decision.reason,))
        self.assertEqual(decision.reason, "")
        self.assertEqual(decision.scheme, scheme)
        self.assertEqual(decision.normalized, target)
        self.assertEqual(decision.argv, OPEN_ARGV_PREFIX + (target,))
        return decision

    # -- pre-existing behaviour -------------------------------------------
class SafeUriOpenTests(GateTestBase):

    def test_pre_existing_verdicts_are_replayed(self):
        self.assertGreaterEqual(len(PRE_EXISTING), 30)
        for uri, allowed, reason, schemes in PRE_EXISTING:
            with self.subTest(uri=repr(uri)[:48]):
                decision = validate_open_uri(uri, schemes)
                self.assertEqual(decision.allowed, allowed)
                self.assertEqual(decision.reason, reason)
                self.assertEqual(decision.normalized,
                                 decision.argv[-1] if decision.allowed else "")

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


class LocalModeRefusalTests(GateTestBase):
    """One row per hardened refusal case; every case runs with real roots."""

    # input, the code it must carry, the allowlist this caller passed.
    # One row per case the per-code methods held: they differed only in these
    # three literals, and the label is the one their subTest already carried.
    REFUSAL_ROWS = (
        (" ", "whitespace", LOCAL_ALLOWED),
        ("   ", "whitespace", LOCAL_ALLOWED),
        ("\u00a0", "whitespace", LOCAL_ALLOWED),
        ("ftp://example.com/x", "scheme_not_allowed", LOCAL_ALLOWED),
        ("ssh://example.com", "scheme_not_allowed", LOCAL_ALLOWED),
        ("smb://server/share/x", "scheme_not_allowed", LOCAL_ALLOWED),
        ("javascript:alert(1)", "scheme_not_allowed", LOCAL_ALLOWED),
        ("https://example.com/\r\nX-Evil: 1", "control_character", LOCAL_ALLOWED),
        ("/home/user/a\x01b", "control_character", LOCAL_ALLOWED),
        ("/home/user/a\x7fb", "control_character", LOCAL_ALLOWED),
        ("file:///etc/passwd", "file_outside_root", LOCAL_ALLOWED),
        ("file:///root/a", "file_outside_root", LOCAL_ALLOWED),
        ("file:///home/user2/a", "file_outside_root", LOCAL_ALLOWED),
        ("file:///home/userx/a", "file_outside_root", LOCAL_ALLOWED),
        ("file:///C:/Windows/x", "file_outside_root", LOCAL_ALLOWED),
        ("/etc/passwd", "outside_root", LOCAL_ALLOWED),
        ("/root/a", "outside_root", LOCAL_ALLOWED),
        ("/home/user2/a", "outside_root", LOCAL_ALLOWED),
        ("C:/Windows/x", "outside_root", LOCAL_ALLOWED),
        ("/home/user/../etc/passwd", "path_escapes_root", LOCAL_ALLOWED),
        ("/home/user/../../etc/passwd", "path_escapes_root", LOCAL_ALLOWED),
        ("/home/../etc/passwd", "path_escapes_root", LOCAL_ALLOWED),
        ("/home/user/a/../../../x", "path_escapes_root", LOCAL_ALLOWED),
        ("file:///home/user/../etc/passwd", "path_escapes_root", LOCAL_ALLOWED),
        ("file:///home/user/../../etc/passwd", "path_escapes_root", LOCAL_ALLOWED),
        ("file:///home/user/%2e%2e/etc/x", "path_escapes_root", LOCAL_ALLOWED),
        ("file:///home/user/%252e%252e/etc/x", "path_escapes_root", LOCAL_ALLOWED),
        ("file:///home/user/a%2F..%2F..%2Fetc", "path_escapes_root", LOCAL_ALLOWED),
        ("//server/share/x", "unc_path", LOCAL_ALLOWED),
        ("///server/share", "unc_path", LOCAL_ALLOWED),
        (r"\\server\share\x", "unc_path", LOCAL_ALLOWED),
        ("file://server/share/x", "unc_path", LOCAL_ALLOWED),
        ("file:////server/share/x", "unc_path", LOCAL_ALLOWED),
        ("/home/user/a ", "trailing_dot_space", LOCAL_ALLOWED),
        ("/home/user/folder /a", "trailing_dot_space", LOCAL_ALLOWED),
        ("file:///home/user/a%20", "trailing_dot_space", LOCAL_ALLOWED),
        ("/home/user/a.", "trailing_dot_space", LOCAL_ALLOWED),
        ("/home/user/a...", "trailing_dot_space", LOCAL_ALLOWED),
        ("file:///home/user/a.", "trailing_dot_space", LOCAL_ALLOWED),
        ("file:///home/user/folder./a", "trailing_dot_space", LOCAL_ALLOWED),
        ("/home/user/a.txt", "scheme_not_allowed", DEFAULT_ALLOWED_SCHEMES),
        ("file:///home/user/a.txt", "scheme_not_allowed", DEFAULT_ALLOWED_SCHEMES),
    )

    def test_each_refusal_case_carries_its_own_code(self):
        for uri, reason, schemes in self.REFUSAL_ROWS:
            with self.subTest(uri=uri):
                self.assert_refused(uri, reason, schemes, ROOTS)

    # Cases whose body is a handful of unrelated uris, not one code: the old
    # method name is the row label, so a failure still names the body it came
    # from and each body's assertions run exactly as before.
    WHOLE_BODY_ROWS = (
        ("test_empty_input_is_refused", (("", "empty", LOCAL_ALLOWED),)),
        ("test_credentials_in_an_authority_are_refused", (
            ("https://user:secret@example.com/", "credentials", LOCAL_ALLOWED),
            ("file://user:secret@localhost/home/user/a", "credentials", LOCAL_ALLOWED),
            ("file://user@localhost/home/user/a", "credentials", LOCAL_ALLOWED),
        )),
        ("test_over_long_input_is_refused", (
            ("/home/user/" + "a" * MAX_URI_BYTES, "too_long", LOCAL_ALLOWED),
            ("https://example.com/" + "a" * MAX_URI_BYTES, "too_long", LOCAL_ALLOWED),
        )),
        ("test_file_uri_extras_are_refused", (
            ("file:///home/user/a?x=1", "malformed", LOCAL_ALLOWED),
            ("file:///home/user/a#frag", "malformed", LOCAL_ALLOWED),
            ("file:///home/user/%zz", "invalid_percent_encoding", LOCAL_ALLOWED),
            ("file://localhost:abc/home/user/a", "malformed", LOCAL_ALLOWED),
        )),
    )

    def test_whole_body_cases_keep_their_name_and_body(self):
        for label, cases in self.WHOLE_BODY_ROWS:
            with self.subTest(label):
                for uri, reason, schemes in cases:
                    self.assert_refused(uri, reason, schemes, ROOTS)

    def test_nul_byte_is_refused_and_never_reaches_the_vector(self):
        # A NUL is a control character here: the pre-existing vector
        # "https://example.com/\x00" pins that code, so a separate nul_byte
        # code would have changed an existing verdict.
        for uri in ("/home/user/a\x00b", "file:///home/user/a%00b",
                    "https://example.com/\x00"):
            with self.subTest(uri=repr(uri)):
                decision = self.assert_refused(uri, "control_character",
                                               LOCAL_ALLOWED, ROOTS)
                self.assertNotIn("\x00", decision.normalized)

    def test_reserved_device_names_are_refused_in_any_segment(self):
        names = (["con", "prn", "aux", "nul"]
                 + ["com%d" % number for number in range(1, 10)]
                 + ["lpt%d" % number for number in range(1, 10)])
        for name in names:
            for uri in ("/home/user/" + name,
                        "/home/user/" + name + ".txt",
                        "/home/user/" + name.upper() + "/a",
                        "/home/user/a/" + name):
                with self.subTest(uri=uri):
                    self.assert_refused(uri, "device_name", LOCAL_ALLOWED, ROOTS)

    def test_relative_path_is_refused(self):
        for uri in ("notes.txt", "../notes.txt", "./a", "a/b.txt"):
            with self.subTest(uri=uri):
                self.assert_refused(uri, "path_not_absolute", LOCAL_ALLOWED, ROOTS)
        self.assert_refused("file:notes.txt", "path_not_absolute", LOCAL_ALLOWED, ROOTS)




class LocalModeAllowanceTests(GateTestBase):
    """The allowed shapes, and the argument vector each one returns."""

    # One row per former sibling method: the label is that method's name and
    # each pair is one (uri, resolved path) that method demanded be accepted.
    ACCEPTED_LOCAL_URIS = (
        ('test_a_file_under_a_root_is_allowed',
         (("/home/user/notes.txt", "/home/user/notes.txt"),
          ("file:///home/user/notes.txt", "/home/user/notes.txt"))),
        ('test_a_folder_under_a_root_is_allowed',
         (("/home/user/Documents", "/home/user/Documents"),
          ("/home/user/Documents/", "/home/user/Documents"),
          ("file:///home/user/Documents/", "/home/user/Documents"))),
        ('test_the_root_itself_is_allowed',
         (("/home/user", "/home/user"),
          ("/home/user/", "/home/user"))),
        ('test_nested_items_and_redundant_separators_are_normalised',
         (("/home/user/a//b/./c.txt", "/home/user/a/b/c.txt"),
          ("/home/user/a/../b.txt", "/home/user/b.txt"),
          ("file:///home/user/./a/../b.txt", "/home/user/b.txt"))),
        ('test_a_second_declared_root_is_accepted',
         (("C:/Users/Public/note.txt", "C:/Users/Public/note.txt"),
          ("file:///C:/Users/Public/note.txt", "C:/Users/Public/note.txt"))),
        ('test_a_localhost_file_uri_is_accepted',
         (("file://localhost/home/user/a.txt", "/home/user/a.txt"),)),
        ('test_interior_spaces_and_percent_signs_are_not_special',
         (("/home/user/a b.txt", "/home/user/a b.txt"),
          ("/home/user/100%.txt", "/home/user/100%.txt"),
          ("file:///home/user/a%20b.txt", "/home/user/a b.txt"))),
    )

    def test_local_uris_under_a_declared_root_are_allowed(self):
        for label, pairs in self.ACCEPTED_LOCAL_URIS:
            for uri, expected in pairs:
                with self.subTest(label, uri=uri):
                    self.assert_allowed(uri, expected)

    def test_links_are_allowed_with_the_fixed_prefix(self):
        for uri in ("https://example.com", "http://127.0.0.1:8080/x",
                    "mailto:user@example.com"):
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                self.assertTrue(decision.allowed)
                self.assertEqual(decision.argv[:3], OPEN_ARGV_PREFIX)
                self.assertEqual(decision.argv[-1], decision.normalized)
                self.assertTrue(decision.normalized.startswith(decision.scheme + ":"))

    def test_ip_loopback_and_single_label_hosts_stay_allowed(self):
        # Kept from the previous revision: refusing these would change an
        # existing verdict. Host-shape policy is the caller's decision.
        for uri in ("http://127.0.0.1:8080/status", "https://[::1]/",
                    "http://localhost:8080/", "http://intranet/"):
            with self.subTest(uri=uri):
                self.assertTrue(validate_open_uri(uri, LOCAL_ALLOWED, ROOTS).allowed)

    def test_boolean_wrapper_honours_the_roots(self):
        self.assertTrue(is_permitted_uri("/home/user/a", LOCAL_ALLOWED, ROOTS))
        self.assertFalse(is_permitted_uri("/etc/passwd", LOCAL_ALLOWED, ROOTS))
        self.assertFalse(is_permitted_uri("/home/user/a", LOCAL_ALLOWED))
        self.assertFalse(is_permitted_uri("/home/user/a", FILE_ALLOWED, frozenset()))


class RootConfigurationTests(unittest.TestCase):
    """A malformed root is a configuration error, not hostile input."""

    def test_roots_are_validated(self):
        rejected = (
            "home/user", "/home/user/../etc", "/", "C:/", "//server/share",
            r"C:\Users\Public", "/home/user/CON", "/home/user/a.",
            "/home/user/a ", "", 5, None,
        )
        for root in rejected:
            with self.subTest(root=repr(root)):
                with self.assertRaises(UriPolicyError):
                    validate_open_uri("/home/user/a", LOCAL_ALLOWED, frozenset({root}))

    def test_root_container_is_bounded_and_frozen(self):
        for bad in ("/home/user", ["/home/user"], {"/home/user"}, None):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(UriPolicyError):
                    validate_open_uri("/home/user/a", LOCAL_ALLOWED, bad)
        too_many = frozenset("/s%d" % index for index in range(MAX_ROOTS + 1))
        with self.assertRaises(UriPolicyError):
            validate_open_uri("/home/user/a", LOCAL_ALLOWED, too_many)

    def test_an_empty_root_set_keeps_uri_mode(self):
        decision = validate_open_uri("file:///safe/path/note.txt", FILE_ALLOWED,
                                     frozenset())
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.normalized, "file:///safe/path/note.txt")


class NormalisationAgreementTests(unittest.TestCase):
    """The decision and the returned vector must name one and the same target."""

    ALLOWED_INPUTS = (
        "/home/user/a.txt",
        "/home/user/a/../b.txt",
        "/home/user/a//b/./c.txt",
        "/home/user/Documents/",
        "/home/user",
        "file:///home/user/a.txt",
        "file:///home/user/a%20b.txt",
        "file://localhost/home/user/a/../b.txt",
        "C:/Users/Public/note.txt",
        "file:///C:/Users/Public/note.txt",
    )

    def test_normalised_target_is_absolute_and_free_of_dot_segments(self):
        for uri in self.ALLOWED_INPUTS:
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                self.assertTrue(decision.allowed)
                target = decision.normalized
                self.assertTrue(target.startswith("/") or target[1:3] == ":/")
                segments = target.split("/")
                self.assertNotIn("..", segments)
                self.assertNotIn(".", segments)
                self.assertNotIn("", segments[1:])

    def test_the_vector_is_the_normalised_target_and_nothing_else(self):
        for uri in self.ALLOWED_INPUTS:
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                self.assertEqual(decision.argv, OPEN_ARGV_PREFIX
                                 + (decision.normalized,))
                self.assertIs(type(decision.argv), tuple)
                self.assertTrue(all(type(part) is str for part in decision.argv))

    def test_the_target_is_a_fixed_point(self):
        # Normalising what we return changes nothing, so no further OS
        # normalisation can turn the approved target into another one.
        for uri in self.ALLOWED_INPUTS:
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                again = validate_open_uri(decision.normalized, LOCAL_ALLOWED, ROOTS)
                self.assertTrue(again.allowed)
                self.assertEqual(again.normalized, decision.normalized)
                self.assertEqual(again.argv, decision.argv)

    def test_a_file_uri_target_decodes_to_the_same_path(self):
        from urllib.parse import unquote, urlsplit

        for uri in self.ALLOWED_INPUTS:
            if uri.startswith("file:"):
                with self.subTest(uri=uri):
                    decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                    path = unquote(urlsplit(uri).path)
                    if path[:1] == "/" and path[1:3].endswith(":"):
                        path = path[1:]
                    check = validate_open_uri(path, LOCAL_ALLOWED, ROOTS)
                    self.assertEqual(check.normalized, decision.normalized)

    def test_a_refusal_never_carries_a_target(self):
        refused = ("", "x", "/etc/passwd", "file:///etc/passwd",
                   "/home/user/../etc", "/home/user/CON", "//server/share",
                   "javascript:alert(1)", "https://u:p@example.com/")
        for uri in refused:
            with self.subTest(uri=uri):
                decision = validate_open_uri(uri, LOCAL_ALLOWED, ROOTS)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.normalized, "")
                self.assertEqual(decision.argv, ())

    def test_the_decision_object_refuses_an_inconsistent_vector(self):
        with self.assertRaises(UriPolicyError):
            UriDecision(True, "file", "/home/user/a", "", ())
        with self.assertRaises(UriPolicyError):
            UriDecision(True, "file", "/home/user/a", "",
                        ("gio", "open", "--", "/home/user/b"))
        with self.assertRaises(UriPolicyError):
            UriDecision(True, "file", "/home/user/a", "", ("sh", "-c",
                                                            "/home/user/a"))
        with self.assertRaises(UriPolicyError):
            UriDecision(False, "file", "/home/user/a", "outside_root")


class RefusalCodeInventoryTests(unittest.TestCase):
    def test_every_code_returned_is_a_documented_code(self):
        probes = (
            (b"x", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            (None, DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("   ", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://example.com/" + "a" * MAX_URI_BYTES,
             DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("\ud800", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com/\x00", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com/\r\n", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com/a b", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            (r"https://e.com\a", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com/%", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://[::1/x", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("//e.com/x", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("ht^tp://e.com", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("ftp://e.com", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://u:p@e.com", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https:///x", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com:abc/", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("https://e.com/../x", DEFAULT_ALLOWED_SCHEMES, frozenset()),
            ("//srv/share", LOCAL_ALLOWED, ROOTS),
            ("/etc/passwd", LOCAL_ALLOWED, ROOTS),
            ("file:///etc/passwd", LOCAL_ALLOWED, ROOTS),
            ("/home/user/../etc", LOCAL_ALLOWED, ROOTS),
            ("a.txt", LOCAL_ALLOWED, ROOTS),
            ("/home/user/a.", LOCAL_ALLOWED, ROOTS),
            ("/home/user/CON", LOCAL_ALLOWED, ROOTS),
            ("/home/user/a", DEFAULT_ALLOWED_SCHEMES, ROOTS),
        )
        seen = set()
        for uri, schemes, roots in probes:
            decision = validate_open_uri(uri, schemes, roots)
            self.assertFalse(decision.allowed, "probe allowed: %r" % (uri,))
            seen.add(decision.reason)
        self.assertEqual(seen, REFUSAL_CODES - {"invalid_scheme"},
                         "missing %r, unknown %r" % (REFUSAL_CODES - seen,
                                                     seen - REFUSAL_CODES))


if __name__ == "__main__":
    unittest.main()
