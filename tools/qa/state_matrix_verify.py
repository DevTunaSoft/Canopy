#!/usr/bin/env python3
"""Recount the shell state matrix and audit every claim in the claims ledger.

The enumeration engine is :mod:`tools.qa.state_matrix`.  This module does not
rewrite it: it wraps it and adds the one thing the raw enumerator cannot know.

**The coverage ledger.**  A claim in ``tools/qa/state_claims.json`` is honest
only when its cited test drives the transition *and* asserts something that is
false while the state is off.  This is the rule PR #1009 applied when it
demoted launcher and notifications: a probe that reads a child's ``visible``
property passes with the overlay hidden (Qt 6 inherits ``Item.visible`` down
the tree), so it is evidence about the QML text, not about the state.  The
audit below re-derives that verdict from the cited method body.

The counts this module prints are the counts ``docs/QUALITY.md`` must carry.
``foundation_report()`` compares the two and is called by
``tools/check_foundation.py``, so a coverage claim cannot drift away from the
number in the docs without failing the ``foundation`` job.

Usage::

    python tools/qa/state_matrix_verify.py                # recount + docs check
    python tools/qa/state_matrix_verify.py --format json
    python tools/qa/state_matrix_verify.py --execute      # also run each claim
    python tools/qa/state_matrix_verify.py --fail-on false-verified

Exit codes: 0 the recount is consistent and the docs agree; 1
``--fail-on false-verified`` found a claim that is true with its state off; 2
the claims file is invalid; 3 the docs figure disagrees with the tool.

``--execute`` is extra evidence, not the coverage count.  When a cited test
needs a compiled binary that is not present, the run is reported as ``SKIP``
with the reason the test printed; it is never reported as ``PASS``.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Dict, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from tools.qa.state_matrix import (  # noqa: E402
    COVERED,
    ClaimsError,
    Matrix,
    build_matrix,
    load_claims,
)

CLAIMS_RELATIVE = Path("tools") / "qa" / "state_claims.json"
QUALITY_RELATIVE = Path("docs") / "QUALITY.md"
CLAIMS_PATH = REPO_ROOT / CLAIMS_RELATIVE
QUALITY_PATH = REPO_ROOT / QUALITY_RELATIVE
CLAIMS_COMMAND = "python tools/qa/state_matrix_verify.py --claims tools/qa/state_claims.json"
TEST_ID_RE = re.compile(
    r"^(tests/[A-Za-z0-9_./-]+\.py)::([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:::([A-Za-z_][A-Za-z0-9_]*))?$"
)
CLAIM_FIELDS = ("test", "drives", "assert", "verified")
# A claim whose cited test can skip must name the prerequisite it needs here.
# The suite-outcome guard accepts a SKIP only when this token appears in the
# reason the test printed; a claim without it may never count a skip.
SKIP_FIELD = "skip"
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

# Claims that were (or would have been) counted as verified and are not.
DEMOTIONS: Tuple[Tuple[str, str, str], ...] = (
    (
        "launcher/none/idle/overlays/unlocked/none",
        "the cited probe reads the grid surface's visible (!catalogueEmpty), "
        "which is true while the overlay root is hidden; openLauncher() is "
        "not required",
        "PR #1009 demotion; re-derived by audit_claim()",
    ),
    (
        "notifications/none/idle/overlays/unlocked/none",
        "the cited probe reads the disclosure's visible property, which Qt 6 "
        "inherits from a parent and which is true before openCenter() runs "
        "(emptyMessage() is non-empty on a closed centre)",
        "PR #1009 demotion, explained by PR #1015",
    ),
    (
        "quick-controls/none/idle/overlays/unlocked/none",
        "PR #1009's claim cites tests/test_c100_state_claims_quick_controls.py "
        "against a QuickControlsBridge class that this trunk's main.cpp no "
        "longer declares; the test does not exist here, so the state is "
        "missing rather than covered",
        "rebase finding 2026-12-04; #1066 measured 2 on its older base",
    ),
)


@dataclass
class ClaimAudit:
    state_id: str
    test: str
    present: bool
    drives: bool
    asserts: bool
    post_transition: bool
    unconditionally_skipped: bool
    conditional_skip: bool
    problems: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def honest(self) -> bool:
        return (
            self.present
            and self.drives
            and self.asserts
            and self.post_transition
            and not self.unconditionally_skipped
            and not self.problems
        )


def _split_claim(claim: str) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for part in claim.split("|"):
        key, sep, value = part.strip().partition("=")
        if sep:
            fields[key.strip()] = value.strip()
    return fields


def _find_method(path: Path, class_name: Optional[str], method_name: str):
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError):
        return None, ""
    body_owner = tree
    if class_name:
        body_owner = next(
            (node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name),
            None,
        )
        if body_owner is None:
            return None, source
    for node in body_owner.body:
        if isinstance(node, ast.FunctionDef) and node.name == method_name:
            return node, source
    return None, source


def _method_text(node: ast.AST, source: str) -> str:
    try:
        return ast.get_source_segment(source, node) or ""
    except Exception:  # pragma: no cover - defensive
        return ""


def _skip_decorator(node: ast.AST) -> bool:
    """True when the method is decorated to skip on any condition."""
    for decorator in getattr(node, "decorator_list", ()):
        name = ""
        if isinstance(decorator, ast.Attribute):
            name = decorator.attr
        elif isinstance(decorator, ast.Name):
            name = decorator.id
        if name in ("skip", "skipIf", "skipUnless"):
            return True
    return False


def _unconditional_skip(node: ast.AST) -> bool:
    for decorator in getattr(node, "decorator_list", ()):
        name = ""
        if isinstance(decorator, ast.Attribute):
            name = decorator.attr
        elif isinstance(decorator, ast.Name):
            name = decorator.id
        if name == "skip":
            return True
        if name == "skipIf" and decorator.args:
            arg = decorator.args[0]
            if isinstance(arg, ast.Constant) and arg.value is True:
                return True
    body = getattr(node, "body", ())
    if body:
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call):
            func = first.value.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "skipTest":
                return True
    return False


def audit_claim(state_id: str, claim: str, root: Path = REPO_ROOT) -> ClaimAudit:
    fields = _split_claim(claim)
    problems = []
    for required in CLAIM_FIELDS:
        if not fields.get(required):
            problems.append("missing field: " + required)
    test_id = fields.get("test", "")
    match = TEST_ID_RE.match(test_id)
    if not match:
        problems.append("test id is not tests/<file>.py::[Class::]method")
        return ClaimAudit(state_id, test_id, False, False, False, False, False, False, tuple(problems))
    relative, first, second = match.groups()
    class_name, method_name = (first, second) if second else (None, first)
    path = Path(root) / relative
    node, source = _find_method(path, class_name, method_name)
    if node is None:
        problems.append("test method not found: " + test_id)
        return ClaimAudit(state_id, test_id, False, False, False, False, False, False, tuple(problems))
    body = _method_text(node, source)
    drive_token = fields.get("drives", "")
    assert_token = fields.get("assert", "")
    drives = bool(drive_token) and drive_token in body
    asserts = bool(assert_token) and assert_token in body
    post_transition = drives and asserts and body.find(drive_token) < body.find(assert_token)
    if not drives:
        problems.append("drives token absent from the cited method: " + drive_token)
    if not asserts:
        problems.append("assert token absent from the cited method: " + assert_token)
    if drives and asserts and not post_transition:
        problems.append("assert token precedes the drive; it is not post-transition")
    if not re.search(r"\bassert", body):
        problems.append("method body contains no assertion")
    verified = fields.get("verified", "")
    if verified and not DATE_RE.match(verified):
        problems.append("verified is not YYYY-MM-DD: " + verified)
    declared_skip = fields.get(SKIP_FIELD, "")
    conditional_skip = (
        "skipTest" in body
        or "SkipTest" in body
        or "skipUnless" in body
        or "skipIf" in body
        or _skip_decorator(node)
    )
    if conditional_skip and not declared_skip:
        problems.append(
            "cited test can skip and the claim does not declare {}=".format(SKIP_FIELD)
        )
    if declared_skip and declared_skip not in source:
        problems.append(
            "declared {} prerequisite is absent from the test module: {}".format(
                SKIP_FIELD, declared_skip
            )
        )
    return ClaimAudit(
        state_id=state_id,
        test=test_id,
        present=True,
        drives=drives,
        asserts=asserts,
        post_transition=post_transition,
        unconditionally_skipped=_unconditional_skip(node),
        conditional_skip=conditional_skip,
        problems=tuple(problems),
    )


def unittest_id(test_id: str) -> str:
    """``tests/x.py::Class::method`` -> the id a unittest report carries.

    ``tools/run_tests.py`` discovers with ``tests`` as the top-level directory,
    so the report id is ``test_x.Class.method`` (no ``tests.`` prefix).  The
    ``tests.`` form is accepted too, for a runner that discovers from the root.
    """
    match = TEST_ID_RE.match(test_id)
    if not match:
        return ""
    relative, first, second = match.groups()
    module = relative[:-3].replace("/", ".")
    if module.startswith("tests."):
        module = module[len("tests."):]
    parts = [module, first]
    if second:
        parts.append(second)
    return ".".join(parts)


def _outcome_for(outcomes, dotted: str):
    if dotted in outcomes:
        return outcomes[dotted]
    return outcomes.get("tests." + dotted)


def execution_problems(
    claims: Dict[str, str], records: Sequence[Mapping]
) -> Tuple[str, ...]:
    """Name every claim the suite did not prove by a passing test.

    A missing record means the cited test never ran.  ``success`` is the only
    outcome that counts.  A ``skip`` counts only when the claim declared the
    prerequisite in ``skip=`` and the test's own printed reason names it; any
    other skip, failure or error is a claim with no passing test behind it.
    """
    outcomes = {}
    for record in records:
        if isinstance(record, Mapping) and "id" in record:
            outcomes[str(record["id"])] = record
    problems = []
    for state_id in sorted(claims):
        fields = _split_claim(claims[state_id])
        dotted = unittest_id(fields.get("test", ""))
        record = _outcome_for(outcomes, dotted)
        if record is None:
            problems.append(
                "{}: the cited test never ran in the suite: {}".format(
                    state_id, dotted or fields.get("test", "")
                )
            )
            continue
        outcome = record.get("outcome")
        if outcome == "success":
            continue
        declared = fields.get(SKIP_FIELD, "")
        reason = str(record.get("message") or "")
        if outcome == "skip" and declared and declared in reason:
            continue
        problems.append(
            "{}: the cited test ended {} and does not prove the state: {}".format(
                state_id, outcome, dotted
            )
        )
    return tuple(problems)


def measured_counts(matrix: Matrix) -> Dict[str, int]:
    return {
        "total": matrix.total,
        "reachable": matrix.reachable,
        "impossible": matrix.impossible,
        "covered": matrix.covered,
        "missing": matrix.missing,
    }


def covered_states(matrix: Matrix) -> Tuple[Tuple[str, str], ...]:
    return tuple((cell.state.id, cell.claim) for cell in matrix.cells if cell.status == COVERED)


# ---------------------------------------------------------------------------
# The docs figure.
# ---------------------------------------------------------------------------
DOC_SECTION = "state matrix coverage"
DOC_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|"
)
DOC_KEYS = ("total", "reachable", "impossible", "covered", "missing")


def documented_counts(path: Path = QUALITY_PATH) -> Optional[Dict[str, int]]:
    """Read the five counts from the state-matrix row under its heading."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    start = None
    headings = ("## " + DOC_SECTION, "### " + DOC_SECTION)
    for index, line in enumerate(lines):
        if line.strip().lower() in headings:
            start = index
            break
    if start is None:
        return None
    for line in lines[start:start + 20]:
        match = DOC_ROW_RE.match(line.strip())
        if match:
            return dict(zip(DOC_KEYS, (int(value) for value in match.groups())))
    return None


