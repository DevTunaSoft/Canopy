from __future__ import annotations; import ast; from contextlib import redirect_stderr, redirect_stdout; from dataclasses import dataclass; import datetime; import functools; import io; import json; from pathlib import Path; import re; import sys; import tempfile; import textwrap; import unittest; REPO_ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(REPO_ROOT)); from tools.qa import state_matrix as matrix_module  ; from tests.subtest_tables_support import assert_one_rows, assert_rows  # noqa: E402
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
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z"); FIELD_ORDER = ("test", "drives", "assert", "verified"); SEPARATOR = " | "; UNKNOWN_STATE = "unknown-state"; IMPOSSIBLE_STATE = "impossible-state"; UNNAMED_TEST = "unnamed-test"; MISSING_TEST = "missing-test"; UNCONDITIONALLY_SKIPPED = "unconditionally-skipped-test"; NOT_A_TEST = "not-a-test"; MISSING_FIELD = "missing-field"; DUPLICATE_FIELD = "duplicate-field"; INVALID_DATE = "invalid-date"; NOT_DRIVEN = "not-driven"; ASSERTION_ABSENT = "assertion-absent"
class TestLookupError(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail); self.kind = kind; self.detail = detail
@dataclass(frozen=True)
class TestSymbol:
    path: Path; class_name: str; method_name: str; skipped: bool; body: str
@dataclass(frozen=True)
class ClaimFields:
    state_id: str; test: str; drives: str; assertion: str; verified: str
@dataclass(frozen=True)
class ClaimProblem:
    state_id: str; claim: str; kind: str; detail: str
def _dotted(node: ast.AST) -> str:
    return (_dotted(node.value) + "." + node.attr if isinstance(node, ast.Attribute) and _dotted(node.value) else (node.id if isinstance(node, ast.Name) else ""))
def _literal_bool(node: ast.AST):
    is_const = isinstance(node, ast.Constant) and isinstance(node.value, bool); is_name = isinstance(node, ast.Name) and node.id in ("True", "False"); return node.value if is_const else (node.id == "True" if is_name else None)
def _decorator_skips_unconditionally(decorator: ast.AST) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator; name = _dotted(target)
    if name in ("unittest.skip", "skip", "pytest.mark.skip"): return True
    args = decorator.args if isinstance(decorator, ast.Call) else ()
    if args and name in ("unittest.skipIf", "skipIf", "pytest.mark.skipif"): return _literal_bool(args[0]) is True
    if args and name in ("unittest.skipUnless", "skipUnless"): return _literal_bool(args[0]) is False
    return False
def _body_skips_unconditionally(node: ast.AST) -> bool:
    body = getattr(node, "body", ())
    if not body: return False
    first = body[0]; call = first.value if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) else None; exc = (first.exc.func if isinstance(first.exc, ast.Call) else first.exc) if isinstance(first, ast.Raise) and first.exc is not None else None; return _dotted(call.func) in ("self.skipTest", "skipTest") if call is not None else _dotted(exc) in ("unittest.SkipTest", "SkipTest") if exc is not None else False
@functools.lru_cache(maxsize=None)
def _parse_file(path_str: str) -> tuple[ast.Module, str]:
    text = Path(path_str).read_text(encoding="utf-8"); return ast.parse(text), text
def parse_claim_fields(state_id: str, claim: object) -> ClaimFields:
    if not isinstance(claim, str): raise TestLookupError(MISSING_FIELD, "claim must be a string, got " + type(claim).__name__)
    parts = claim.split(SEPARATOR); values = {}
    for part in parts:
        key, equals, value = part.partition("="); key, value = key.strip(), value.strip()
        if not equals or not key: raise TestLookupError(MISSING_FIELD, "malformed field: " + part.strip())
        if key in values: raise TestLookupError(DUPLICATE_FIELD, "field repeated: " + key)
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
    bad, detail = next(((guard, make) for guard, make in guards if guard), (None, None))
    if bad: raise TestLookupError(MISSING_FIELD, detail(bad))
    if not DATE_RE.fullmatch(values["verified"]): raise TestLookupError(INVALID_DATE, "verified must be YYYY-MM-DD: " + values["verified"])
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
    match = TEST_ID_RE.fullmatch(test_id)
    if match is None: raise TestLookupError(MISSING_TEST, "not a tests/<file>.py::test id")
    relative, class_name, method_name = match.groups(); class_name, method_name = ((None, class_name) if method_name is None else (class_name, method_name))
    path = (Path(root) / relative).resolve(); guards = (
        (not _under(path, root), MISSING_TEST, "test id escapes the repository root"),
        (not path.is_file(), MISSING_TEST, "test file does not exist: " + relative),
    )
    failed, kind, detail = next(((f, k, d) for f, k, d in guards if f), (False, None, None))
    if failed: raise TestLookupError(kind, detail)
    tree, text = _parse_file(str(path)); class_node = next((node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name), None) if class_name else None
    if class_name and class_node is None: raise TestLookupError(MISSING_TEST, "class does not exist: " + class_name)
    owner_body = class_node.body if class_node is not None else tree.body; candidates = [node for node in owner_body
                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == method_name]
    if not candidates: raise TestLookupError(MISSING_TEST, "test method does not exist: " + (class_name + "." if class_name else "") + method_name)
    method = candidates[0]
    if not method.name.startswith("test"): raise TestLookupError(NOT_A_TEST, "named symbol is not a test: " + method.name)
    def _skips(node): return _body_skips_unconditionally(node) or any(_decorator_skips_unconditionally(i) for i in node.decorator_list)
    skipped = _skips(method) or (class_node is not None and _skips(class_node)); body = ast.get_source_segment(text, method) or ""; return TestSymbol(path, class_name or "", method_name, skipped, body)
