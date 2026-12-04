"""Validate the driven plan for the ten uncovered acceptance-critical states.

``tools/qa/state_matrix.py`` reports the honest number: three of 524 reachable
states are covered and 521 are not.  Ten of the missing states are accepted as
critical because the suite has never driven a real QML scene for pointer, drag,
menu, lock or input-method behaviour:

    menu open with an item focused      quick controls open
    dock tile hovered                   dock hover with keyboard focus
    a window focused                    a drag in progress
    a locked session                    an active input method
    pointer over the quick-controls panel
    pointer over the notification-centre panel

This module does not claim any of them as covered.  It validates
``tests/fixtures/state_matrix_guest_plan.json``, which turns each missing state
into a plan: what has to be true for it to exist, which driver produces it (key,
pointer, D-Bus call or none), and the exact observable that proves it.  A state
that this host cannot drive (no logind session, no IBus) stays in the plan with
``guest_only: true`` and a reason instead of being deleted.

The fixture also pins the matrix's own totals.  If the dimensions, rules or
claims move, the totals change and this test fails, naming which counter moved,
so a new plan has to be written instead of a stale one being trusted.

Run with:
    python -m unittest tests.test_c100_state_matrix_guest -v
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import sys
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
)

PLAN_PATH = REPO_ROOT / "tests" / "fixtures" / "state_matrix_guest_plan.json"
CLAIMS_PATH = REPO_ROOT / "tools" / "qa" / "state_claims.json"
QML_DIR = REPO_ROOT / "prototype" / "classic"

# The ten states named as acceptance-critical.  The plan must describe exactly
# these ids; substituting a nearby state does not close the gap.
EXPECTED_IDS = (
    "closed/open-focused/idle/overlays/unlocked/none",
    "quick-controls/none/idle/overlays/unlocked/none",
    "closed/none/hover-dock/none/unlocked/none",
    "closed/none/hover-dock/dock-tile/unlocked/none",
    "closed/none/idle/window-content/unlocked/none",
    "closed/none/dragging/window-content/unlocked/none",
    "closed/none/idle/overlays/locked/none",
    "closed/none/idle/window-content/unlocked/active",
    "quick-controls/none/hover-panel/overlays/unlocked/none",
    "notifications/none/hover-panel/overlays/unlocked/none",
)

DRIVER_KINDS = ("key", "pointer", "dbus", "none")

# A guest-only entry must say which guest facility is missing, not just "no".
GUEST_ONLY_MARKERS = ("logind", "ibus")

QML_OBJECT_NAME_RE = re.compile(r'objectName:\s*"([^"]+)"')


def load_plan(path: Path = PLAN_PATH):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def qml_object_names(directory: Path = QML_DIR):
    """Every objectName declared in the Classic QML at this revision."""
    names = set()
    for path in sorted(directory.glob("*.qml")):
        names.update(QML_OBJECT_NAME_RE.findall(path.read_text(encoding="utf-8")))
    return names


def _entry_label(entry) -> str:
    if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"]:
        return entry["id"]
    return "<missing id>"


def validate_entry(entry, matrix, object_names):
    """Return every reason one plan entry cannot be trusted, in reading order."""
    label = _entry_label(entry)
    problems = []

    def problem(message):
        problems.append("{}: {}".format(label, message))

    if not isinstance(entry, dict):
        return ["{}: entry must be an object".format(label)]
    state_id = entry.get("id")
    if not isinstance(state_id, str) or not state_id:
        problem("id must be a non-empty string")
        return problems

    try:
        matrix_module.parse_state_id(state_id)
    except ClaimsError as error:
        problem("id is not a state in this matrix ({})".format(error))
        return problems
    try:
        cell = matrix.cell(state_id)
    except KeyError:
        problem("id is not enumerated by the matrix")
        return problems

    if cell.status == IMPOSSIBLE:
        problem(
            "id is declared impossible by {}: {}".format(cell.rule_id, cell.reason)
        )
    elif cell.status == COVERED:
        problem("id is already claimed as COVERED by the matrix ({})".format(cell.claim))
    elif cell.status != MISSING:
        problem("id has unexpected matrix status {}".format(cell.status))

    if not isinstance(entry.get("label"), str) or not entry["label"].strip():
        problem("label must be a non-empty string")

    requires = entry.get("requires")
    if not isinstance(requires, list) or len(requires) < 2:
        problem("requires must list at least two preconditions")
    elif any(not isinstance(item, str) or not item.strip() for item in requires):
        problem("requires entries must be non-empty strings")

    driver = entry.get("driver")
    if not isinstance(driver, dict):
        problem("driver must be an object with kind and steps")
    else:
        if driver.get("kind") not in DRIVER_KINDS:
            problem(
                "driver kind {!r} is not one of {}".format(
                    driver.get("kind"), ", ".join(DRIVER_KINDS)
                )
            )
        steps = driver.get("steps")
        if not isinstance(steps, list) or not steps:
            problem("driver steps must be a non-empty list")
        elif any(not isinstance(step, str) or not step.strip() for step in steps):
            problem("driver steps must be non-empty strings")

    observable = entry.get("observable")
    if not isinstance(observable, dict):
        problem("observable must be an object naming what proves the state")
    else:
        target = observable.get("target")
        if not isinstance(target, str) or not target.strip():
            problem("observable target must be a non-empty string")
        elif target not in object_names:
            problem(
                "observable target {!r} is not an objectName in the Classic QML".format(
                    target
                )
            )
        if not isinstance(observable.get("probe"), str) or not observable["probe"].strip():
            problem("observable probe must be a non-empty string")
        if "equals" not in observable:
            problem("observable must state the expected value under 'equals'")
        if not isinstance(observable.get("note"), str) or not observable["note"].strip():
            problem("observable note must be a non-empty string")
        if "within" in observable and (
            not isinstance(observable["within"], str) or not observable["within"].strip()
        ):
            problem("observable within must be a non-empty string when present")

    guest_only = entry.get("guest_only")
    if not isinstance(guest_only, bool):
        problem("guest_only must be a boolean")
    else:
        reason = entry.get("guest_reason")
        if guest_only:
            if not isinstance(reason, str) or not reason.strip():
                problem("guest-only entry must carry a guest_reason")
            elif not any(marker in reason.lower() for marker in GUEST_ONLY_MARKERS):
                problem("guest_reason must name the missing guest facility")
        elif reason not in (None, ""):
            problem("guest_reason is set but guest_only is false")

    return problems


def validate_plan(plan, matrix, object_names, expected_ids=EXPECTED_IDS):
    """Return every reason the whole plan cannot be trusted."""
    problems = []
    if not isinstance(plan, dict):
        return ["plan must be a JSON object"]
    if plan.get("schema") != 1:
        problems.append("schema must be 1 (got {!r})".format(plan.get("schema")))

    entries = plan.get("entries")
    if not isinstance(entries, list):
        return problems + ["entries must be a list"]

    ids = []
    for entry in entries:
        problems.extend(validate_entry(entry, matrix, object_names))
        ids.append(entry.get("id") if isinstance(entry, dict) else None)

    expected = tuple(expected_ids)
    if len(entries) != len(expected):
        problems.append(
            "plan declares {} entries; the ten critical states need {}".format(
                len(entries), len(expected)
            )
        )
    if len(ids) != len(set(ids)):
        problems.append("plan repeats a state id")
    missing = sorted(set(expected) - set(ids))
    extra = sorted(set(ids) - set(expected))
    if missing:
        problems.append("critical state(s) not planned: {}".format(", ".join(missing)))
    if extra:
        problems.append("unexpected state(s) planned: {}".format(", ".join(extra)))
    return problems


def count_drift(pinned, live):
    """Pairs of counters that moved, as ``key: pinned -> live`` strings."""
    drift = []
    for key in sorted(set(pinned) | set(live)):
        if pinned.get(key) != live.get(key):
            drift.append("{}: {!r} -> {!r}".format(key, pinned.get(key), live.get(key)))
    return drift


class StateMatrixGuestPlanTests(unittest.TestCase):
    """The plan names ten real states, no more, and pins the matrix it targets."""

    @classmethod
    def setUpClass(cls):
        cls.plan = load_plan()
        cls.claims = load_claims(CLAIMS_PATH)
        cls.matrix = build_matrix(cls.claims)
        cls.object_names = qml_object_names()
        cls.entries = cls.plan["entries"]
        cls.by_id = {entry["id"]: entry for entry in cls.entries}

    # -- the fixture describes real, still-missing states -----------------

    def test_fixture_loads_and_pins_schema_one(self):
        self.assertEqual(self.plan["schema"], 1)
        self.assertEqual(len(self.entries), 10)

    def test_fixture_declares_exactly_the_ten_critical_states(self):
        self.assertEqual(set(self.by_id), set(EXPECTED_IDS))
        self.assertEqual(tuple(entry["id"] for entry in self.entries), EXPECTED_IDS)

    def test_every_planned_id_exists_in_the_matrix(self):
        for state_id in EXPECTED_IDS:
            with self.subTest(state_id=state_id):
                fields = matrix_module.parse_state_id(state_id)
                self.assertEqual(
                    matrix_module.state_id_for(fields), state_id
                )

    def test_every_planned_id_is_reachable(self):
        for state_id in EXPECTED_IDS:
            with self.subTest(state_id=state_id):
                cell = self.matrix.cell(state_id)
                self.assertNotEqual(cell.status, IMPOSSIBLE)
                self.assertIsNone(cell.rule_id)

    def test_no_planned_id_is_claimed_as_covered(self):
        for state_id in EXPECTED_IDS:
            with self.subTest(state_id=state_id):
                cell = self.matrix.cell(state_id)
                self.assertEqual(cell.status, MISSING)
                self.assertIsNone(cell.claim)
        self.assertEqual(set(EXPECTED_IDS) & set(self.claims), set())

    def test_every_entry_passes_validation(self):
        self.assertEqual(validate_plan(self.plan, self.matrix, self.object_names), [])
        for entry in self.entries:
            with self.subTest(state_id=entry["id"]):
                self.assertEqual(
                    validate_entry(entry, self.matrix, self.object_names), []
                )

    def test_every_entry_names_a_driver_with_steps(self):
        for entry in self.entries:
            with self.subTest(state_id=entry["id"]):
                driver = entry["driver"]
                self.assertIn(driver["kind"], DRIVER_KINDS)
                self.assertTrue(driver["steps"])
                self.assertTrue(all(step.strip() for step in driver["steps"]))

    def test_every_entry_names_an_observable_that_exists_in_the_qml(self):
        for entry in self.entries:
            with self.subTest(state_id=entry["id"]):
                observable = entry["observable"]
                self.assertIn(observable["target"], self.object_names)
                self.assertTrue(observable["probe"].strip())
                self.assertIn("equals", observable)

    # -- undrivable states stay in the plan, with a reason ----------------

    def test_undrivable_states_are_guest_only_with_a_reason(self):
        guest_only = [entry for entry in self.entries if entry["guest_only"]]
        self.assertEqual(
            {entry["id"] for entry in guest_only},
            {
                "closed/none/idle/overlays/locked/none",
                "closed/none/idle/window-content/unlocked/active",
            },
        )
        for entry in guest_only:
            with self.subTest(state_id=entry["id"]):
                reason = entry["guest_reason"]
                self.assertTrue(reason and reason.strip())
                self.assertTrue(
                    any(marker in reason.lower() for marker in GUEST_ONLY_MARKERS)
                )

    def test_guest_only_states_are_still_planned_and_missing(self):
        for state_id in (
            "closed/none/idle/overlays/locked/none",
            "closed/none/idle/window-content/unlocked/active",
        ):
            with self.subTest(state_id=state_id):
                self.assertIn(state_id, self.by_id)
                self.assertEqual(self.matrix.cell(state_id).status, MISSING)

    # -- the matrix totals are pinned; drift must name itself ------------

    def test_pinned_dimension_order_matches_the_matrix(self):
        live = [dimension.name for dimension in self.matrix.dimensions]
        self.assertEqual(self.plan["matrix"]["id_order"], live)

    def test_pinned_counts_match_the_matrix(self):
        pinned = self.plan["matrix"]["counts"]
        drift = count_drift(pinned, self.matrix.counts())
        self.assertEqual(
            drift, [], "matrix totals moved since the plan was written: " + "; ".join(drift)
        )
        self.assertEqual(pinned["reachable"], 524)
        self.assertEqual(pinned["covered"], 3)
        self.assertEqual(pinned["missing"], 521)

    def test_pinned_impossible_by_rule_matches_the_matrix(self):
        pinned = self.plan["matrix"]["impossible_by_rule"]
        drift = count_drift(pinned, dict(self.matrix.impossible_by_rule))
        self.assertEqual(
            drift,
            [],
            "impossible-rule counts moved since the plan was written: " + "; ".join(drift),
        )

    def test_count_drift_names_every_counter_that_moved(self):
        pinned = {"total": 1280, "reachable": 524, "covered": 3, "missing": 521}
        live = {"total": 1280, "reachable": 525, "covered": 4, "missing": 521}
        self.assertEqual(
            count_drift(pinned, live),
            ["covered: 3 -> 4", "reachable: 524 -> 525"],
        )

    # -- negative controls: the validator refuses a dishonest plan -------

    def _entry_with(self, **changes):
        entry = copy.deepcopy(self.entries[0])
        entry.update(changes)
        return entry

    def _entry_without(self, key):
        entry = copy.deepcopy(self.entries[0])
        del entry[key]
        return entry

    def test_validator_rejects_a_nonexistent_id(self):
        entry = self._entry_with(id="closed/none/idle/overlays/unlocked/ibus")
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("not a state in this matrix" in item for item in problems))

    def test_validator_rejects_an_impossible_id(self):
        entry = self._entry_with(id="launcher/open-focused/idle/overlays/locked/none")
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("declared impossible by LOCK_PANEL" in item for item in problems))

    def test_validator_rejects_a_covered_id(self):
        entry = self._entry_with(id="launcher/none/idle/overlays/unlocked/none")
        self.assertEqual(self.matrix.cell(entry["id"]).status, COVERED)
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("already claimed as COVERED" in item for item in problems))

    def test_validator_rejects_an_entry_without_an_observable(self):
        entry = self._entry_without("observable")
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("observable must be an object" in item for item in problems))

    def test_validator_rejects_an_observable_outside_the_scene(self):
        entry = copy.deepcopy(self.entries[0])
        entry["observable"]["target"] = "canopyStateThatDoesNotExist"
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("is not an objectName" in item for item in problems))

    def test_validator_rejects_a_driver_without_steps(self):
        entry = copy.deepcopy(self.entries[0])
        entry["driver"] = {"kind": "key", "steps": []}
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("driver steps" in item for item in problems))

    def test_validator_rejects_an_unknown_driver_kind(self):
        entry = copy.deepcopy(self.entries[0])
        entry["driver"] = {"kind": "telepathy", "steps": ["wish for it"]}
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("driver kind" in item for item in problems))

    def test_validator_rejects_guest_only_without_a_reason(self):
        entry = copy.deepcopy(self.entries[0])
        entry["guest_only"] = True
        entry["guest_reason"] = None
        problems = validate_entry(entry, self.matrix, self.object_names)
        self.assertTrue(any("must carry a guest_reason" in item for item in problems))

    def test_validator_rejects_a_plan_that_drops_a_state(self):
        plan = copy.deepcopy(self.plan)
        del plan["entries"][3]
        problems = validate_plan(plan, self.matrix, self.object_names)
        self.assertTrue(any("critical state(s) not planned" in item for item in problems))


if __name__ == "__main__":
    unittest.main()