def docs_disagreements(
    matrix: Matrix, path: Path = QUALITY_PATH
) -> Tuple[str, ...]:
    """Name every count that differs between the tool and docs/QUALITY.md."""
    measured = measured_counts(matrix)
    documented = documented_counts(path)
    if documented is None:
        return (
            "docs/QUALITY.md has no numeric state-matrix row under 'State matrix coverage'",
        )
    problems = []
    for key in DOC_KEYS:
        if documented[key] != measured[key]:
            problems.append(
                "docs/QUALITY.md says {} {} but the tool measures {}".format(
                    documented[key], key, measured[key]
                )
            )
    try:
        quality = path.read_text(encoding="utf-8")
    except OSError:
        quality = ""
    if CLAIMS_COMMAND not in quality:
        problems.append(
            "docs/QUALITY.md does not name the command that produces the figure: " + CLAIMS_COMMAND
        )
    return tuple(problems)


def foundation_report(
    root: Path = REPO_ROOT, claims_path: Optional[Path] = None
) -> Tuple[Tuple[str, ...], str]:
    """The fast check ``tools/check_foundation.py`` runs.

    Returns ``(errors, summary)``.  Any dishonest claim, invalid ledger or
    docs/tool disagreement is an error; the summary always carries the five
    measured counts so the foundation job prints the number it enforced.
    """
    claims_file = Path(claims_path) if claims_path else Path(root) / CLAIMS_RELATIVE
    quality = Path(root) / QUALITY_RELATIVE
    errors = []
    if not claims_file.is_file():
        errors.append("state claims ledger missing: " + str(CLAIMS_RELATIVE))
        return tuple(errors), "state matrix not measured (ledger missing)"
    try:
        claims = load_claims(claims_file)
        matrix = build_matrix(claims)
    except ClaimsError as error:
        errors.append("invalid state claims ledger: {}".format(error))
        return tuple(errors), "state matrix not measured (ledger invalid)"
    for state_id, claim in matrix.claims.items():
        audit = audit_claim(state_id, claim, root=Path(root))
        if not audit.honest:
            errors.append(
                "claim is not transition-dependent: {} ({})".format(
                    state_id, "; ".join(audit.problems) or "unknown"
                )
            )
    errors.extend(docs_disagreements(matrix, quality))
    counts = measured_counts(matrix)
    summary = (
        "{total} total, {reachable} reachable, {impossible} impossible, "
        "{covered} covered, {missing} missing".format(**counts)
    )
    return tuple(errors), summary


