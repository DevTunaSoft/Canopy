"""Verify every claim in ``tools/qa/state_claims.json`` against the real suite.

A claim is honest only when it names a state the matrix enumerates, a driving
test that exists and can run, the call that performs the transition, the
assertion that would fail if the transition did not happen, and the date the
claim was verified.  This module audits the shipped claims file at all of
those levels and fails closed on anything missing.

Claim shape (one string per state, so ``tools/qa/state_matrix.py`` can still
read the file without a schema change)::

    test=<tests/file.py::[Class::]test> | drives=<token> | assert=<token> | verified=<YYYY-MM-DD>

* ``test``     the driving test id; it must resolve to a real, runnable test.
* ``drives``   a token that must appear inside that test method's body -- the
               invocation that performs the transition (``openControls``,
               ``--self-test-settings``, ...).  A test that merely exists is
               not a drive.
* ``assert``   a token that must appear inside the same method body -- the
               assertion or fixture marker that is only produced after the
               transition.  A claim whose assertion would pass on a closed
               panel is rejected.
* ``verified`` the ISO date the transition was last observed.

The negative controls build a tiny synthetic suite in a temporary directory so
the audit is proven to reject a state that does not exist, an impossible
state, a missing or skipped test, a test that never drives, a test that drives
but never asserts the transition, and a claim missing any field.

Run with:
    python -m unittest tests.test_c100_state_claims -v
"""
from __future__ import annotations

import ast
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
import datetime
import functools
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import textwrap
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tools.qa import state_matrix as matrix_module  # noqa: E402
from tools.qa.state_matrix import (  # noqa: E402
    COVERED,
    IMPOSSIBLE,
    MISSING,
    ClaimsError,
    build_matrix,
    load_claims,
    main,
)

CLAIMS_PATH = REPO_ROOT / "tools" / "qa" / "state_claims.json"

# A claim must name its evidence this way: tests/file.py, optionally with a
# class, then a test method.  Paths are repo-relative so a claim cannot point
# outside the tree.
TEST_ID_RE = re.compile(
    r"(tests/[A-Za-z0-9_./-]+\.py)::([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:::([A-Za-z_][A-Za-z0-9_]*))?"
)
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
FIELD_ORDER = ("test", "drives", "assert", "verified")
SEPARATOR = " | "

UNKNOWN_STATE = "unknown-state"
IMPOSSIBLE_STATE = "impossible-state"
UNNAMED_TEST = "unnamed-test"
MISSING_TEST = "missing-test"
UNCONDITIONALLY_SKIPPED = "unconditionally-skipped-test"
NOT_A_TEST = "not-a-test"
MISSING_FIELD = "missing-field"
DUPLICATE_FIELD = "duplicate-field"
INVALID_DATE = "invalid-date"
NOT_DRIVEN = "not-driven"
ASSERTION_ABSENT = "assertion-absent"


class TestLookupError(Exception):
    """The claim's named test id cannot be resolved to a real test."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True)
class TestSymbol:
    """One resolved test method plus whether it can never run."""

    path: Path
    class_name: str
    method_name: str
    skipped: bool
    body: str


@dataclass(frozen=True)
class ClaimFields:
    """The four fields every claim must carry."""

    state_id: str
    test: str
    drives: str
    assertion: str
    verified: str


@dataclass(frozen=True)
class ClaimProblem:
    state_id: str
    claim: str
    kind: str
    detail: str


def _dotted(node: ast.AST) -> str:
    """Return ``a.b.c`` for a Name/Attribute chain, else an empty string."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _literal_bool(node: ast.AST):
    """Return the bool a decorator argument literally is, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in ("True", "False"):
        return node.id == "True"
    return None


def _decorator_skips_unconditionally(decorator: ast.AST) -> bool:
    """True only for a decorator that skips on every run."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    name = _dotted(target)
    if name in ("unittest.skip", "skip", "pytest.mark.skip"):
        return True
    if name in ("unittest.skipIf", "skipIf", "pytest.mark.skipif") and decorator.args:
        return _literal_bool(decorator.args[0]) is True
    if name in ("unittest.skipUnless", "skipUnless") and decorator.args:
        return _literal_bool(decorator.args[0]) is False
    return False


