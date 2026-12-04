#!/usr/bin/env python3
"""Recount the shell state matrix and audit the panel states added tonight.

The enumeration engine is :mod:`tools.qa.state_matrix`.  This module does not
rewrite it: it wraps it and adds the two things the raw enumerator cannot know.

1. **The coverage ledger.**  A claim in ``tools/qa/state_claims.json`` is honest
   only when its cited test drives the transition *and* asserts something that
   is false while the state is off.  This is the rule PR #1009 applied when it
   demoted launcher and notifications: a probe that reads a child's ``visible``
   property passes with the overlay hidden (Qt 6 inherits ``Item.visible`` down
   the tree), so it is evidence about the QML text, not about the state.  The
   audit below re-derives that verdict from the cited method body.

2. **The panel roster.**  The quick-controls and settings panels gained row
   states tonight: ``stateReadOnly``, the three-state network row, the settings
   host-status rows and the volume detail.  They are *content* inside one panel
   cell, not independent shell dimensions, so adding them to ``DIMENSIONS``
   would inflate the matrix (every menu/pointer/focus combination would be
   multiplied by every row value).  The roster names each state, its one owner
   cell, whether the shipped UI can reach it, and whether a test may honestly
   claim it.  Unreachable values are declared here rather than counted as
   missing coverage -- a row the compiled host never produces is not a gap in
   the suite.

Usage::

    python tools/qa/state_matrix_verify.py                # recount, static
    python tools/qa/state_matrix_verify.py --format roster
    python tools/qa/state_matrix_verify.py --execute      # also run each claim
    python tools/qa/state_matrix_verify.py --fail-on false-verified

Exit codes: 0 the recount is consistent; 1 ``--fail-on false-verified`` found a
claim that is true with its state off; 2 the claims file is invalid.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Dict, Iterable, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from tools.qa import state_matrix as matrix_module  # noqa: E402
from tools.qa.state_matrix import (  # noqa: E402
    COVERED,
    IMPOSSIBLE,
    MISSING,
    ClaimsError,
    Matrix,
    build_matrix,
    load_claims,
)

CLAIMS_PATH = REPO_ROOT / "tools" / "qa" / "state_claims.json"
TEST_ID_RE = re.compile(
    r"^(tests/[A-Za-z0-9_./-]+\.py)::([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:::([A-Za-z_][A-Za-z0-9_]*))?$"
)
CLAIM_FIELDS = ("test", "drives", "assert", "verified")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


# ---------------------------------------------------------------------------
# Tonight's panel states.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PanelState:
    """One content state inside a panel, mapped to its one shell cell.

    ``values`` is every value the row can take; ``reachable_values`` is the
    subset the compiled UI can actually produce.  ``unreachable`` names each
    excluded value and why -- an excluded value is never counted as missing
    coverage.
    """

    key: str
    label: str
    owner_cell: str
    qml_file: str
    qml_marker: str
    source: str
    values: Tuple[str, ...]
    reachable_values: Tuple[str, ...]
    unreachable: Dict[str, str]
    test: Optional[str]
    drive_token: str
    assert_token: str
    drive_kind: str  # "transition" | "static" | "none"
    note: str


ROW_CELL = "quick-controls/none/idle/overlays/unlocked/none"
SETTINGS_CELL = "settings/none/idle/overlays/unlocked/none"

ROW_SEMANTICS = (
    "tests/test_c100_quick_controls_row_semantics.py::"
    "RowSemanticsTests::test_a_row_with_a_status_reads_read_only_with_the_status_as_detail"
)
SETTINGS_ROWS = (
    "tests/test_c100_settings_host_status_rows.py::"
    "SettingsHostStatusRowsTests::test_read_only_marker_exists_and_is_unambiguous"
)
QUICK_VOLUME = (
    "tests/test_classic_quick_controls_state.py::"
    "RowTextAgreesWithBadgeTests::test_available_pending_and_unavailable_rows_read_one_state"
)

PANEL_STATES: Tuple[PanelState, ...] = (
    PanelState(
        key="network-available",
        label="network row: control allowed + status (AVAILABLE)",
        owner_cell=ROW_CELL,
        qml_file="prototype/classic/QuickControlsOverlay.qml",
        qml_marker="stateAvailable",
        source="#1012",
        values=("available",),
        reachable_values=(),
        unreachable={
            "available": (
                "the compiled host never returns an 'ok' control decision: "
                "QuickControlsHostStatusBackend::view() and the host-state "
                "controller both insertDecision(control, false, ...), so "
                "stateAvailable is unreachable from the shipped UI"
            )
        },
        test=ROW_SEMANTICS,
        drive_token="row_state(",
        assert_token="stateAvailable",
        drive_kind="static",
        note="first of the three values in #1012's network-row table",
    ),
    PanelState(
        key="network-pending",
        label="control row: adapter present, host has not answered (PENDING)",
        owner_cell=ROW_CELL,
        qml_file="prototype/classic/QuickControlsOverlay.qml",
        qml_marker="statePending",
        source="#1012",
        values=("pending",),
        reachable_values=(),
        unreachable={
            "pending": (
                "PENDING requires control reason 'no-host-observation'; the "
                "compiled host only emits 'no-host-interface' or "
                "'privileged-host-change', so no UI path produces it"
            )
        },
        test=ROW_SEMANTICS,
        drive_token="row_state(",
        assert_token="statePending",
        drive_kind="static",
        note="fourth control state, outside #1012's three-state table",
    ),
    PanelState(
        key="network-read-only",
        label="network row: control denied + status (READ_ONLY / stateReadOnly)",
        owner_cell=ROW_CELL,
        qml_file="prototype/classic/QuickControlsOverlay.qml",
        qml_marker="stateReadOnly",
        source="#1012",
        values=("read-only",),
        reachable_values=("read-only",),
        unreachable={},
        test=ROW_SEMANTICS,
        drive_token="row_state(",
        assert_token="stateReadOnly",
        drive_kind="static",
        note=(
            "the state #1012 made real; the cited test parses the QML and "
            "evaluates the pure mapping, so it passes with the panel closed"
        ),
    ),
    PanelState(
        key="network-unavailable",
        label="network row: no status, no control (UNAVAILABLE)",
        owner_cell=ROW_CELL,
        qml_file="prototype/classic/QuickControlsOverlay.qml",
        qml_marker="stateUnavailable",
        source="#1012",
        values=("unavailable",),
        reachable_values=("unavailable",),
        unreachable={},
        test=ROW_SEMANTICS,
        drive_token="row_state(",
        assert_token="stateUnavailable",
        drive_kind="static",
        note="third of the three values in #1012's network-row table",
    ),
    PanelState(
        key="settings-host-status",
        label="settings host-status rows (observed / absent / unreadable / unreported)",
        owner_cell=SETTINGS_CELL,
        qml_file="prototype/classic/SettingsPanel.qml",
        qml_marker="hostStatusRow",
        source="#1042",
        values=("observed", "absent", "unreadable", "unreported"),
        reachable_values=("absent",),
        unreachable={
            "observed": (
                "main.cpp creates SettingsPanel.qml with controller and "
                "overlayPriority only; it never injects hostStatus, so "
                "hostReading() always returns hostStateAbsent"
            ),
            "unreadable": (
                "no hostStatus adapter reaches the settings panel, so the "
                "trustedHostView() null branch cannot run from the UI"
            ),
            "unreported": (
                "no hostStatus adapter reaches the settings panel, so the "
                "observed !== true branch cannot run from the UI"
            ),
        },
        test=SETTINGS_ROWS,
        drive_token="function_block(",
        assert_token="readonlyMarker",
        drive_kind="static",
        note=(
            "only 'absent' is reachable until the host injects the probe "
            "into the settings panel; the test parses QML, it does not open it"
        ),
    ),
    PanelState(
        key="volume-detail",
        label="audio row volume detail (· Volume N%)",
        owner_cell=ROW_CELL,
        qml_file="prototype/classic/QuickControlsOverlay.qml",
        qml_marker='kind === "volume"',
        source="#1013",
        values=("volume",),
        reachable_values=(),
        unreachable={
            "volume": (
                "the compiled probeAudio() sets detail_kind 'audio_card' and "
                "never 'volume'; SettingsPanel's audioStatusLabel() has no "
                "volume branch either, so no shipped UI path renders it"
            )
        },
        test=QUICK_VOLUME,
        drive_token="observed_sentence(",
        assert_token=" · Volume ",
        drive_kind="static",
        note=(
            "the QML can render it, but the compiled producer never emits the "
            "detail kind; Python host_state.py can, the shipped shell cannot"
        ),
    ),
)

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
        "quick-controls network row (tonight)",
        "the only test is a static QML parse plus a pure-function call; it "
        "passes with the panel closed, so it does not drive the row state",
        "roster audit; not claimed",
    ),
    (
        "settings host-status rows (tonight)",
        "the only test parses SettingsPanel.qml; it never opens the panel and "
        "never injects hostStatus, so it passes with every row absent",
        "roster audit; not claimed",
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


@dataclass
class RowAudit:
    state: PanelState
    owner_status: str
    owner_reason: Optional[str]
    qml_present: bool
    test_present: bool
    claimable: bool
    problems: Tuple[str, ...]

    @property
    def reachable(self) -> bool:
        return len(self.state.reachable_values)

    @property
    def unreachable(self) -> int:
        return len(self.state.unreachable)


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


def audit_claim(state_id: str, claim: str) -> ClaimAudit:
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
    path = REPO_ROOT / relative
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
    return ClaimAudit(
        state_id=state_id,
        test=test_id,
        present=True,
        drives=drives,
        asserts=asserts,
        post_transition=post_transition,
        unconditionally_skipped=_unconditional_skip(node),
        conditional_skip=("skipTest" in body or "skipUnless" in body or "skipIf" in body),
        problems=tuple(problems),
    )


def audit_roster(matrix: Matrix) -> Tuple[RowAudit, ...]:
    audits = []
    for panel in PANEL_STATES:
        problems = []
        try:
            cell = matrix.cell(panel.owner_cell)
        except KeyError:
            problems.append("owner cell is not enumerated: " + panel.owner_cell)
            audits.append(RowAudit(panel, "INVALID", None, False, False, False, tuple(problems)))
            continue
        if cell.status == IMPOSSIBLE:
            problems.append(
                "owner cell is declared impossible by {}: {}".format(cell.rule_id, cell.reason)
            )
        qml_path = REPO_ROOT / panel.qml_file
        qml_present = qml_path.is_file() and panel.qml_marker in qml_path.read_text(encoding="utf-8")
        test_present = False
        if panel.test:
            test_present = audit_claim(panel.key, "test=" + panel.test).present
        for value in panel.unreachable:
            if value not in panel.values:
                problems.append("unreachable value is not declared: " + value)
            if not panel.unreachable[value].strip():
                problems.append("unreachable value has no reason: " + value)
        for value in panel.reachable_values:
            if value not in panel.values:
                problems.append("reachable value is not declared: " + value)
        if set(panel.reachable_values) & set(panel.unreachable):
            problems.append("value is both reachable and unreachable")
        if set(panel.reachable_values) | set(panel.unreachable) != set(panel.values):
            problems.append("reachability does not partition the row values")
        # A static parse can never be a transition drive, so it can never claim.
        claimable = panel.drive_kind == "transition" and test_present
        if panel.drive_kind not in ("transition", "static", "none"):
            problems.append("unknown drive_kind: " + panel.drive_kind)
        audits.append(
            RowAudit(
                panel,
                cell.status,
                cell.reason,
                qml_present,
                test_present,
                claimable,
                tuple(problems),
            )
        )
    return tuple(audits)


def _totals(audits: Iterable[RowAudit]) -> Dict[str, int]:
    values = reachable = unreachable = 0
    for audit in audits:
        values += len(audit.state.values)
        reachable += len(audit.state.reachable_values)
        unreachable += len(audit.state.unreachable)
    return {
        "panel_state_values": values,
        "panel_state_reachable": reachable,
        "panel_state_unreachable": unreachable,
    }


def render_roster(matrix: Matrix, audits: Sequence[RowAudit]) -> str:
    lines = [
        "panel-state roster (content inside a shell cell; not new shell dimensions)",
        "id order: " + " | ".join(d.name for d in matrix.dimensions),
        "",
        "{:<24} {:<52} {:<10} {:<9} {:<9} {:<8}".format(
            "KEY", "OWNER CELL", "ON BASE", "VALUES", "REACHABLE", "CLAIMABLE"
        ),
    ]
    for audit in audits:
        lines.append(
            "{:<24} {:<52} {:<10} {:<9} {:<9} {:<8}".format(
                audit.state.key,
                audit.state.owner_cell,
                "yes" if audit.qml_present else "no",
                len(audit.state.values),
                len(audit.state.reachable_values),
                "yes" if audit.claimable else "no",
            )
        )
        for value in audit.state.values:
            if value in audit.state.unreachable:
                lines.append(
                    "    {}: UNREACHABLE -- {}".format(value, audit.state.unreachable[value])
                )
            else:
                lines.append("    {}: reachable".format(value))
        if audit.problems:
            for problem in audit.problems:
                lines.append("    PROBLEM: " + problem)
    lines.append("")
    lines.append(
        "panel values {}  reachable {}  unreachable (declared, not missing) {}".format(
            *(_totals(audits)[key] for key in _totals(audits))
        )
    )
    return "\n".join(lines)


def render_counts(matrix: Matrix) -> str:
    """The count block without the 500-line missing-id dump."""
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
    for cell in matrix.cells:
        if cell.status == COVERED:
            lines.append("  COVERED {} -> {}".format(cell.state.id, cell.claim))
    return "\n".join(lines)


def render_recount(matrix: Matrix, audits: Sequence[RowAudit], claims_audit: Sequence[ClaimAudit]) -> str:
    totals = _totals(audits)
    honest = [a for a in claims_audit if a.honest]
    dishonest = [a for a in claims_audit if not a.honest]
    lines = [
        "recount: the state matrix with tonight's panels",
        "",
        render_counts(matrix),
        "",
        "claims audit: {} honest, {} rejected".format(len(honest), len(dishonest)),
    ]
    for audit in honest:
        lines.append("  HONEST {} -> {}".format(audit.state_id, audit.test))
    for audit in dishonest:
        lines.append("  REJECTED {} -> {}".format(audit.state_id, ", ".join(audit.problems)))
    lines.extend(
        [
            "",
            "panel states gained tonight: {} values in {} roster groups".format(
                totals["panel_state_values"], len(audits)
            ),
            "  matrix lists separately: 0 (they are content inside {} and {})".format(
                ROW_CELL, SETTINGS_CELL
            ),
            "  reachable from the compiled UI: {}".format(totals["panel_state_reachable"]),
            "  unreachable, declared not-missing: {}".format(totals["panel_state_unreachable"]),
            "  claimable by a transition test: {}".format(
                sum(1 for a in audits if a.claimable)
            ),
            "",
            "demotions (a claim whose assertion is true with the state off):",
        ]
    )
    for state_id, reason, evidence in DEMOTIONS:
        lines.append("  DEMOTED {} -- {} [{}]".format(state_id, reason, evidence))
    problems = [p for audit in audits for p in audit.problems]
    if problems:
        lines.append("")
        lines.append("PROBLEMS:")
        lines.extend("  " + p for p in problems)
    return "\n".join(lines)


def render_json(matrix: Matrix, audits: Sequence[RowAudit], claims_audit: Sequence[ClaimAudit]) -> str:
    document = {
        "schema": 1,
        "matrix": matrix.counts(),
        "id_order": [d.name for d in matrix.dimensions],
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
        "panel_states": [
            {
                "key": audit.state.key,
                "label": audit.state.label,
                "owner_cell": audit.state.owner_cell,
                "source": audit.state.source,
                "values": list(audit.state.values),
                "reachable_values": list(audit.state.reachable_values),
                "unreachable": audit.state.unreachable,
                "qml_present_on_base": audit.qml_present,
                "test_present": audit.test_present,
                "drive_kind": audit.state.drive_kind,
                "claimable": audit.claimable,
                "problems": list(audit.problems),
            }
            for audit in audits
        ],
        "demotions": [
            {"state": state, "reason": reason, "evidence": evidence}
            for state, reason, evidence in DEMOTIONS
        ],
        "totals": _totals(audits),
    }
    return json.dumps(document, indent=2, sort_keys=True)


def execute_claim(audit: ClaimAudit, timeout: int = 600) -> Tuple[str, str]:
    """Run one claim's test. Returns (verdict, detail)."""
    match = TEST_ID_RE.match(audit.test)
    if not match:
        return "INVALID", audit.test
    relative, first, second = match.groups()
    module = relative[:-3].replace("/", ".")
    target = module + "." + (second and (first + "." + second) or first)
    result = subprocess.run(
        [sys.executable, "-m", "unittest", target],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )
    output = result.stdout.decode("utf-8", "replace")
    tail = output.strip().splitlines()[-1] if output.strip() else ""
    if "skipped" in tail and result.returncode == 0:
        return "SKIPPED", tail
    if result.returncode == 0:
        return "PASS", tail
    return "FAIL", tail


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--claims", metavar="PATH", default=str(CLAIMS_PATH))
    parser.add_argument("--format", choices=("summary", "roster", "json"), default="summary")
    parser.add_argument(
        "--fail-on",
        choices=("false-verified",),
        help="exit 1 when a claims ledger entry is not transition-dependent",
    )
    parser.add_argument("--execute", action="store_true", help="run each claim's cited test")
    parser.add_argument("--timeout", type=int, default=600)
    arguments = parser.parse_args(argv)

    try:
        claims = load_claims(arguments.claims) if Path(arguments.claims).is_file() else {}
        matrix = build_matrix(claims)
    except ClaimsError as error:
        print("INVALID CLAIMS: {}".format(error), file=sys.stderr)
        return 2

    claims_audit = tuple(audit_claim(state_id, claim) for state_id, claim in matrix.claims.items())
    audits = audit_roster(matrix)

    if arguments.format == "json":
        print(render_json(matrix, audits, claims_audit))
    elif arguments.format == "roster":
        print(render_roster(matrix, audits))
    else:
        print(render_recount(matrix, audits, claims_audit))

    if arguments.execute:
        print("")
        print("execution in this environment:")
        for audit in claims_audit:
            verdict, detail = execute_claim(audit, arguments.timeout)
            print("  {:<8} {} ({})".format(verdict, audit.state_id, detail))

    rejected = [a for a in claims_audit if not a.honest]
    if arguments.fail_on == "false-verified" and rejected:
        print(
            "FAIL: {} claim(s) are not transition-dependent".format(len(rejected)),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # pragma: no cover - piped into head(1)
        sys.exit(0)