def render_counts(matrix: Matrix) -> str:
    """The count block without a dump of all 522 missing ids."""
    lines = [
        "state matrix: {} combinations, {} reachable, {} impossible".format(
            matrix.total, matrix.reachable, matrix.impossible
        ),
        "id order: " + " | ".join(d.name for d in matrix.dimensions),
        "COVERED {}  MISSING {}  IMPOSSIBLE {}".format(
            matrix.covered, matrix.missing, matrix.impossible
        ),
    ]
    for rule_id in sorted(matrix.impossible_by_rule):
        lines.append(
            "  impossible {}: {}".format(rule_id, matrix.impossible_by_rule[rule_id])
        )
    for state_id, claim in covered_states(matrix):
        lines.append("  COVERED {} -> {}".format(state_id, claim))
    return "\n".join(lines)


def render_recount(
    matrix: Matrix,
    claims_audit: Sequence[ClaimAudit],
    docs_problems: Sequence[str],
) -> str:
    honest = [a for a in claims_audit if a.honest]
    dishonest = [a for a in claims_audit if not a.honest]
    lines = [
        "recount: the state matrix against the claims ledger",
        "",
        render_counts(matrix),
        "",
        "claims audit: {} honest, {} rejected".format(len(honest), len(dishonest)),
    ]
    for audit in honest:
        lines.append("  HONEST {} -> {}".format(audit.state_id, audit.test))
    for audit in dishonest:
        lines.append("  REJECTED {} -> {}".format(audit.state_id, ", ".join(audit.problems)))
    lines.append("")
    if docs_problems:
        lines.append("docs: DISAGREE")
        lines.extend("  " + problem for problem in docs_problems)
    else:
        lines.append("docs: agree with the tool")
    lines.append("")
    lines.append("demotions (a claim whose assertion is true with the state off):")
    for state_id, reason, evidence in DEMOTIONS:
        lines.append("  DEMOTED {} -- {} [{}]".format(state_id, reason, evidence))
    return "\n".join(lines)