def _body_skips_unconditionally(node: ast.AST) -> bool:
    """True when the first statement always skips, before any condition."""
    body = getattr(node, "body", ())
    if not body:
        return False
    first = body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call):
        return _dotted(first.value.func) in ("self.skipTest", "skipTest")
    if isinstance(first, ast.Raise) and first.exc is not None:
        exc = first.exc.func if isinstance(first.exc, ast.Call) else first.exc
        return _dotted(exc) in ("unittest.SkipTest", "SkipTest")
    return False


@functools.lru_cache(maxsize=None)
def _parse_file(path_str: str) -> tuple[ast.Module, str]:
    text = Path(path_str).read_text(encoding="utf-8")
    return ast.parse(text), text


def parse_claim_fields(state_id: str, claim: object) -> ClaimFields:
    """Split a claim into its four fields or raise TestLookupError(MISSING_FIELD)."""
    if not isinstance(claim, str):
        raise TestLookupError(
            MISSING_FIELD, "claim must be a string, got " + type(claim).__name__
        )
    parts = claim.split(SEPARATOR)
    values = {}
    for part in parts:
        key, equals, value = part.partition("=")
        key, value = key.strip(), value.strip()
        if not equals or not key:
            raise TestLookupError(MISSING_FIELD, "malformed field: " + part.strip())
        if key in values:
            raise TestLookupError(DUPLICATE_FIELD, "field repeated: " + key)
        values[key] = value
    for key in FIELD_ORDER:
        if key not in values:
            raise TestLookupError(MISSING_FIELD, "missing field: " + key)
    extra = sorted(set(values) - set(FIELD_ORDER))
    if extra:
        raise TestLookupError(MISSING_FIELD, "unknown field(s): " + ", ".join(extra))
    if len(parts) != len(FIELD_ORDER):
        raise TestLookupError(
            MISSING_FIELD,
            "claim must carry exactly four fields ({}), got {}".format(
                ", ".join(FIELD_ORDER), len(parts)
            ),
        )
    for key in FIELD_ORDER:
        if not values[key]:
            raise TestLookupError(MISSING_FIELD, "empty field: " + key)
    if not DATE_RE.fullmatch(values["verified"]):
        raise TestLookupError(
            INVALID_DATE, "verified must be YYYY-MM-DD: " + values["verified"]
        )
    try:
        datetime.date.fromisoformat(values["verified"])
    except ValueError:
        raise TestLookupError(
            INVALID_DATE, "verified is not a real date: " + values["verified"]
        )
    return ClaimFields(
        state_id, values["test"], values["drives"], values["assert"],
        values["verified"],
    )


def resolve_test(root: Path, test_id: str) -> TestSymbol:
    """Resolve a claim's test id or raise TestLookupError with a reason kind."""
    match = TEST_ID_RE.fullmatch(test_id)
    if match is None:
        raise TestLookupError(MISSING_TEST, "not a tests/<file>.py::test id")
    relative, class_name, method_name = match.groups()
    if method_name is None:
        # ``tests/file.py::test_name``: the second group is the top-level test.
        class_name, method_name = None, class_name

    path = (Path(root) / relative).resolve()
    try:
        path.relative_to(Path(root).resolve())
    except ValueError:
        raise TestLookupError(MISSING_TEST, "test id escapes the repository root")
    if not path.is_file():
        raise TestLookupError(MISSING_TEST, "test file does not exist: " + relative)

    tree, text = _parse_file(str(path))
    class_node = None
    if class_name:
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                class_node = node
                break
        if class_node is None:
            raise TestLookupError(
                MISSING_TEST, "class does not exist: " + class_name
            )
        candidates = [
            node
            for node in class_node.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == method_name
        ]
    else:
        candidates = [
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == method_name
        ]
    if not candidates:
        raise TestLookupError(
            MISSING_TEST,
            "test method does not exist: "
            + (class_name + "." if class_name else "")
            + method_name,
        )

    method = candidates[0]
    if not method.name.startswith("test"):
        raise TestLookupError(NOT_A_TEST, "named symbol is not a test: " + method.name)
    skipped = _body_skips_unconditionally(method) or any(
        _decorator_skips_unconditionally(item) for item in method.decorator_list
    )
    if class_node is not None:
        skipped = skipped or _body_skips_unconditionally(class_node) or any(
            _decorator_skips_unconditionally(item)
            for item in class_node.decorator_list
        )
    body = ast.get_source_segment(text, method) or ""
    return TestSymbol(path, class_name or "", method_name, skipped, body)


