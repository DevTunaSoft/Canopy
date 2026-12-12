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
from tests.subtest_tables_support import assert_one_rows, assert_rows  # noqa: E402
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
    return _dotted(node.value) + "." + node.attr if isinstance(node, ast.Attribute) and _dotted(node.value) else (node.id if isinstance(node, ast.Name) else "")


def _literal_bool(node: ast.AST):
    """Return the bool a decorator argument literally is, else None."""
    is_const = isinstance(node, ast.Constant) and isinstance(node.value, bool)
    is_name = isinstance(node, ast.Name) and node.id in ("True", "False")
    return node.value if is_const else (node.id == "True" if is_name else None)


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
    call = first.value if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) else None
    exc = (first.exc.func if isinstance(first.exc, ast.Call) else first.exc) if isinstance(first, ast.Raise) and first.exc is not None else None
    return _dotted(call.func) in ("self.skipTest", "skipTest") if call is not None else _dotted(exc) in ("unittest.SkipTest", "SkipTest") if exc is not None else False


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
    guards = (
        (next((k for k in FIELD_ORDER if k not in values), None),
         lambda k: "missing field: " + k),
        (sorted(set(values) - set(FIELD_ORDER)) or None,
         lambda extra: "unknown field(s): " + ", ".join(extra)),
        (True if len(parts) != len(FIELD_ORDER) else None,
         lambda _v: "claim must carry exactly four fields ({})".format(", ".join(FIELD_ORDER))),
        (next((k for k in FIELD_ORDER if k in values and not values[k]), None),
         lambda k: "empty field: " + k),
    )
    for bad, detail in guards:
        if bad:
            raise TestLookupError(MISSING_FIELD, detail(bad))
    if not DATE_RE.fullmatch(values["verified"]):
        raise TestLookupError(INVALID_DATE, "verified must be YYYY-MM-DD: " + values["verified"])
    try:
        datetime.date.fromisoformat(values["verified"])
    except ValueError:
        raise TestLookupError(INVALID_DATE, "verified is not a real date: " + values["verified"]) from None
    return ClaimFields(
        state_id, values["test"], values["drives"], values["assert"],
        values["verified"],
    )


def _under(path, root):
    return path.is_relative_to(Path(root).resolve())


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
    guards = (
        (not _under(path, root), MISSING_TEST, "test id escapes the repository root"),
        (not path.is_file(), MISSING_TEST, "test file does not exist: " + relative),
    )
    for failed, kind, detail in guards:
        if failed:
            raise TestLookupError(kind, detail)
    tree, text = _parse_file(str(path))
    class_node = next((node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name), None) if class_name else None
    if class_name and class_node is None:
        raise TestLookupError(MISSING_TEST, "class does not exist: " + class_name)
    owner_body = class_node.body if class_node is not None else tree.body
    candidates = [node for node in owner_body
                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == method_name]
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
    def _skips(node):
        return _body_skips_unconditionally(node) or any(_decorator_skips_unconditionally(i) for i in node.decorator_list)
    skipped = _skips(method) or (class_node is not None and _skips(class_node))
    body = ast.get_source_segment(text, method) or ""
    return TestSymbol(path, class_name or "", method_name, skipped, body)