def render_json(
    matrix: Matrix,
    claims_audit: Sequence[ClaimAudit],
    docs_problems: Sequence[str],
    execution: Sequence[Tuple[str, str, str]] = (),
) -> str:
    document = {
        "schema": 1,
        "matrix": matrix.counts(),
        "id_order": [d.name for d in matrix.dimensions],
        "covered": [
            {"state": state_id, "claim": claim}
            for state_id, claim in covered_states(matrix)
        ],
        "claims": [
            {
                "state": audit.state_id,
                "test": audit.test,
                "honest": audit.honest,
                "drives": audit.drives,
                "asserts": audit.asserts,
                "post_transition": audit.post_transition,
                "unconditionally_skipped": audit.unconditionally_skipped,
                "conditional_skip": audit.conditional_skip,
                "problems": list(audit.problems),
            }
            for audit in claims_audit
        ],
        "docs": {"agree": not docs_problems, "problems": list(docs_problems)},
        "execution": [
            {"verdict": verdict, "state": state_id, "detail": detail}
            for verdict, state_id, detail in execution
        ],
        "demotions": [
            {"state": state, "reason": reason, "evidence": evidence}
            for state, reason, evidence in DEMOTIONS
        ],
    }
    return json.dumps(document, indent=2, sort_keys=True)


# ---------------------------------------------------------------------------
# Execution: a skip is named, never a pass.
# ---------------------------------------------------------------------------
SKIP_RE = re.compile(r"skipped '([^']*)'")
SKIP_COUNT_RE = re.compile(r"OK \(skipped=\d+\)")


