#!/usr/bin/env python3
"""Enumerate the shell's interactive states and name the ones nobody tested.

The shell's recurring interactive defects are state-shape defects: a menu that
never opened, an overlay opened underneath another, Escape closing nothing.
Each is a state the author did not have in mind. This module replaces "have in
mind" with a declaration:

* every interactive dimension is a small table (``DIMENSIONS``) whose cartesian
  product is every state the shell can be asked to present;
* combinations that cannot occur are declared with a reason (``RULES``), never
  silently dropped -- a state that is quietly excluded cannot be reviewed;
* every remaining cell is COVERED, MISSING or IMPOSSIBLE, and COVERED always
  carries the name of the test or evidence file that claims it.

Claims live in a data file, not in this module, so coverage can grow without a
code change:

    JSON   {"schema": 1, "claims": {"<state id>": "<claim>"}}
    text   <state id> -> <claim>          (# comments and blank lines allowed)

A state id is the dimension values in ``DIMENSIONS`` order joined by "/", for
example ``closed/none/idle/overlays/unlocked/none``. Reports always print the
order so an id is never ambiguous.

Usage:
    python tools/qa/state_matrix.py --claims claims.json
    python tools/qa/state_matrix.py --format matrix --only missing
    python tools/qa/state_matrix.py --fail-on missing   # CI gate

Exit codes: 0 matrix reported; 1 --fail-on triggered; 2 claims file is
invalid, repeats a state, claims an impossible state, or names a state that
does not exist in this matrix.
"""
import argparse
from dataclasses import dataclass
from itertools import product
import json
import sys
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

SCHEMA = 1

COVERED = "COVERED"
MISSING = "MISSING"
IMPOSSIBLE = "IMPOSSIBLE"

ORDERED_STATUSES = (COVERED, MISSING, IMPOSSIBLE)

MAX_CLAIM_LENGTH = 300
MAX_CLAIMS_BYTES = 1_048_576


class StateMatrixError(Exception):
    """Base error for an unusable matrix or claims file."""


class ClaimsError(StateMatrixError):
    """A claims file cannot be trusted (malformed, duplicate, contradictory)."""


@dataclass(frozen=True)
class Dimension:
    """One interactive dimension and the values it can take."""

    name: str
    values: Tuple[str, ...]


DIMENSIONS: Tuple[Dimension, ...] = (
    Dimension("panel", ("closed", "launcher", "quick-controls", "settings", "notifications")),
    Dimension("menu", ("none", "open-unfocused", "open-focused", "submenu")),
    Dimension("pointer", ("idle", "hover-dock", "hover-panel", "dragging")),
    Dimension("focus", ("none", "overlays", "dock-tile", "window-content")),
    Dimension("session", ("unlocked", "locked")),
    Dimension("input-method", ("none", "active")),
)


@dataclass(frozen=True)
class ImpossibilityRule:
    """A declared non-state. ``holds`` returns True when the state is impossible."""

    rule_id: str
    reason: str
    holds: Callable[[Mapping[str, str]], bool]


def _field(state: Mapping[str, str], name: str) -> Optional[str]:
    return state.get(name)


# Lock-screen occlusion: the lock screen owns the session, so nothing that
# needs a shell surface, hit-testing or foreign keyboard focus can exist.
RULES: Tuple[ImpossibilityRule, ...] = (
    ImpossibilityRule(
        "LOCK_PANEL",
        "the lock screen covers every shell surface; no panel flyout can be presented behind it",
        lambda s: _field(s, "session") == "locked" and _field(s, "panel") not in (None, "closed"),
    ),
    ImpossibilityRule(
        "LOCK_MENU",
        "a menu is a transient child of a panel or window surface; the lock screen dismisses it and blocks it reopening",
        lambda s: _field(s, "session") == "locked" and _field(s, "menu") not in (None, "none"),
    ),
    ImpossibilityRule(
        "LOCK_POINTER",
        "the dock and panel are not hit-testable while locked, so no hover or drag can exist",
        lambda s: _field(s, "session") == "locked" and _field(s, "pointer") not in (None, "idle"),
    ),
    ImpossibilityRule(
        "LOCK_FOCUS",
        "keyboard focus is confined to the lock overlay; window content and dock tiles cannot own focus while locked",
        lambda s: _field(s, "session") == "locked"
        and _field(s, "focus") in ("window-content", "dock-tile"),
    ),
    ImpossibilityRule(
        "MENU_FOCUS",
        "an open menu is its own focus scope; a menu with focus owner none is an unrendered menu, not a reachable state",
        lambda s: _field(s, "menu") not in (None, "none") and _field(s, "focus") == "none",
    ),
)