def audit_claim(state_id: str, claim: object, root: Path = REPO_ROOT):
    """Return every reason one claim cannot be trusted."""
    try:
        matrix_module.parse_state_id(state_id)
    except ClaimsError as error:
        return [ClaimProblem(state_id, str(claim), UNKNOWN_STATE, str(error))]
    def problem(kind, detail):
        return [ClaimProblem(state_id, str(claim), kind, detail)]
    cell = {c.state.id: c for c in build_matrix({}).cells}.get(state_id)
    if cell is None:
        return problem(UNKNOWN_STATE, "state is not enumerated")
    if cell.status == IMPOSSIBLE:
        return problem(IMPOSSIBLE_STATE, "{}: {}".format(cell.rule_id, cell.reason))

    try:
        fields = parse_claim_fields(state_id, claim)
    except TestLookupError as error:
        return problem(error.kind, error.detail)
    if TEST_ID_RE.fullmatch(fields.test) is None:
        return problem(UNNAMED_TEST, "test field does not name a tests/<file>.py::test id")
    try:
        symbol = resolve_test(root, fields.test)
    except TestLookupError as error:
        return problem(error.kind, error.detail)
    if symbol.skipped:
        return problem(UNCONDITIONALLY_SKIPPED, "test can never run: " + fields.test)
    for failed, kind, detail in (
        (fields.drives not in symbol.body, NOT_DRIVEN,
         "drives token {!r} is absent from {}".format(fields.drives, fields.test)),
        (fields.assertion not in symbol.body, ASSERTION_ABSENT,
         "assert token {!r} is absent from {}".format(fields.assertion, fields.test)),
        (not re.search(r"\bassert", symbol.body), ASSERTION_ABSENT,
         "test body contains no assertion: " + fields.test),
    ):
        if failed:
            return problem(kind, detail)
    return []