def classify_execution(returncode: int, output: str) -> Tuple[str, str]:
    """Turn a unittest subprocess result into PASS, SKIP or FAIL.

    A zero exit with a skip marker is a named skip.  Only a zero exit with no
    skip marker is a pass.  The reason is the one the test printed, so the
    caller can say which binary is missing.
    """
    lines = output.strip().splitlines()
    tail = lines[-1] if lines else ""
    if returncode == 0:
        match = SKIP_RE.search(output)
        if match:
            return "SKIP", match.group(1).strip() or "test skipped without a reason"
        if SKIP_COUNT_RE.search(output):
            return "SKIP", "test skipped without a printed reason"
        return "PASS", tail
    return "FAIL", tail


def execute_claim(audit: ClaimAudit, timeout: int = 600) -> Tuple[str, str]:
    """Run one claim's test.  Returns (verdict, detail)."""
    match = TEST_ID_RE.match(audit.test)
    if not match:
        return "FAIL", "invalid test id: " + audit.test
    relative, first, second = match.groups()
    module = relative[:-3].replace("/", ".")
    target = module + "." + (second and (first + "." + second) or first)
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "-v", target],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )
    output = result.stdout.decode("utf-8", "replace")
    return classify_execution(result.returncode, output)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--claims", metavar="PATH", default=str(CLAIMS_PATH))
    parser.add_argument("--format", choices=("summary", "json"), default="summary")
    parser.add_argument(
        "--fail-on",
        choices=("false-verified",),
        help="exit 1 when a claims ledger entry is not transition-dependent",
    )
    parser.add_argument("--execute", action="store_true", help="run each claim's cited test")
    parser.add_argument("--timeout", type=int, default=600)
    arguments = parser.parse_args(argv)

    claims_file = Path(arguments.claims)
    if not claims_file.is_file():
        print("INVALID CLAIMS: ledger not found: {}".format(claims_file), file=sys.stderr)
        return 2
    try:
        claims = load_claims(claims_file)
        matrix = build_matrix(claims)
    except ClaimsError as error:
        print("INVALID CLAIMS: {}".format(error), file=sys.stderr)
        return 2

    claims_audit = tuple(audit_claim(state_id, claim) for state_id, claim in matrix.claims.items())
    docs_problems = docs_disagreements(matrix)

    execution: Tuple[Tuple[str, str, str], ...] = ()
    if arguments.execute:
        rows = []
        for audit in claims_audit:
            verdict, detail = execute_claim(audit, arguments.timeout)
            rows.append((verdict, audit.state_id, detail))
        execution = tuple(rows)

    if arguments.format == "json":
        print(render_json(matrix, claims_audit, docs_problems, execution))
    else:
        print(render_recount(matrix, claims_audit, docs_problems))
        if arguments.execute:
            print("")
            print("execution (a SKIP is not a pass):")
            for verdict, state_id, detail in execution:
                if verdict == "SKIP":
                    print("  SKIP     {} -- {}".format(state_id, detail))
                else:
                    print("  {:<8} {} ({})".format(verdict, state_id, detail))
            passes = sum(1 for verdict, _, _ in execution if verdict == "PASS")
            skips = sum(1 for verdict, _, _ in execution if verdict == "SKIP")
            fails = sum(1 for verdict, _, _ in execution if verdict == "FAIL")
            print("  executed: {} pass, {} skip, {} fail".format(passes, skips, fails))

    rejected = [a for a in claims_audit if not a.honest]
    unproven = []
    for verdict, state_id, detail in execution:
        if verdict == "PASS":
            continue
        fields = _split_claim(matrix.claims[state_id])
        declared = fields.get(SKIP_FIELD, "")
        if verdict == "SKIP" and declared and declared in detail:
            continue
        unproven.append((state_id, verdict, detail))
    if arguments.execute and unproven:
        for state_id, verdict, detail in unproven:
            print(
                "FAIL: {} was {} and does not prove the state ({})".format(
                    state_id, verdict.lower(), detail
                ),
                file=sys.stderr,
            )
        print(
            "FAIL: {} claim(s) have no passing test behind them".format(len(unproven)),
            file=sys.stderr,
        )
        return 1
    if arguments.fail_on == "false-verified" and rejected:
        print(
            "FAIL: {} claim(s) are not transition-dependent".format(len(rejected)),
            file=sys.stderr,
        )
        return 1
    if docs_problems:
        print("FAIL: docs/QUALITY.md disagrees with the tool", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # pragma: no cover - piped into head(1)
        sys.exit(0)