@dataclass(frozen=True)
class State:
    """One combination of dimension values, identified by its id."""

    id: str
    fields: Mapping[str, str]


@dataclass(frozen=True)
class Cell:
    """Coverage verdict for one state."""

    state: State
    status: str
    claim: Optional[str] = None
    rule_id: Optional[str] = None
    reason: Optional[str] = None

    def describe(self) -> str:
        if self.status == COVERED:
            return "{}: {}".format(COVERED, self.claim)
        if self.status == IMPOSSIBLE:
            return "{} ({}): {}".format(IMPOSSIBLE, self.rule_id, self.reason)
        return MISSING


@dataclass(frozen=True)
class Matrix:
    """The reported matrix plus the totals a caller may assert on."""

    dimensions: Tuple[Dimension, ...]
    cells: Tuple[Cell, ...]
    claims: Mapping[str, str]
    unknown_claim_ids: Tuple[str, ...]
    total: int
    reachable: int
    covered: int
    missing: int
    impossible: int
    impossible_by_rule: Mapping[str, int]
    reasons: Mapping[str, str]

    def cell(self, state_id: str) -> Cell:
        for cell in self.cells:
            if cell.state.id == state_id:
                return cell
        raise KeyError(state_id)

    def ids_with(self, status: str) -> Tuple[str, ...]:
        return tuple(c.state.id for c in self.cells if c.status == status)

    def missing_ids(self) -> Tuple[str, ...]:
        return tuple(sorted(self.ids_with(MISSING)))

    def counts(self) -> Dict[str, int]:
        return {
            "total": self.total,
            "reachable": self.reachable,
            "covered": self.covered,
            "missing": self.missing,
            "impossible": self.impossible,
        }


def _check_dimensions(dimensions: Sequence[Dimension]) -> Tuple[str, ...]:
    names = []
    for dimension in dimensions:
        if not isinstance(dimension, Dimension):
            raise StateMatrixError("dimension must be a Dimension: {!r}".format(dimension))
        if not dimension.name or "/" in dimension.name:
            raise StateMatrixError("dimension name must be non-empty without '/': {!r}".format(dimension.name))
        if dimension.name in names:
            raise StateMatrixError("duplicate dimension name: {}".format(dimension.name))
        if not dimension.values:
            raise StateMatrixError("dimension {} declares no values".format(dimension.name))
        seen = set()
        for value in dimension.values:
            if not isinstance(value, str) or not value or value.strip() != value:
                raise StateMatrixError(
                    "dimension {} has an empty or padded value: {!r}".format(dimension.name, value)
                )
            if any(character in value for character in "/|\t\r\n"):
                raise StateMatrixError(
                    "dimension {} value cannot contain '/', '|' or whitespace: {!r}".format(
                        dimension.name, value
                    )
                )
            if value in seen:
                raise StateMatrixError(
                    "dimension {} repeats value: {}".format(dimension.name, value)
                )
            seen.add(value)
        names.append(dimension.name)
    if not names:
        raise StateMatrixError("at least one dimension is required")
    return tuple(names)


def enumerate_states(dimensions: Sequence[Dimension] = DIMENSIONS) -> Tuple[State, ...]:
    """Return every declared combination, sorted by id (deterministic)."""
    names = _check_dimensions(dimensions)
    states = []
    for combination in product(*(dimension.values for dimension in dimensions)):
        fields = dict(zip(names, combination))
        states.append(State(id="/".join(combination), fields=fields))
    states.sort(key=lambda state: state.id)
    if len({state.id for state in states}) != len(states):
        raise StateMatrixError("state ids are not unique; a value repeats across a dimension")
    return tuple(states)


