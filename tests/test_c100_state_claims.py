"""Verify every claim in ``tools/qa/state_claims.json`` against the real suite.

A claim in the state matrix is only honest when it names a state that exists,
that the declared rules do not forbid, and a test id that really exists and is
not skipped unconditionally.  This module audits the shipped claims file at
both levels:

* the matrix must report every claimed state COVERED (the tool itself rejects
  unknown and impossible claim keys);
* the claim text must name a ``tests/...py::[Class::]test_name`` id whose
  source contains that test and whose class/method is not unconditionally
  skipped.

The negative controls build a tiny synthetic suite in a temporary directory so
the audit can be proven to reject a state that does not exist, an impossible
state, a missing test and an unconditionally skipped test.

Run with:
    python -m unittest tests.test_c100_state_claims -v
"""
from __future__ import annotations

import ast
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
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

UNKNOWN_STATE = "unknown-state"
IMPOSSIBLE_STATE = "impossible-state"
UNNAMED_TEST = "unnamed-test"
MISSING_TEST = "missing-test"
UNCONDITIONALLY_SKIPPED = "unconditionally-skipped-test"
NOT_A_TEST = "not-a-test"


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
def _parse_file(path_str: str) -> ast.Module:
    return ast.parse(Path(path_str).read_text(encoding="utf-8"))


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

    tree = _parse_file(str(path))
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
    return TestSymbol(path, class_name or "", method_name, skipped)


def audit_claims(claims, root: Path = REPO_ROOT):
    """Return every reason a claim cannot be trusted, in state-id order."""
    matrix = build_matrix({})
    cells = {cell.state.id: cell for cell in matrix.cells}
    problems = []

    for state_id in sorted(claims):
        claim = claims[state_id]
        try:
            matrix_module.parse_state_id(state_id)
        except ClaimsError as error:
            problems.append(
                ClaimProblem(state_id, claim, UNKNOWN_STATE, str(error))
            )
            continue
        cell = cells.get(state_id)
        if cell is None:
            problems.append(
                ClaimProblem(
                    state_id, claim, UNKNOWN_STATE, "state is not enumerated"
                )
            )
            continue
        if cell.status == IMPOSSIBLE:
            problems.append(
                ClaimProblem(
                    state_id,
                    claim,
                    IMPOSSIBLE_STATE,
                    "{}: {}".format(cell.rule_id, cell.reason),
                )
            )
            continue

        match = TEST_ID_RE.search(claim)
        if match is None:
            problems.append(
                ClaimProblem(
                    state_id,
                    claim,
                    UNNAMED_TEST,
                    "claim does not name a tests/<file>.py::test id",
                )
            )
            continue
        test_id = match.group(0)
        try:
            symbol = resolve_test(root, test_id)
        except TestLookupError as error:
            problems.append(
                ClaimProblem(state_id, claim, error.kind, error.detail)
            )
            continue
        if symbol.skipped:
            problems.append(
                ClaimProblem(
                    state_id,
                    claim,
                    UNCONDITIONALLY_SKIPPED,
                    "test can never run: " + test_id,
                )
            )
    return problems