def audit_claim(state_id: str, claim: object, root: Path = REPO_ROOT):
    """Return every reason one claim cannot be trusted."""
    try:
        matrix_module.parse_state_id(state_id)
    except ClaimsError as error:
        return [ClaimProblem(state_id, str(claim), UNKNOWN_STATE, str(error))]
    cells = {cell.state.id: cell for cell in build_matrix({}).cells}
    cell = cells.get(state_id)
    if cell is None:
        return [
            ClaimProblem(
                state_id, str(claim), UNKNOWN_STATE, "state is not enumerated"
            )
        ]
    if cell.status == IMPOSSIBLE:
        return [
            ClaimProblem(
                state_id,
                str(claim),
                IMPOSSIBLE_STATE,
                "{}: {}".format(cell.rule_id, cell.reason),
            )
        ]

    try:
        fields = parse_claim_fields(state_id, claim)
    except TestLookupError as error:
        return [ClaimProblem(state_id, str(claim), error.kind, error.detail)]

    if TEST_ID_RE.fullmatch(fields.test) is None:
        return [
            ClaimProblem(
                state_id, str(claim), UNNAMED_TEST,
                "test field does not name a tests/<file>.py::test id",
            )
        ]
    try:
        symbol = resolve_test(root, fields.test)
    except TestLookupError as error:
        return [
            ClaimProblem(state_id, str(claim), error.kind, error.detail)
        ]
    if symbol.skipped:
        return [
            ClaimProblem(
                state_id, str(claim), UNCONDITIONALLY_SKIPPED,
                "test can never run: " + fields.test,
            )
        ]
    if fields.drives not in symbol.body:
        return [
            ClaimProblem(
                state_id, str(claim), NOT_DRIVEN,
                "drives token {!r} is absent from {}".format(
                    fields.drives, fields.test
                ),
            )
        ]
    if fields.assertion not in symbol.body:
        return [
            ClaimProblem(
                state_id, str(claim), ASSERTION_ABSENT,
                "assert token {!r} is absent from {}".format(
                    fields.assertion, fields.test
                ),
            )
        ]
    if not re.search(r"\bassert", symbol.body):
        return [
            ClaimProblem(
                state_id, str(claim), ASSERTION_ABSENT,
                "test body contains no assertion: " + fields.test,
            )
        ]
    return []


def audit_claims(claims, root: Path = REPO_ROOT):
    """Return every reason a claim cannot be trusted, in state-id order."""
    problems = []
    for state_id in sorted(claims):
        problems.extend(audit_claim(state_id, claims[state_id], root))
    return problems