def parse_state_id(state_id: str, dimensions: Sequence[Dimension] = DIMENSIONS) -> Dict[str, str]:
    """Split a state id back into fields, rejecting anything not declared."""
    names = _check_dimensions(dimensions)
    if not isinstance(state_id, str):
        raise ClaimsError("state id must be a string, got {!r}".format(type(state_id).__name__))
    parts = state_id.split("/")
    if len(parts) != len(names):
        raise ClaimsError(
            "state id {!r} has {} fields; this matrix has {}".format(state_id, len(parts), len(names))
        )
    fields = {}
    for dimension, value in zip(dimensions, parts):
        if value not in dimension.values:
            raise ClaimsError(
                "state id {!r}: {!r} is not a declared {} value {}".format(
                    state_id, value, dimension.name, list(dimension.values)
                )
            )
        fields[dimension.name] = value
    return fields


def state_id_for(fields: Mapping[str, str], dimensions: Sequence[Dimension] = DIMENSIONS) -> str:
    """Build a state id from fields, rejecting missing or undeclared values."""
    extra = set(fields) - {dimension.name for dimension in dimensions}
    if extra:
        raise ClaimsError("unknown dimension(s): {}".format(", ".join(sorted(extra))))
    parts = []
    for dimension in dimensions:
        value = fields.get(dimension.name)
        if value not in dimension.values:
            raise ClaimsError(
                "{!r} is not a declared {} value".format(value, dimension.name)
            )
        parts.append(value)
    return "/".join(parts)


def first_impossibility(
    fields: Mapping[str, str], rules: Sequence[ImpossibilityRule] = RULES
) -> Optional[ImpossibilityRule]:
    """Return the first declared rule that forbids this state, else None."""
    for rule in rules:
        if rule.holds(fields):
            return rule
    return None


def _validate_claim(claim: object, state_id: str) -> str:
    if not isinstance(claim, str):
        raise ClaimsError("claim for {!r} must be a string, got {}".format(state_id, type(claim).__name__))
    if claim != claim.strip() or not claim:
        raise ClaimsError("claim for {!r} must be non-empty without surrounding whitespace".format(state_id))
    if len(claim) > MAX_CLAIM_LENGTH:
        raise ClaimsError("claim for {!r} exceeds {} characters".format(state_id, MAX_CLAIM_LENGTH))
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in claim):
        raise ClaimsError("claim for {!r} contains a control character".format(state_id))
    return claim


def _no_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ClaimsError("duplicate state in claims file: {!r}".format(key))
        seen[key] = value
    return seen


def _parse_json_claims(text: str) -> Dict[str, str]:
    try:
        document = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ClaimsError:
        raise
    except ValueError as error:
        raise ClaimsError("claims file is not valid JSON: {}".format(error))
    if not isinstance(document, dict):
        raise ClaimsError("claims file must be a JSON object")
    if set(document) - {"schema", "claims"}:
        raise ClaimsError(
            "unknown top-level key(s): {}".format(", ".join(sorted(set(document) - {"schema", "claims"})))
        )
    if document.get("schema") != SCHEMA:
        raise ClaimsError("claims file schema must be {} (got {!r})".format(SCHEMA, document.get("schema")))
    claims = document.get("claims", {})
    if not isinstance(claims, dict):
        raise ClaimsError("'claims' must be an object mapping state id to claim")
    return claims


def _parse_text_claims(text: str) -> Dict[str, str]:
    claims: Dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        state_id, arrow, claim = line.partition("->")
        if not arrow:
            raise ClaimsError("line {}: expected '<state id> -> <claim>'".format(number))
        state_id, claim = state_id.strip(), claim.strip()
        if not state_id:
            raise ClaimsError("line {}: empty state id".format(number))
        if state_id in claims:
            raise ClaimsError("duplicate state in claims file: {!r} (line {})".format(state_id, number))
        claims[state_id] = _validate_claim(claim, state_id)
    return claims