class RealClaimsFileTests(unittest.TestCase):
    """The shipped claims file: three states, every one proven."""

    @classmethod
    def setUpClass(cls):
        cls.claims = load_claims(CLAIMS_PATH)
        cls.matrix = build_matrix(cls.claims)

    def test_claims_file_is_present_and_loads(self):
        self.assertTrue(CLAIMS_PATH.is_file())
        document = json.loads(CLAIMS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], 1)

    def test_claims_file_declares_the_three_driven_states(self):
        self.assertEqual(len(self.claims), 3)
        self.assertEqual(
            set(self.claims),
            {
                "launcher/none/idle/overlays/unlocked/none",
                "notifications/none/idle/overlays/unlocked/none",
                "settings/none/idle/overlays/unlocked/none",
            },
        )

    def test_every_claim_is_covered(self):
        for state_id in self.claims:
            with self.subTest(state_id=state_id):
                self.assertEqual(self.matrix.cell(state_id).status, COVERED)

    def test_no_claim_names_a_missing_or_impossible_state(self):
        self.assertEqual(audit_claims(self.claims, REPO_ROOT), [])
        for state_id in self.claims:
            self.assertEqual(self.matrix.cell(state_id).status, COVERED)

    def test_every_claim_text_names_its_test_id(self):
        for state_id, claim in self.claims.items():
            with self.subTest(state_id=state_id):
                found = TEST_ID_RE.findall(claim)
                self.assertEqual(len(found), 1)
                self.assertIn("{}::".format(found[0][0]), claim)

    def test_every_named_test_exists_and_can_run(self):
        for state_id, claim in self.claims.items():
            test_id = TEST_ID_RE.search(claim).group(0)
            with self.subTest(test_id=test_id):
                symbol = resolve_test(REPO_ROOT, test_id)
                self.assertFalse(symbol.skipped)
                self.assertTrue(symbol.method_name.startswith("test"))
                self.assertTrue(symbol.path.is_file())

    def test_counts_after_claiming(self):
        self.assertEqual(self.matrix.total, 1280)
        self.assertEqual(self.matrix.reachable, 524)
        self.assertEqual(self.matrix.impossible, 756)
        self.assertEqual(self.matrix.covered, 3)
        self.assertEqual(self.matrix.missing, 521)

    def test_claimed_ids_are_not_listed_as_missing(self):
        missing = set(self.matrix.missing_ids())
        self.assertEqual(len(missing), 521)
        for state_id in self.claims:
            self.assertNotIn(state_id, missing)

    def test_no_unknown_claim_ids(self):
        self.assertEqual(self.matrix.unknown_claim_ids, ())

    def test_cli_summary_reports_the_same_partition(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--claims", str(CLAIMS_PATH)])
        self.assertEqual(code, 0)
        self.assertIn("COVERED 3  MISSING 521  IMPOSSIBLE 756", out.getvalue())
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
        self.assertEqual(document["counts"]["missing"], 521)

    def test_fail_on_missing_still_fails_on_521(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = main(["--claims", str(CLAIMS_PATH), "--fail-on", "missing"])
        self.assertEqual(code, 1)
        self.assertIn("521", err.getvalue())


LIVE_STATE = "launcher/none/idle/overlays/unlocked/none"
IMPOSSIBLE_ID = "launcher/open-focused/idle/overlays/locked/none"

FIXTURE_SUITE = textwrap.dedent(
    """
    import unittest

    def _toolchain():
        return None

    def test_top_level():
        pass

    class LiveTests(unittest.TestCase):
        def test_runs(self):
            pass

        @unittest.skipUnless(_toolchain(), "conditional")
        def test_conditional(self):
            pass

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
        self.assertEqual(
            self.audit(
                LIVE_STATE, "tests/test_fixture.py::LiveTests::test_runs"
            ),
            [],
        )

    def test_a_conditionally_skipped_test_is_accepted(self):
        self.assertEqual(
            self.audit(
                LIVE_STATE,
                "tests/test_fixture.py::LiveTests::test_conditional",
            ),
            [],
        )

    def test_a_top_level_test_is_accepted(self):
        self.assertEqual(
            self.audit(LIVE_STATE, "tests/test_fixture.py::test_top_level"), []
        )

    def test_claim_naming_a_truncated_state_does_not_exist(self):
        problems = self.audit("closed/none/idle", "tests/test_fixture.py::test_top_level")
        self.assertEqual([problem.kind for problem in problems], [UNKNOWN_STATE])
        self.assertIn("fields", problems[0].detail)

    def test_claim_naming_a_state_value_that_does_not_exist(self):
        problems = self.audit(
            "launcher/none/idle/overlays/unlocked/bogus",
            "tests/test_fixture.py::test_top_level",
        )
        self.assertEqual([problem.kind for problem in problems], [UNKNOWN_STATE])

    def test_claim_for_an_impossible_state_is_rejected(self):
        problems = self.audit(
            IMPOSSIBLE_ID, "tests/test_fixture.py::test_top_level"
        )
        self.assertEqual(
            [problem.kind for problem in problems], [IMPOSSIBLE_STATE]
        )
        self.assertIn("LOCK_PANEL", problems[0].detail)

    def test_the_matrix_tool_also_rejects_the_impossible_claim(self):
        with self.assertRaises(ClaimsError):
            build_matrix({IMPOSSIBLE_ID: "tests/test_fixture.py::test_top_level"})

    def test_claim_naming_a_missing_file_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, "tests/test_absent.py::test_top_level"
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])
        self.assertIn("test_absent.py", problems[0].detail)

    def test_claim_naming_a_missing_class_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, "tests/test_fixture.py::AbsentTests::test_runs"
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])

    def test_claim_naming_a_missing_method_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, "tests/test_fixture.py::LiveTests::test_absent"
        )
        self.assertEqual([problem.kind for problem in problems], [MISSING_TEST])

    def test_claim_naming_an_unconditionally_skipped_class(self):
        problems = self.audit(
            LIVE_STATE,
            "tests/test_fixture.py::SkippedClassTests::test_never",
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_an_unconditionally_skipped_method(self):
        problems = self.audit(
            LIVE_STATE,
            "tests/test_fixture.py::LiveTests::test_skip_decorated",
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_skip_if_true_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, "tests/test_fixture.py::LiveTests::test_skip_if_true"
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_naming_a_method_that_skips_in_its_body_is_rejected(self):
        problems = self.audit(
            LIVE_STATE, "tests/test_fixture.py::LiveTests::test_skip_in_body"
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNCONDITIONALLY_SKIPPED]
        )

    def test_claim_without_a_test_id_is_rejected(self):
        problems = self.audit(LIVE_STATE, "the launcher opens")
        self.assertEqual([problem.kind for problem in problems], [UNNAMED_TEST])

    def test_a_helper_name_is_not_a_test_id(self):
        self.assertEqual(
            self.kinds(LIVE_STATE, "tests/test_fixture.py::absent_helper"),
            [MISSING_TEST],
        )

    def test_an_existing_helper_is_not_a_test(self):
        self.assertEqual(
            self.kinds(LIVE_STATE, "tests/test_fixture.py::_toolchain"),
            [NOT_A_TEST],
        )

    def test_all_problems_are_reported_across_claims(self):
        problems = audit_claims(
            {
                "closed/none/idle": "tests/test_fixture.py::test_top_level",
                "notifications/none/idle/overlays/unlocked/none":
                    "tests/test_fixture.py::LiveTests::test_absent",
            },
            self.root,
        )
        self.assertEqual(
            [problem.kind for problem in problems], [UNKNOWN_STATE, MISSING_TEST]
        )
        self.assertEqual([p.state_id for p in problems], sorted(p.state_id for p in problems))


if __name__ == "__main__":
    unittest.main()