def audit_claim(state_id: str, claim: object, root: Path = REPO_ROOT):
    try:
        matrix_module.parse_state_id(state_id)
    except ClaimsError as error:
        return [ClaimProblem(state_id, str(claim), UNKNOWN_STATE, str(error))]
    def problem(kind, detail): return [ClaimProblem(state_id, str(claim), kind, detail)]
    cell = {c.state.id: c for c in build_matrix({}).cells}.get(state_id)
    if cell is None or cell.status == IMPOSSIBLE: return problem(UNKNOWN_STATE if cell is None else IMPOSSIBLE_STATE, "state is not enumerated" if cell is None else "{}: {}".format(cell.rule_id, cell.reason))
    try:
        fields = parse_claim_fields(state_id, claim)
    except TestLookupError as error:
        return problem(error.kind, error.detail)
    if TEST_ID_RE.fullmatch(fields.test) is None: return problem(UNNAMED_TEST, "test field does not name a tests/<file>.py::test id")
    try:
        symbol = resolve_test(root, fields.test)
    except TestLookupError as error:
        return problem(error.kind, error.detail)
    if symbol.skipped: return problem(UNCONDITIONALLY_SKIPPED, "test can never run: " + fields.test)
    return next((problem(kind, detail) for failed, kind, detail in (
        (fields.drives not in symbol.body, NOT_DRIVEN, "drives token {!r} is absent from {}".format(fields.drives, fields.test)),
        (fields.assertion not in symbol.body, ASSERTION_ABSENT, "assert token {!r} is absent from {}".format(fields.assertion, fields.test)),
        (not re.search(r"\bassert", symbol.body), ASSERTION_ABSENT, "test body contains no assertion: " + fields.test),
    ) if failed), [])
def audit_claims(claims, root: Path = REPO_ROOT):
    return [problem for state_id in sorted(claims)
            for problem in audit_claim(state_id, claims[state_id], root)]
class RealClaimsFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.claims = load_claims(CLAIMS_PATH); cls.matrix = build_matrix(cls.claims)
    def test_the_shipped_ledger_is_present_trusted_and_complete(self):
        document = json.loads(CLAIMS_PATH.read_text(encoding="utf-8")); assert_rows(self, (("is_file", self.assertTrue, lambda: CLAIMS_PATH.is_file(), lambda: True), ("schema", self.assertEqual, lambda: document["schema"], lambda: 1), ("len", self.assertEqual, lambda: len(self.claims), lambda: 2), ("claims_set", self.assertEqual, lambda: set(self.claims), lambda: {"quick-controls/none/idle/overlays/unlocked/none", "settings/none/idle/overlays/unlocked/none"}), ("audit", self.assertEqual, lambda: audit_claims(self.claims, REPO_ROOT), lambda: []), ("unknown", self.assertEqual, lambda: self.matrix.unknown_claim_ids, lambda: ())))
        for state_id, claim in self.claims.items():
            with self.subTest(state_id=state_id):
                fields, symbol = parse_claim_fields(state_id, claim), resolve_test(REPO_ROOT, parse_claim_fields(state_id, claim).test); assert_one_rows(self, (("test", self.assertTrue, lambda: fields.test), ("drives", self.assertTrue, lambda: fields.drives), ("assertion", self.assertTrue, lambda: fields.assertion), ("verified", self.assertTrue, lambda: fields.verified), ("not_skipped", self.assertFalse, lambda: symbol.skipped), ("is_test", self.assertTrue, lambda: symbol.method_name.startswith("test")), ("is_file", self.assertTrue, lambda: symbol.path.is_file()))); assert_rows(self, (("drives_token", self.assertIn, lambda: fields.drives, lambda: symbol.body), ("assert_token", self.assertIn, lambda: fields.assertion, lambda: symbol.body))); assert_rows(self, (("verified_date", self.assertLessEqual, lambda: datetime.date.fromisoformat(fields.verified), lambda: datetime.date.today()), ("covered", self.assertEqual, lambda: self.matrix.cell(state_id).status, lambda: COVERED), ("has_assert", self.assertRegex, lambda: symbol.body, lambda: r"\bassert")))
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
                for _label2, expected in checks: self.assertEqual(code, expected, label)
                if label == "summary":
                    assert_rows(self, (("line", self.assertIn, lambda: "COVERED 2  MISSING 522  IMPOSSIBLE 756", lambda: out.getvalue()), ("err", self.assertEqual, lambda: err.getvalue(), lambda: "")))
                elif label == "json":
                    assert_rows(self, (("counts", self.assertEqual, lambda: json.loads(out.getvalue())["counts"], lambda: self.matrix.counts()), ("missing", self.assertEqual, lambda: json.loads(out.getvalue())["counts"]["missing"], lambda: 522)))
                else:
                    self.assertIn("522", err.getvalue())
LIVE_STATE = "launcher/none/idle/overlays/unlocked/none"; IMPOSSIBLE_ID = "launcher/open-focused/idle/overlays/locked/none"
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
    fields.update(overrides); return SEPARATOR.join("{}={}".format(key, fields[key]) for key in FIELD_ORDER)
class RejectedClaimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="canopy-state-claims-"); cls.root = Path(cls._tmp.name); tests = cls.root / "tests"; tests.mkdir(); (tests / "test_fixture.py").write_text(FIXTURE_SUITE, encoding="utf-8")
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
        fixture = "tests/test_fixture.py::LiveTests::"; live = "tests/test_fixture.py::LiveTests::test_drives"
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
        test_id, extra = claims[label]; return _claim(test=test_id, **(extra if isinstance(extra, dict) else {}))
    def test_each_rejected_claim_is_named_with_its_kind(self):
        for label, state_id, prose, kinds, needle in self.REJECTED_ROWS:
            with self.subTest(row=label):
                claim = prose
                if label == "missing-field":
                    for field in FIELD_ORDER:
                        with self.subTest(missing=field):
                            partial = [part for part in _claim().split(SEPARATOR)
                                       if not part.startswith(field + "=")]
                            problems = self.audit(state_id, SEPARATOR.join(partial)); assert_rows(self, (("kind", self.assertEqual, lambda: [problem.kind for problem in problems], lambda: kinds), ("detail", self.assertIn, lambda: field, lambda: problems[0].detail)))
                    continue
                if label == "duplicate-field":
                    claim = _claim() + SEPARATOR + "drives=openControls"
                elif label == "unknown-field":
                    claim = _claim() + SEPARATOR + "witness=hand"
                elif claim is None:
                    claim = self._row_claim(label)
                problems = self.audit(state_id, claim); self.assertEqual([p.kind for p in problems], kinds); (needle is not None) and self.assertIn(needle, problems[0].detail)
        for label, test_id in (
            ("valid", "tests/test_fixture.py::LiveTests::test_drives"),
            ("conditional", "tests/test_fixture.py::LiveTests::test_conditional"),
            ("top-level", "tests/test_fixture.py::test_top_level"),
        ):
            with self.subTest(row=label):
                self.assertEqual(
                    self.audit(LIVE_STATE, _claim(test=test_id)), [])
        with self.assertRaises(ClaimsError):
            build_matrix({IMPOSSIBLE_ID: _claim()})
        problems = audit_claims({"closed/none/idle": _claim(), "notifications/none/idle/overlays/unlocked/none": _claim(test="tests/test_fixture.py::LiveTests::test_absent")}, self.root); assert_rows(self, (("kinds", self.assertEqual, lambda: [problem.kind for problem in problems], lambda: [UNKNOWN_STATE, MISSING_TEST]), ("sorted", self.assertEqual, lambda: [p.state_id for p in problems], lambda: sorted(p.state_id for p in problems))))
if __name__ == "__main__":
    unittest.main()