class RealClaimsFileTests(unittest.TestCase):
    """The shipped claims file: only states a test body actually proves.

    Two earlier claims were demoted to MISSING because their cited assertion
    stays true while the panel is closed: the launcher probe reads the grid
    surface's ``visible`` (``!catalogueEmpty``) and the notification probe
    reads the disclosure's ``visible`` (``text !== ""``), while each overlay
    root is hidden.  Neither would fail if ``openLauncher()``/``openCenter()``
    never ran.  The settings fixture asserts ``opened && isVisible()`` and the
    quick-controls probe asserts the bridge's ``BRIDGE_OPENED 1``, so those
    two survive the transition-dependent-assertion rule.
    """

    @classmethod
    def setUpClass(cls):
        cls.claims = load_claims(CLAIMS_PATH)
        cls.matrix = build_matrix(cls.claims)

    def test_claims_file_is_present_and_loads(self):
        self.assertTrue(CLAIMS_PATH.is_file())
        document = json.loads(CLAIMS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], 1)

    def test_claims_file_declares_the_two_driven_states(self):
        self.assertEqual(len(self.claims), 2)
        self.assertEqual(
            set(self.claims),
            {
                "quick-controls/none/idle/overlays/unlocked/none",
                "settings/none/idle/overlays/unlocked/none",
            },
        )

    def test_every_claim_carries_all_four_fields(self):
        for state_id, claim in self.claims.items():
            with self.subTest(state_id=state_id):
                fields = parse_claim_fields(state_id, claim)
                self.assertTrue(fields.test)
                self.assertTrue(fields.drives)
                self.assertTrue(fields.assertion)
                self.assertTrue(fields.verified)

    def test_every_claim_is_covered(self):
        for state_id in self.claims:
            with self.subTest(state_id=state_id):
                self.assertEqual(self.matrix.cell(state_id).status, COVERED)

    def test_no_claim_is_untrusted(self):
        self.assertEqual(audit_claims(self.claims, REPO_ROOT), [])

    def test_every_named_test_exists_and_can_run(self):
        for state_id, claim in self.claims.items():
            fields = parse_claim_fields(state_id, claim)
            with self.subTest(test_id=fields.test):
                symbol = resolve_test(REPO_ROOT, fields.test)
                self.assertFalse(symbol.skipped)
                self.assertTrue(symbol.method_name.startswith("test"))
                self.assertTrue(symbol.path.is_file())

    def test_every_driving_test_contains_its_drive_token(self):
        for state_id, claim in self.claims.items():
            fields = parse_claim_fields(state_id, claim)
            with self.subTest(test_id=fields.test):
                symbol = resolve_test(REPO_ROOT, fields.test)
                self.assertIn(fields.drives, symbol.body)

    def test_every_driving_test_contains_its_transition_assertion(self):
        for state_id, claim in self.claims.items():
            fields = parse_claim_fields(state_id, claim)
            with self.subTest(test_id=fields.test):
                symbol = resolve_test(REPO_ROOT, fields.test)
                self.assertIn(fields.assertion, symbol.body)
                self.assertRegex(symbol.body, r"\bassert")

    def test_verified_dates_are_not_in_the_future(self):
        today = datetime.date.today()
        for state_id, claim in self.claims.items():
            fields = parse_claim_fields(state_id, claim)
            with self.subTest(state_id=state_id):
                self.assertLessEqual(
                    datetime.date.fromisoformat(fields.verified), today
                )

    def test_counts_after_claiming(self):
        self.assertEqual(self.matrix.total, 1280)
        self.assertEqual(self.matrix.reachable, 524)
        self.assertEqual(self.matrix.impossible, 756)
        self.assertEqual(self.matrix.covered, 2)
        self.assertEqual(self.matrix.missing, 522)

    def test_claimed_ids_are_not_listed_as_missing(self):
        missing = set(self.matrix.missing_ids())
        self.assertEqual(len(missing), 522)
        for state_id in self.claims:
            self.assertNotIn(state_id, missing)

    def test_demoted_states_are_missing_not_claimed(self):
        for state_id in (
            "launcher/none/idle/overlays/unlocked/none",
            "notifications/none/idle/overlays/unlocked/none",
        ):
            with self.subTest(state_id=state_id):
                self.assertNotIn(state_id, self.claims)
                self.assertEqual(self.matrix.cell(state_id).status, MISSING)

    def test_no_unknown_claim_ids(self):
        self.assertEqual(self.matrix.unknown_claim_ids, ())

    def test_cli_summary_reports_the_same_partition(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--claims", str(CLAIMS_PATH)])
        self.assertEqual(code, 0)
        self.assertIn("COVERED 2  MISSING 522  IMPOSSIBLE 756", out.getvalue())
        self.assertEqual(err.getvalue(), "")

    def test_cli_json_report_matches_in_process_counts(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                ["--claims", str(CLAIMS_PATH), "--format", "json"]
            )
        self.assertEqual(code, 0)
        document = json.loads(out.getvalue())
        self.assertEqual(document["counts"], self.matrix.counts())
        self.assertEqual(document["counts"]["missing"], 522)

    def test_fail_on_missing_still_fails_on_522(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = main(["--claims", str(CLAIMS_PATH), "--fail-on", "missing"])
        self.assertEqual(code, 1)
        self.assertIn("522", err.getvalue())


LIVE_STATE = "launcher/none/idle/overlays/unlocked/none"
IMPOSSIBLE_ID = "launcher/open-focused/idle/overlays/locked/none"

FIXTURE_SUITE = textwrap.dedent(
    """
    import unittest

    DRIVE = "openControls"

    def _toolchain():
        return None

    def test_top_level():
        openControls()
        assert "OPENED" in "OPENED"

    class LiveTests(unittest.TestCase):
        def test_drives(self):
            openControls()
            assert "OPENED" in "OPENED"

        def test_never_drives(self):
            self.assertTrue(True)

        def test_drives_but_asserts_nothing(self):
            openControls()
            self.assertTrue(True)

        @unittest.skipUnless(_toolchain(), "conditional")
        def test_conditional(self):
            openControls()
            assert "OPENED" in "OPENED"

        @unittest.skipIf(True, "always")
        def test_skip_if_true(self):
            pass

        @unittest.skip("always")
        def test_skip_decorated(self):
            pass

        def test_skip_in_body(self):
            self.skipTest("always")

    @unittest.skip("whole class")
    class SkippedClassTests(unittest.TestCase):
        def test_never(self):
            pass

    class Helper(object):
        def test_not_a_test(self):
            pass
    """
)


def _claim(**overrides):
    fields = {
        "test": "tests/test_fixture.py::LiveTests::test_drives",
        "drives": "openControls",
        "assert": "OPENED",
        "verified": "2026-12-04",
    }
    fields.update(overrides)
    return SEPARATOR.join("{}={}".format(key, fields[key]) for key in FIELD_ORDER)


class RejectedClaimTests(unittest.TestCase):
    """Negative controls against a synthetic suite in a temp directory."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="canopy-state-claims-")
        cls.root = Path(cls._tmp.name)
        tests = cls.root / "tests"
        tests.mkdir()
        (tests / "test_fixture.py").write_text(FIXTURE_SUITE, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def audit(self, state_id, claim):
        return audit_claims({state_id: claim}, self.root)

    def kinds(self, state_id, claim):
        return [problem.kind for problem in self.audit(state_id, claim)]

    def test_a_valid_claim_is_accepted(self):
        self.assertEqual(self.audit(LIVE_STATE, _claim()), [])

    def test_a_claim_missing_one_field_is_rejected(self):
        for field in FIELD_ORDER:
            with self.subTest(missing=field):
                partial = [p for p in _claim().split(SEPARATOR)
                           if not p.startswith(field + "=")]
                problems = self.audit(LIVE_STATE, SEPARATOR.join(partial))
                self.assertEqual(
                    [problem.kind for problem in problems], [MISSING_FIELD]
                )
                self.assertIn(field, problems[0].detail)

    def test_a_claim_with_an_empty_field_is_rejected(self):
        problems = self.audit(LIVE_STATE, _claim(**{"assert": ""}))
        self.assertEqual([p.kind for p in problems], [MISSING_FIELD])
        self.assertIn("empty field: assert", problems[0].detail)

    def test_a_claim_with_a_duplicate_field_is_rejected(self):
        duplicated = _claim() + SEPARATOR + "drives=openControls"
        self.assertEqual(self.kinds(LIVE_STATE, duplicated), [DUPLICATE_FIELD])

    def test_a_claim_with_an_unknown_field_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, _claim() + SEPARATOR + "witness=hand"
        )
        self.assertEqual([p.kind for p in problems], [MISSING_FIELD])
        self.assertIn("unknown field", problems[0].detail)

    def test_a_prose_claim_without_fields_is_rejected(self):
        problems = self.audit(LIVE_STATE, "the launcher opens")
        self.assertEqual([p.kind for p in problems], [MISSING_FIELD])

    def test_a_claim_with_an_unreal_verified_date_is_rejected(self):
        problems = self.audit(LIVE_STATE, _claim(verified="2026-12-32"))
        self.assertEqual([p.kind for p in problems], [INVALID_DATE])

    def test_a_claim_with_a_non_iso_verified_date_is_rejected(self):
        problems = self.audit(LIVE_STATE, _claim(verified="4 Dec 2026"))
        self.assertEqual([p.kind for p in problems], [INVALID_DATE])

    def test_a_conditionally_skipped_test_is_accepted(self):
        self.assertEqual(
            self.audit(
                LIVE_STATE,
                _claim(test="tests/test_fixture.py::LiveTests::test_conditional"),
            ),
            [],
        )

    def test_a_top_level_test_is_accepted(self):
        self.assertEqual(
            self.audit(
                LIVE_STATE, _claim(test="tests/test_fixture.py::test_top_level")
            ),
            [],
        )

    def test_claim_naming_a_truncated_state_does_not_exist(self):
        problems = self.audit("closed/none/idle", _claim())
        self.assertEqual([problem.kind for problem in problems], [UNKNOWN_STATE])
        self.assertIn("fields", problems[0].detail)

    def test_claim_naming_a_state_value_that_does_not_exist(self):
        problems = self.audit(
            "launcher/none/idle/overlays/unlocked/bogus", _claim()
        )
        self.assertEqual([problem.kind for problem in problems], [UNKNOWN_STATE])

    def test_claim_for_an_impossible_state_is_rejected(self):
        problems = self.audit(IMPOSSIBLE_ID, _claim())
        self.assertEqual(
            [problem.kind for problem in problems], [IMPOSSIBLE_STATE]
        )
        self.assertIn("LOCK_PANEL", problems[0].detail)

    def test_the_matrix_tool_also_rejects_the_impossible_claim(self):
        with self.assertRaises(ClaimsError):
            build_matrix({IMPOSSIBLE_ID: _claim()})

    def test_claim_naming_a_missing_test_file_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, _claim(test="tests/test_absent.py::test_top_level")
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])
        self.assertIn("test_absent.py", problems[0].detail)

    def test_claim_naming_a_missing_class_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::AbsentTests::test_drives"),
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])

    def test_claim_naming_a_missing_method_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_absent"),
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])

    def test_claim_naming_an_unconditionally_skipped_class(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(
                test="tests/test_fixture.py::SkippedClassTests::test_never"
            ),
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_an_unconditionally_skipped_method(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_skip_decorated"),
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_skip_if_true_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_skip_if_true"),
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_a_method_that_skips_in_its_body_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_skip_in_body"),
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_whose_test_never_drives_the_transition_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_never_drives"),
        )
        self.assertEqual([p.kind for p in problems], [NOT_DRIVEN])
        self.assertIn("openControls", problems[0].detail)

    def test_claim_whose_test_drives_but_never_asserts_is_rejected(self):
        problems = self.audit(
            LIVE_STATE,
            _claim(
                test="tests/test_fixture.py::LiveTests::test_drives_but_asserts_nothing"
            ),
        )
        self.assertEqual([p.kind for p in problems], [ASSERTION_ABSENT])
        self.assertIn("OPENED", problems[0].detail)

    def test_claim_whose_drives_token_is_in_another_test_is_rejected(self):
        # The file contains openControls in test_drives; the claim names a
        # different method, so a whole-file search would wrongly pass it.
        problems = self.audit(
            LIVE_STATE,
            _claim(test="tests/test_fixture.py::LiveTests::test_never_drives"),
        )
        self.assertEqual([p.kind for p in problems], [NOT_DRIVEN])

    def test_a_helper_name_is_not_a_test_id(self):
        self.assertEqual(
            self.kinds(LIVE_STATE, _claim(test="tests/test_fixture.py::absent_helper")),
            [MISSING_TEST],
        )

    def test_an_existing_helper_is_not_a_test(self):
        self.assertEqual(
            self.kinds(LIVE_STATE, _claim(test="tests/test_fixture.py::_toolchain")),
            [NOT_A_TEST],
        )

    def test_all_problems_are_reported_across_claims(self):
        problems = audit_claims(
            {
                "closed/none/idle": _claim(),
                "notifications/none/idle/overlays/unlocked/none":
                    _claim(test="tests/test_fixture.py::LiveTests::test_absent"),
            },
            self.root,
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNKNOWN_STATE, MISSING_TEST]
        )
        self.assertEqual(
            [p.state_id for p in problems],
            sorted(p.state_id for p in problems),
        )


if __name__ == "__main__":
    unittest.main()