def parse_claims(text: str) -> Dict[str, str]:
    """Parse a claims file body (JSON or ``id -> claim`` lines)."""
    if not isinstance(text, str):
        raise ClaimsError("claims body must be text")
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("{"):
        claims = _parse_json_claims(stripped)
    else:
        claims = _parse_text_claims(text)
    for state_id, claim in claims.items():
        if not isinstance(state_id, str) or not state_id:
            raise ClaimsError("claims file has an empty or non-string state id")
        claims[state_id] = _validate_claim(claim, state_id)
    return claims


def load_claims(path) -> Dict[str, str]:
    """Read a claims file, bounds-checked and fail-closed."""
    try:
        source = Path(path)
    except (TypeError, ValueError):
        raise ClaimsError("claims path must be a path, got {!r}".format(type(path).__name__))
    try:
        size = source.stat().st_size
    except OSError as error:
        raise ClaimsError("cannot read claims file {}: {}".format(source, error))
    if size > MAX_CLAIMS_BYTES:
        raise ClaimsError("claims file exceeds {} bytes".format(MAX_CLAIMS_BYTES))
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ClaimsError("cannot read claims file {}: {}".format(source, error))
    return parse_claims(text)


def build_matrix(
    claims: Optional[Mapping[str, str]] = None,
    *,
    dimensions: Sequence[Dimension] = DIMENSIONS,
    rules: Sequence[ImpossibilityRule] = RULES,
) -> Matrix:
    """Build the matrix. ``claims`` maps state id to the claim naming it."""
    claims = {} if claims is None else dict(claims)
    states = enumerate_states(dimensions)
    known = {state.id for state in states}
    unknown = tuple(sorted(state_id for state_id in claims if state_id not in known))

    cells = []
    covered = missing = impossible = 0
    by_rule: Dict[str, int] = {}
    reasons: Dict[str, str] = {}
    for state in states:
        rule = first_impossibility(state.fields, rules)
        if rule is not None:
            if state.id in claims:
                raise ClaimsError(
                    "claim {!r} names a state declared impossible by {}: {}".format(
                        claims[state.id], rule.rule_id, rule.reason
                    )
                )
            cells.append(Cell(state, IMPOSSIBLE, rule_id=rule.rule_id, reason=rule.reason))
            impossible += 1
            by_rule[rule.rule_id] = by_rule.get(rule.rule_id, 0) + 1
            reasons[rule.rule_id] = rule.reason
        elif state.id in claims:
            cells.append(Cell(state, COVERED, claim=_validate_claim(claims[state.id], state.id)))
            covered += 1
        else:
            cells.append(Cell(state, MISSING))
            missing += 1

    total = len(states)
    reachable = total - impossible
    if covered + missing != reachable:  # pragma: no cover - invariant guard
        raise StateMatrixError("coverage does not partition the reachable states")
    return Matrix(
        dimensions=tuple(dimensions),
        cells=tuple(cells),
        claims=claims,
        unknown_claim_ids=unknown,
        total=total,
        reachable=reachable,
        covered=covered,
        missing=missing,
        impossible=impossible,
        impossible_by_rule=by_rule,
        reasons=reasons,
    )


def _legend(dimensions: Sequence[Dimension]) -> str:
    return " | ".join(dimension.name for dimension in dimensions)


def render_summary(matrix: Matrix) -> str:
    lines = [
        "state matrix: {} combinations, {} reachable, {} impossible".format(
            matrix.total, matrix.reachable, matrix.impossible
        ),
        "id order: {}".format(_legend(matrix.dimensions)),
        "COVERED {}  MISSING {}  IMPOSSIBLE {}".format(
            matrix.covered, matrix.missing, matrix.impossible
        ),
    ]
    for rule_id in sorted(matrix.impossible_by_rule):
        lines.append(
            "  impossible {}: {}  -- {}".format(
                rule_id, matrix.impossible_by_rule[rule_id], matrix.reasons[rule_id]
            )
        )
    if matrix.unknown_claim_ids:
        lines.append("unknown claims (state does not exist): {}".format(len(matrix.unknown_claim_ids)))
        lines.extend("  UNKNOWN {}".format(state_id) for state_id in matrix.unknown_claim_ids)
    covered = [cell for cell in matrix.cells if cell.status == COVERED]
    lines.append("COVERED ids ({}):".format(len(covered)))
    lines.extend("  {} -> {}".format(cell.state.id, cell.claim) for cell in covered)
    missing = matrix.missing_ids()
    lines.append("MISSING ids ({}):".format(len(missing)))
    lines.extend("  {}".format(state_id) for state_id in missing)
    return "\n".join(lines)