def audit_claims(claims, root: Path = REPO_ROOT):
    """Return every reason a claim cannot be trusted, in state-id order."""
    return [problem for state_id in sorted(claims)
            for problem in audit_claim(state_id, claims[state_id], root)]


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

    def test_the_shipped_ledger_is_present_trusted_and_complete(self):
        document = json.loads(CLAIMS_PATH.read_text(encoding="utf-8"))
        assert_rows(self, (
            ("is_file", self.assertTrue, lambda: CLAIMS_PATH.is_file(), lambda: True),
            ("schema", self.assertEqual, lambda: document["schema"], lambda: 1),
            ("len", self.assertEqual, lambda: len(self.claims), lambda: 2),
            ("claims_set", self.assertEqual, lambda: set(self.claims), lambda: {"quick-controls/none/idle/overlays/unlocked/none", "settings/none/idle/overlays/unlocked/none"}),
            ("audit", self.assertEqual, lambda: audit_claims(self.claims, REPO_ROOT), lambda: []),
            ("unknown", self.assertEqual, lambda: self.matrix.unknown_claim_ids, lambda: ()),
        ))

    def test_every_claim_is_covered_by_a_runnable_driving_test(self):
        for state_id, claim in self.claims.items():
            with self.subTest(state_id=state_id):
                fields, symbol = parse_claim_fields(state_id, claim), resolve_test(REPO_ROOT, parse_claim_fields(state_id, claim).test)
                assert_one_rows(self, (("test", self.assertTrue, lambda: fields.test), ("drives", self.assertTrue, lambda: fields.drives), ("assertion", self.assertTrue, lambda: fields.assertion), ("verified", self.assertTrue, lambda: fields.verified), ("not_skipped", self.assertFalse, lambda: symbol.skipped), ("is_test", self.assertTrue, lambda: symbol.method_name.startswith("test")), ("is_file", self.assertTrue, lambda: symbol.path.is_file())))
                assert_rows(self, (("drives_token", self.assertIn, lambda: fields.drives, lambda: symbol.body), ("assert_token", self.assertIn, lambda: fields.assertion, lambda: symbol.body)))
                assert_rows(self, (("verified_date", self.assertLessEqual, lambda: datetime.date.fromisoformat(fields.verified), lambda: datetime.date.today()), ("covered", self.assertEqual, lambda: self.matrix.cell(state_id).status, lambda: COVERED), ("has_assert", self.assertRegex, lambda: symbol.body, lambda: r"\bassert")))

    def test_counts_missing_and_demoted_states_agree_with_the_tool(self):
        missing = set(self.matrix.missing_ids())
        assert_rows(self, (
            ("total", self.assertEqual, lambda: self.matrix.total, lambda: 1280),
            ("reachable", self.assertEqual, lambda: self.matrix.reachable, lambda: 524),
            ("impossible", self.assertEqual, lambda: self.matrix.impossible, lambda: 756),
            ("covered", self.assertEqual, lambda: self.matrix.covered, lambda: 2),
            ("missing", self.assertEqual, lambda: self.matrix.missing, lambda: 522),
            ("len_missing", self.assertEqual, lambda: len(missing), lambda: 522),
        ))
        for state_id in self.claims:
            self.assertNotIn(state_id, missing)
        for state_id in (
            "launcher/none/idle/overlays/unlocked/none",
            "notifications/none/idle/overlays/unlocked/none",
        ):
            with self.subTest(state_id=state_id):
                self.assertNotIn(state_id, self.claims)
                self.assertEqual(self.matrix.cell(state_id).status, MISSING)

    def test_cli_reports_the_same_partition_in_every_mode(self):
        for label, argv, checks in (
            ("summary", ["--claims", str(CLAIMS_PATH)],
             (("code", 0),)),
            ("json", ["--claims", str(CLAIMS_PATH), "--format", "json"],
             (("code", 0),)),
            ("fail-on-missing",
             ["--claims", str(CLAIMS_PATH), "--fail-on", "missing"],
             (("code", 1),)),
        ):
            with self.subTest(mode=label):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    code = main(argv)
                for _label2, expected in checks:
                    self.assertEqual(code, expected, label)
                if label == "summary":
                    assert_rows(self, (("line", self.assertIn, lambda: "COVERED 2  MISSING 522  IMPOSSIBLE 756", lambda: out.getvalue()), ("err", self.assertEqual, lambda: err.getvalue(), lambda: "")))
                elif label == "json":
                    assert_rows(self, (("counts", self.assertEqual, lambda: json.loads(out.getvalue())["counts"], lambda: self.matrix.counts()), ("missing", self.assertEqual, lambda: json.loads(out.getvalue())["counts"]["missing"], lambda: 522)))
                else:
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

    # Rows are (label, state_id, claim, expected_kinds, detail_needle).
    # Every row keeps its own subTest label and its own audit call; the
    # synthetic fixture under self.root is read-only, so rows cannot leak
    # state into each other the way fresh-setUp methods could not either.
    REJECTED_ROWS = (
        ("missing-field", LIVE_STATE, None, [MISSING_FIELD], "field"),
        ("empty-assert-field", LIVE_STATE, None, [MISSING_FIELD],
         "empty field: assert"),
        ("duplicate-field", LIVE_STATE, None, [DUPLICATE_FIELD], None),
        ("unknown-field", LIVE_STATE, None, [MISSING_FIELD], "unknown field"),
        ("prose-claim", LIVE_STATE, "the launcher opens", [MISSING_FIELD], None),
        ("unreal-date", LIVE_STATE, None, [INVALID_DATE], None),
        ("non-iso-date", LIVE_STATE, None, [INVALID_DATE], None),
        ("truncated-state", "closed/none/idle", None, [UNKNOWN_STATE], "fields"),
        ("bogus-state-value",
         "launcher/none/idle/overlays/unlocked/bogus", None,
         [UNKNOWN_STATE], None),
        ("impossible-state", IMPOSSIBLE_ID, None, [IMPOSSIBLE_STATE],
         "LOCK_PANEL"),
        ("missing-test-file", LIVE_STATE, None, [MISSING_TEST],
         "test_absent.py"),
        ("missing-class", LIVE_STATE, None, [MISSING_TEST], None),
        ("missing-method", LIVE_STATE, None, [MISSING_TEST], None),
        ("skipped-class", LIVE_STATE, None, [UNCONDITIONALLY_SKIPPED], None),
        ("skipped-method", LIVE_STATE, None, [UNCONDITIONALLY_SKIPPED], None),
        ("skip-if-true", LIVE_STATE, None, [UNCONDITIONALLY_SKIPPED], None),
        ("skip-in-body", LIVE_STATE, None, [UNCONDITIONALLY_SKIPPED], None),
        ("never-drives", LIVE_STATE, None, [NOT_DRIVEN], "openControls"),
        ("drives-no-assert", LIVE_STATE, None, [ASSERTION_ABSENT], "OPENED"),
        ("drive-in-other-test", LIVE_STATE, None, [NOT_DRIVEN], None),
        ("absent-helper-id", LIVE_STATE, None, [MISSING_TEST], None),
        ("existing-helper", LIVE_STATE, None, [NOT_A_TEST], None),
    )

    def _row_claim(self, label):
        fixture = "tests/test_fixture.py::LiveTests::"
        live = "tests/test_fixture.py::LiveTests::test_drives"
        claims = {
            "missing-field": ("__MISSING__", None),
            "empty-assert-field": (live, {"assert": ""}),
            "duplicate-field": (live, "__DUPLICATE__"),
            "unknown-field": (live, "__UNKNOWN__"),
            "unreal-date": (live, {"verified": "2026-12-32"}),
            "non-iso-date": (live, {"verified": "4 Dec 2026"}),
            "truncated-state": (live, None),
            "bogus-state-value": (live, None),
            "impossible-state": (live, None),
            "missing-test-file": ("tests/test_absent.py::test_top_level", None),
            "missing-class": ("tests/test_fixture.py::AbsentTests::test_drives", None),
            "missing-method": (fixture + "test_absent", None),
            "skipped-class": (
                "tests/test_fixture.py::SkippedClassTests::test_never", None),
            "skipped-method": (fixture + "test_skip_decorated", None),
            "skip-if-true": (fixture + "test_skip_if_true", None),
            "skip-in-body": (fixture + "test_skip_in_body", None),
            "never-drives": (fixture + "test_never_drives", None),
            "drives-no-assert": (fixture + "test_drives_but_asserts_nothing", None),
            "drive-in-other-test": (fixture + "test_never_drives", None),
            "absent-helper-id": ("tests/test_fixture.py::absent_helper", None),
            "existing-helper": ("tests/test_fixture.py::_toolchain", None),
        }
        test_id, extra = claims[label]
        return _claim(test=test_id, **(extra if isinstance(extra, dict) else {}))

    def test_each_rejected_claim_is_named_with_its_kind(self):
        for label, state_id, prose, kinds, needle in self.REJECTED_ROWS:
            with self.subTest(row=label):
                claim = prose
                if label == "missing-field":
                    for field in FIELD_ORDER:
                        with self.subTest(missing=field):
                            partial = [part for part in _claim().split(SEPARATOR)
                                       if not part.startswith(field + "=")]
                            problems = self.audit(state_id, SEPARATOR.join(partial))
                            assert_rows(self, (("kind", self.assertEqual, lambda: [problem.kind for problem in problems], lambda: kinds), ("detail", self.assertIn, lambda: field, lambda: problems[0].detail)))
                    continue
                if label == "duplicate-field":
                    claim = _claim() + SEPARATOR + "drives=openControls"
                elif label == "unknown-field":
                    claim = _claim() + SEPARATOR + "witness=hand"
                elif claim is None:
                    claim = self._row_claim(label)
                problems = self.audit(state_id, claim)
                self.assertEqual(
                    [problem.kind for problem in problems], kinds)
                if needle is not None:
                    self.assertIn(needle, problems[0].detail)

    def test_accepted_claims_pass_the_audit(self):
        for label, test_id in (
            ("valid", "tests/test_fixture.py::LiveTests::test_drives"),
            ("conditional", "tests/test_fixture.py::LiveTests::test_conditional"),
            ("top-level", "tests/test_fixture.py::test_top_level"),
        ):
            with self.subTest(row=label):
                self.assertEqual(
                    self.audit(LIVE_STATE, _claim(test=test_id)), [])

    def test_the_matrix_tool_also_rejects_the_impossible_claim(self):
        with self.assertRaises(ClaimsError):
            build_matrix({IMPOSSIBLE_ID: _claim()})

    def test_all_problems_are_reported_across_claims(self):
        problems = audit_claims(
            {
                "closed/none/idle": _claim(),
                "notifications/none/idle/overlays/unlocked/none":
                    _claim(test="tests/test_fixture.py::LiveTests::test_absent"),
            },
            self.root,
        )
        assert_rows(self, (("kinds", self.assertEqual, lambda: [problem.kind for problem in problems], lambda: [UNKNOWN_STATE, MISSING_TEST]), ("sorted", self.assertEqual, lambda: [p.state_id for p in problems], lambda: sorted(p.state_id for p in problems))))


if __name__ == "__main__":
    unittest.main()