def render_matrix(matrix: Matrix, only: Optional[str] = None) -> str:
    columns = ("STATE", "PANEL", "MENU", "POINTER", "FOCUS", "SESSION", "INPUT", "STATUS")
    wanted = only.upper() if only else None
    rows = []
    for cell in matrix.cells:
        if wanted == "REACHABLE" and cell.status == IMPOSSIBLE:
            continue
        if wanted in ORDERED_STATUSES and cell.status != wanted:
            continue
        fields = cell.state.fields
        rows.append(
            (
                cell.state.id,
                fields.get("panel", ""),
                fields.get("menu", ""),
                fields.get("pointer", ""),
                fields.get("focus", ""),
                fields.get("session", ""),
                fields.get("input-method", ""),
                cell.describe(),
            )
        )
    widths = [len(column) for column in columns]
    for row in rows:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(value))
    lines = ["id order: {}".format(_legend(matrix.dimensions)), ""]
    lines.append("  ".join(value.ljust(widths[index]) for index, value in enumerate(columns)))
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append("  ".join(value.ljust(widths[index]) for index, value in enumerate(row)))
    lines.append("")
    lines.append(
        "rows {}  COVERED {}  MISSING {}  IMPOSSIBLE {}  total {}".format(
            len(rows), matrix.covered, matrix.missing, matrix.impossible, matrix.total
        )
    )
    return "\n".join(lines)


def render_json(matrix: Matrix) -> str:
    document = {
        "schema": SCHEMA,
        "id_order": [dimension.name for dimension in matrix.dimensions],
        "dimensions": {dimension.name: list(dimension.values) for dimension in matrix.dimensions},
        "counts": matrix.counts(),
        "impossible_by_rule": dict(sorted(matrix.impossible_by_rule.items())),
        "reasons": dict(sorted(matrix.reasons.items())),
        "unknown_claims": list(matrix.unknown_claim_ids),
        "missing_ids": list(matrix.missing_ids()),
        "cells": [
            {
                "id": cell.state.id,
                "status": cell.status,
                "claim": cell.claim,
                "rule": cell.rule_id,
                "reason": cell.reason,
            }
            for cell in matrix.cells
        ],
    }
    return json.dumps(document, indent=2, sort_keys=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--claims", metavar="PATH", help="JSON or 'id -> claim' claims file")
    parser.add_argument(
        "--format", choices=("summary", "matrix", "json"), default="summary", help="report shape"
    )
    parser.add_argument(
        "--only",
        choices=(MISSING.lower(), COVERED.lower(), IMPOSSIBLE.lower(), "reachable"),
        help="restrict --format matrix rows",
    )
    parser.add_argument(
        "--fail-on",
        choices=("missing",),
        help="exit 1 when any reachable state is unclaimed (CI gate)",
    )
    arguments = parser.parse_args(argv)

    try:
        claims = load_claims(arguments.claims) if arguments.claims else {}
        matrix = build_matrix(claims)
    except ClaimsError as error:
        print("INVALID CLAIMS: {}".format(error), file=sys.stderr)
        return 2

    if arguments.format == "json":
        print(render_json(matrix))
    elif arguments.format == "matrix":
        print(render_matrix(matrix, arguments.only))
    else:
        print(render_summary(matrix))

    if matrix.unknown_claim_ids:
        print(
            "INVALID CLAIMS: {} claim(s) name a state that does not exist; "
            "coverage was not counted for them".format(len(matrix.unknown_claim_ids)),
            file=sys.stderr,
        )
        return 2
    if arguments.fail_on == "missing" and matrix.missing:
        print("FAIL: {} reachable state(s) unclaimed".format(matrix.missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # e.g. piped into head(1); the report was already written
        sys.exit(0)
