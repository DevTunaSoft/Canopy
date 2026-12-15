"""The dock activation outcome contract, including ``focused`` end to end.

PR #1114 gave every Classic dock tile one outcome and one log line in the
grammar ``launched | focused | preview | panel | refused:<reason>``, and named
``focused`` as *documented, not produced*. #1099 implemented the raise, #1115
produces its input, and the two surfaces are merged: the raise now reports on
#1114's ``DockDisclosure`` card and speaks through #1114's
``logDockActivated()`` vocabulary. This module tests the table where those
pieces meet, without depending on any of them:

    decided state  ->  intent      ->  CANOPY_DOCK_ACTIVATED line  ->  surface

Everything in the first half is a pure fold over
``canopy_features.dock.dock_activation_outcome``; no Qt, no display, no X
server, no window manager and no guest is touched. The tests are SYNTHETIC: the
facts are constructed below, so that half is a contract proof, not runtime
evidence that a window came forward. ``MergedSurfaceTests`` then reads the
compiled host source and asserts that the shell really speaks this table
through the merged mechanism -- ``reportDockFocus()`` -> ``logDockActivated()``
and ``DockDisclosure::show()`` -- and not through the deleted
``openLauncher``/``selectionMessage`` surface.

The six required states, plus the in-window tiles and the ordering rule, are
enumerated in ``STATE_TABLE`` and asserted row by row.
"""
from __future__ import annotations

import re
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from canopy_features.dock import dock_activation_outcome as table
from tests.subtest_tables_support import assert_rows


LINE = re.compile(
    r'^CANOPY_DOCK_ACTIVATED "([^"]+)" (\S+)'
    r'(?: requested=(\d+) observed=(\d+) active=(\w+))?$')

CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = CLASSIC / "main.cpp"

# The application adapters that can answer FOCUS: four carry the intent gate,
# two (#1114's ungated adapters) test liveness directly.
APP_BRIDGES = (
    "FilesDockLaunchBridge",
    "BrowserDockLaunchBridge",
    "MailDockLaunchBridge",
    "IntentDockBridge",
    "RemainingDockLaunchBridge",
    "TerminalDockLaunchBridge",
)


from tests.subtest_tables_support import assert_rows
def class_body(source: str, name: str) -> str:
    """The brace-balanced body of ``class <name>``."""
    start = source.index("class " + name)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + name)


def function_body(source: str, signature: str) -> str:
    """The brace-balanced body of the first *definition* of ``signature``."""
    pos = 0
    while True:
        start = source.find(signature, pos)
        if start < 0:
            raise AssertionError("signature not found: " + signature)
        brace = source.find("{", start)
        semi = source.find(";", start)
        if brace != -1 and (semi == -1 or brace < semi):
            opening = brace
            break
        pos = (semi + 1) if semi != -1 else (start + 1)
    depth = 0
    for index in range(opening, len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + signature)

def window(window_id=11, owner="Browser", pid_app=None, class_app=None):
    """One observer row; by default both evidence channels agree with `owner`."""
    if pid_app is None:
        pid_app = owner
    if class_app is None:
        class_app = owner
    return table.WindowFact(window_id, owner, pid_app, class_app)


def facts(tile, **kwargs):
    kwargs.setdefault("installed", True)
    if table.SURFACES[tile] in ("preview", "location"):
        # A preview click reports the state it produced. The default is the
        # open view every existing case models; a test that cares passes its
        # own observed boolean.
        kwargs.setdefault("preview_visible", True)
    return table.ClickFacts(tile, **kwargs)


def attributed(tile, **kwargs):
    kwargs.setdefault("installed", True)
    kwargs.setdefault("running", True)
    kwargs.setdefault("authorised", True)
    kwargs.setdefault("windows", (window(11, tile),))
    kwargs.setdefault("raise_accepted", True)
    if table.SURFACES[tile] in ("preview", "location"):
        kwargs.setdefault("preview_visible", True)
    return table.ClickFacts(tile, **kwargs)


# ---------------------------------------------------------------------------
# The table itself: every row a click can land in, with the one token it earns.
# ---------------------------------------------------------------------------
STATE_TABLE = (
    # label, facts, intent, token
    ("not installed",
     lambda: facts("Photos", installed=False, launch_accepted=False),
     "REJECT", "refused:unavailable"),
    ("present but hidden",
     lambda: facts("Photos", installed=True, hidden=True),
     "REJECT", "refused:hidden"),
    ("installed, stopped",
     lambda: facts("Mail", launch_accepted=True, launch_observed=True),
     "LAUNCH", "launched"),
    ("installed, accepted but unobservable",
     lambda: facts("Mail", launch_accepted=True, launch_unobservable=True),
     "LAUNCH", "requested"),
    ("installed, accepted but unobserved",
     lambda: facts("Mail", launch_accepted=True),
     "LAUNCH", "requested"),
    ("installed, accepted and watched to end",
     lambda: facts("Mail", launch_accepted=True, launch_ended=True),
     "LAUNCH", "refused:launch_unverified"),
    ("installed, launch refused",
     lambda: facts("Mail", launch_accepted=False),
     "LAUNCH", "refused:unavailable"),
    ("running, attributed live window",
     lambda: attributed("Browser"),
     "FOCUS", "focused"),
    ("running, no window",
     lambda: attributed("Browser", windows=()),
     "FOCUS", "refused:no_window"),
    ("running, unattributed window",
     lambda: attributed("Browser", windows=(window(12, "", "Browser", "Mail"),)),
     "FOCUS", "refused:no_window"),
    ("wayland",
     lambda: attributed("Terminal", backend="wayland"),
     "FOCUS", "refused:unsupported"),
    ("xcb but unauthorised",
     lambda: attributed("Terminal", authorised=False),
     "REJECT", "refused:no_grant"),
    ("launcher disabled while running",
     lambda: attributed("Browser", launcher_enabled=False),
     "IGNORE", "refused:intent_ignore"),
    ("launcher disabled while stopped",
     lambda: facts("Music", launcher_enabled=False),
     "REJECT", "refused:intent_reject"),
)


class VocabularyTests(unittest.TestCase):
    """#1114's grammar, with exactly two tokens added: focused and requested."""

    def test_the_bare_tokens_are_1114_vocabulary_plus_focused_and_requested(self):
        # The three #1114 produced are untouched; the two additions are the
        # focus token and the launch whose program could not be named.
        assert_rows(self, (
            ("line 174", self.assertEqual, lambda: set(table.BARE_OUTCOMES), lambda: {'launched', 'preview', 'panel', 'focused', 'requested'}),
            ("line 179", self.assertEqual, lambda: set(table.BARE_OUTCOMES) - {'focused', 'requested'}, lambda: {'launched', 'preview', 'panel'}),
            ("line 181", self.assertEqual, lambda: len(table.BARE_OUTCOMES), lambda: 5),
        ))

    def test_focused_is_now_produced_and_not_only_documented(self):
        outcome = table.decide(attributed("Browser"))
        assert_rows(self, (
            ("line 185", self.assertEqual, lambda: outcome.token, lambda: 'focused'),
            ("line 186", self.assertEqual, lambda: outcome.line, lambda: 'CANOPY_DOCK_ACTIVATED "Browser" focused requested=11 observed=0 active=not_observed'),
        ))

    def test_every_outcome_matches_the_1114_line_grammar(self):
        seen = set()
        for label, make, _intent, _token in STATE_TABLE:
            with self.subTest(state=label):
                outcome = table.decide(make())
                match = LINE.match(outcome.line)
                self.assertIsNotNone(match, outcome.line)
                self.assertEqual(match.group(1), outcome.tile)
                self.assertEqual(match.group(2), outcome.token)
                seen.add(outcome.token)
        self.assertIn("focused", seen)

    def test_one_click_writes_exactly_one_activation_line(self):
        for label, make, _intent, _token in STATE_TABLE:
            with self.subTest(state=label):
                outcome = table.decide(make())
                self.assertEqual(outcome.line.count("CANOPY_DOCK_ACTIVATED"), 1)
                self.assertFalse(
                    outcome.focus_log.startswith("CANOPY_DOCK_ACTIVATED"),
                    "the focus diagnostic must not be a second activation line")

    def test_every_refusal_reason_is_documented(self):
        for label, make, _intent, token in STATE_TABLE:
            if not token.startswith("refused:"):
                continue
            with self.subTest(state=label):
                outcome = table.decide(make())
                self.assertIn(outcome.reason, table.REASONS)
                self.assertEqual(outcome.reason, token.split(":", 1)[1])

    def test_an_accepted_launch_that_was_not_observed_is_requested_with_no_card(self):
        # The measured guest defect: GIO accepted the request, nothing was
        # spawned or seen, and the tile said `launched`. The other half of the
        # same defect was the over-correction: carding every accepted click as
        # `refused:launch_unverified` when the application had in fact opened.
        # An accepted request that matched nothing is neither.
        for observed in (None, False):
            with self.subTest(observed=observed):
                outcome = table.decide(facts("Mail", launch_accepted=True,
                                             launch_observed=observed))
                self.assertEqual(outcome.token, "requested")
                self.assertFalse(outcome.refused)
                self.assertEqual(outcome.reason, "")
                self.assertEqual(outcome.message, "")
                self.assertEqual(outcome.line,
                                 'CANOPY_DOCK_ACTIVATED "Mail" requested')

    def test_only_a_watched_death_earns_the_unverified_card(self):
        # A pid this tree was handed, that was alive and then was not: the
        # launch was watched and did not survive, so the card is owed.
        outcome = table.decide(facts("Mail", launch_accepted=True,
                                     launch_ended=True))
        assert_rows(self, (
            ("line 240", self.assertEqual, lambda: outcome.token, lambda: 'refused:launch_unverified'),
            ("line 241", self.assertEqual, lambda: outcome.reason, lambda: 'launch_unverified'),
        ))
        self.assertTrue(outcome.message.startswith("Mail "))
        self.assertIn("could not be verified", outcome.message)
        # The two observations are mutually exclusive, and both need a launch.
        with self.assertRaises(table.OutcomeError):
            facts("Mail", launch_accepted=True, launch_ended=True,
                  launch_observed=True)
        with self.assertRaises(table.OutcomeError):
            facts("Mail", launch_accepted=False, launch_ended=True)
        with self.assertRaises(table.OutcomeError):
            facts("Mail", launch_ended=True)

    def test_only_an_observed_process_earns_launched(self):
        for observed in (True,):
            with self.subTest(observed=observed):
                self.assertEqual(
                    table.decide(facts("Mail", launch_accepted=True,
                                       launch_observed=observed)).token,
                    "launched")
        # A launch refused outright keeps its existing reason and text.
        refused = table.decide(facts("Mail", launch_accepted=False))
        assert_rows(self, (
            ("line 262", self.assertEqual, lambda: refused.token, lambda: 'refused:unavailable'),
            ("line 263", self.assertEqual, lambda: refused.message, lambda: 'Mail could not be launched'),
        ))

    def test_an_unobservable_launch_is_requested_and_shows_no_card(self):
        # Accepted, but the entry named no program to watch. Neither `launched`
        # (nothing was observed) nor a refusal (nothing failed) is true: the
        # click claims the request and nothing else.
        outcome = table.decide(facts("Mail", launch_accepted=True,
                                     launch_unobservable=True))
        self.assertEqual(outcome.token, "requested")
        self.assertFalse(outcome.refused)
        self.assertEqual(outcome.message, "", "an unobservable request shows no card")
        assert_rows(self, (
            ("line 274", self.assertEqual, lambda: outcome.reason, lambda: ''),
            ("line 275", self.assertEqual, lambda: outcome.verification, lambda: table.VERIFICATION_NONE),
            ("line 276", self.assertEqual, lambda: outcome.line, lambda: 'CANOPY_DOCK_ACTIVATED "Mail" requested'),
        ))
        # The fact is only meaningful for an accepted launch: the fold refuses
        # to pair it with a launch that never happened.
        with self.assertRaises(table.OutcomeError):
            facts("Mail", launch_accepted=False, launch_unobservable=True)
        with self.assertRaises(table.OutcomeError):
            facts("Mail", launch_unobservable=True)

    def test_the_table_is_total(self):
        # Every row resolves, and every row resolves to the token it documents.
        for label, make, intent, token in STATE_TABLE:
            with self.subTest(state=label):
                outcome = table.decide(make())
                self.assertEqual(outcome.intent, intent)
                self.assertEqual(outcome.token, token)


class StateTests(unittest.TestCase):
    """The six required states, one test each, with intent and surface text."""

    def test_not_installed_refuses_and_says_so(self):
        outcome = table.decide(facts("Photos", installed=False,
                                     launch_accepted=False))
        assert_rows(self, (
            ("outcome.intent", self.assertEqual, lambda: outcome.intent, lambda: "REJECT"),
            ("outcome.token", self.assertEqual, lambda: outcome.token, lambda: "refused:unavailable"),
            ("Photos", self.assertIn, lambda: "Photos", lambda: outcome.message),
            ("not installed", self.assertIn, lambda: "not installed", lambda: outcome.message),
        ))

    def test_a_hidden_entry_is_present_and_never_called_absent(self):
        # The conflation: one boolean answered two questions. An entry that
        # exists and this session does not show is presence; the sentence must
        # name the exclusion and may not deny the program.
        hidden = table.decide(facts("Photos", installed=True, hidden=True))
        assert_rows(self, (
            ("line 311", self.assertEqual, lambda: hidden.intent, lambda: 'REJECT'),
            ("line 312", self.assertEqual, lambda: hidden.token, lambda: 'refused:hidden'),
            ("line 313", self.assertEqual, lambda: hidden.reason, lambda: 'hidden'),
            ("line 314", self.assertIn, lambda: 'hidden from this session', lambda: hidden.message),
        ))
        # Negative control: the same tile with no entry at all still says so,
        # and the two answers are different tokens, not one word for both.
        absent = table.decide(facts("Photos", installed=False))
        assert_rows(self, (
            ("absent.token", self.assertEqual, lambda: absent.token, lambda: "refused:unavailable"),
            ("not installed", self.assertIn, lambda: "not installed", lambda: absent.message),
            ("not installed #2", self.assertNotIn, lambda: "not installed", lambda: hidden.message),
            ("hidden.token", self.assertNotEqual, lambda: hidden.token, lambda: absent.token),
        ))

    def test_a_hidden_entry_may_not_also_be_absent(self):
        # "present but hidden" and "installed=false" contradict each other;
        # accepting both would let the conflation back in as a valid state.
        with self.assertRaises(table.OutcomeError):
            facts("Photos", installed=False, hidden=True)

    def test_installed_and_stopped_launches(self):
        outcome = table.decide(facts("Mail", launch_accepted=True,
                                     launch_observed=True))
        assert_rows(self, (
            ("outcome.intent", self.assertEqual, lambda: outcome.intent, lambda: "LAUNCH"),
            ("outcome.token", self.assertEqual, lambda: outcome.token, lambda: "launched"),
            ("outcome.window_id", self.assertEqual, lambda: outcome.window_id, lambda: 0),
        ))

    def test_launch_that_gio_refuses_is_a_named_refusal(self):
        outcome = table.decide(facts("Mail", launch_accepted=False))
        assert_rows(self, (
            ("line 342", self.assertEqual, lambda: outcome.token, lambda: 'refused:unavailable'),
            ("line 343", self.assertIn, lambda: 'could not be launched', lambda: outcome.message),
        ))

    def test_running_with_an_attributed_live_window_focuses(self):
        outcome = table.decide(attributed("Browser", windows=(
            window(4194307, "Browser"),)))
        assert_rows(self, (
            ("line 348", self.assertEqual, lambda: outcome.intent, lambda: 'FOCUS'),
            ("line 349", self.assertEqual, lambda: outcome.token, lambda: 'focused'),
            ("line 350", self.assertEqual, lambda: outcome.window_id, lambda: 4194307),
            ("line 351", self.assertEqual, lambda: outcome.verification, lambda: 'request'),
            ("line 352", self.assertEqual, lambda: outcome.focus_log, lambda: 'CANOPY_DOCK_FOCUS_RAISE_REQUESTED "Browser" 4194307'),
            ("line 355", self.assertEqual, lambda: outcome.message, lambda: ''),
        ))

    def test_running_with_no_window_refuses_no_window(self):
        outcome = table.decide(attributed("Browser", windows=()))
        assert_rows(self, (
            ("line 359", self.assertEqual, lambda: outcome.intent, lambda: 'FOCUS'),
            ("line 360", self.assertEqual, lambda: outcome.token, lambda: 'refused:no_window'),
            ("line 361", self.assertEqual, lambda: outcome.focus_log, lambda: 'CANOPY_DOCK_FOCUS_RAISE_FAILED "Browser" no-live-window'),
            ("line 363", self.assertIn, lambda: 'is running; focus is unavailable', lambda: outcome.message),
        ))

    def test_running_with_only_an_unattributed_window_refuses_no_window(self):
        contested = window(12, owner="", pid_app="Browser", class_app="Mail")
        outcome = table.decide(attributed("Browser", windows=(contested,)))
        assert_rows(self, (
            ("outcome.token", self.assertEqual, lambda: outcome.token, lambda: "refused:no_window"),
            ("focused", self.assertNotIn, lambda: "focused", lambda: outcome.line),
            ("12", self.assertNotIn, lambda: "12", lambda: outcome.line),
            ("12 #2", self.assertNotIn, lambda: "12", lambda: outcome.focus_log),
        ))

    def test_wayland_refuses_instead_of_pretending(self):
        outcome = table.decide(attributed("Terminal", backend="wayland"))
        assert_rows(self, (
            ("line 377", self.assertEqual, lambda: outcome.intent, lambda: 'FOCUS'),
            ("line 378", self.assertEqual, lambda: outcome.token, lambda: 'refused:unsupported'),
            ("line 379", self.assertEqual, lambda: outcome.focus_log, lambda: 'CANOPY_DOCK_FOCUS_RAISE_FAILED "Terminal" unsupported-backend'),
        ))

    def test_xcb_without_a_grant_refuses_no_grant(self):
        outcome = table.decide(attributed("Terminal", authorised=False))
        assert_rows(self, (
            ("line 385", self.assertEqual, lambda: outcome.intent, lambda: 'REJECT'),
            ("line 386", self.assertEqual, lambda: outcome.token, lambda: 'refused:no_grant'),
        ))
        self.assertEqual(outcome.focus_log, "",
                         "no raise is attempted without the grant")

    def test_a_stale_owner_refuses_rather_than_launching(self):
        # The process is gone but the last fold still names it. The safe
        # direction is no_window until the next 2000 ms observation.
        outcome = table.decide(attributed("Browser", windows=()))
        assert_rows(self, (
            ("line 394", self.assertEqual, lambda: outcome.token, lambda: 'refused:no_window'),
            ("line 395", self.assertNotEqual, lambda: outcome.token, lambda: 'launched'),
        ))


class OrderingTests(unittest.TestCase):
    """Liveness beats launch, absolutely."""

    def test_a_running_app_never_resolves_to_launch(self):
        for authorised in (False, True):
            for backend in table.BACKENDS:
                for windows in ((), (window(11, "Browser"),),
                                (window(12, "", "Browser", "Mail"),)):
                    for installed in (False, True):
                        with self.subTest(authorised=authorised,
                                          backend=backend,
                                          windows=len(windows),
                                          installed=installed):
                            fact = facts("Browser", running=True,
                                         authorised=authorised,
                                         backend=backend, windows=windows,
                                         installed=installed)
                            self.assertNotEqual(table.resolve_intent(fact),
                                                "LAUNCH")

    def test_a_stopped_app_never_resolves_to_focus(self):
        for installed in (False, True):
            for launcher in (False, True):
                with self.subTest(installed=installed, launcher=launcher):
                    fact = facts("Mail", installed=installed,
                                 launcher_enabled=launcher)
                    self.assertIn(table.resolve_intent(fact),
                                  {"LAUNCH", "REJECT"})

    def test_a_stopped_app_never_logs_focused(self):
        for launch_accepted in (False, True):
            for installed in (False, True):
                with self.subTest(launch_accepted=launch_accepted,
                                  installed=installed):
                    outcome = table.decide(facts(
                        "Mail", installed=installed,
                        launch_accepted=launch_accepted))
                    self.assertNotEqual(outcome.token, "focused")

    def test_an_owned_window_raises_liveness_even_if_the_flag_is_false(self):
        # A caller cannot hand over a window it attributed to the tile while
        # claiming the tile is stopped; that would start a second instance.
        fact = facts("Browser", running=False, authorised=True,
                     windows=(window(11, "Browser"),), raise_accepted=True)
        self.assertTrue(table.is_running(fact))
        assert_rows(self, (
            ("line 443", self.assertEqual, lambda: table.resolve_intent(fact), lambda: 'FOCUS'),
            ("line 444", self.assertEqual, lambda: table.decide(fact).token, lambda: 'focused'),
        ))

    def test_focused_and_launched_are_mutually_exclusive(self):
        for running in (False, True):
            for authorised in (False, True):
                for launcher in (False, True):
                    for installed in (False, True):
                        with self.subTest(running=running,
                                          authorised=authorised,
                                          launcher=launcher,
                                          installed=installed):
                            fact = facts(
                                "Browser", running=running,
                                authorised=authorised,
                                launcher_enabled=launcher,
                                installed=installed,
                                windows=(window(11, "Browser"),),
                                raise_accepted=True, launch_accepted=True)
                            token = table.decide(fact).token
                            self.assertFalse(
                                token == "focused" and token == "launched")

    def test_a_running_app_is_focused_even_without_a_desktop_entry(self):
        # Liveness is checked before installation: a running app that lost its
        # desktop entry must still be raised, never launched again.
        fact = attributed("Photos", installed=False)
        assert_rows(self, (
            ("line 470", self.assertEqual, lambda: table.resolve_intent(fact), lambda: 'FOCUS'),
            ("line 471", self.assertEqual, lambda: table.decide(fact).token, lambda: 'focused'),
        ))

    def test_every_application_tile_can_produce_focused(self):
        for tile in ("Browser", "Mail", "Calendar", "Photos", "Music",
                     "Terminal"):
            with self.subTest(tile=tile):
                self.assertEqual(table.decide(attributed(tile)).token,
                                 "focused")

    def test_no_surface_tile_can_produce_focused(self):
        for tile in ("Files", "Settings", "Trash"):
            with self.subTest(tile=tile):
                outcome = table.decide(attributed(tile))
                self.assertNotEqual(outcome.token, "focused")

    def test_the_same_facts_always_decide_the_same_way(self):
        fact = attributed("Browser")
        first = table.decide(fact)
        second = table.decide(fact)
        assert_rows(self, (
            ("line 490", self.assertEqual, lambda: first, lambda: second),
            ("line 491", self.assertEqual, lambda: first.line, lambda: second.line),
        ))

    def test_the_grant_is_checked_before_the_backend(self):
        fact = attributed("Terminal", authorised=False, backend="wayland")
        self.assertEqual(table.decide(fact).token, "refused:no_grant")

    def test_the_backend_is_checked_before_the_window(self):
        fact = attributed("Terminal", backend="wayland", windows=())
        self.assertEqual(table.decide(fact).token, "refused:unsupported")

    def test_the_window_is_checked_before_the_raise_result(self):
        # No address means no attempt is required or possible.
        fact = attributed("Terminal", windows=(), raise_accepted=None)
        self.assertEqual(table.decide(fact).token, "refused:no_window")


class AttributionTests(unittest.TestCase):
    """A window attributed elsewhere is never raised, and never borrowed."""

    def test_a_foreign_window_is_never_raised(self):
        fact = attributed("Mail", windows=(window(31, "Browser"),))
        outcome = table.decide(fact)
        assert_rows(self, (
            ("outcome.token", self.assertEqual, lambda: outcome.token, lambda: "refused:no_window"),
            ("31", self.assertNotIn, lambda: "31", lambda: outcome.line),
            ("31 #2", self.assertNotIn, lambda: "31", lambda: outcome.focus_log),
        ))

    def test_an_attributed_window_must_agree_with_its_own_evidence(self):
        with self.assertRaises(table.OutcomeError):
            table.WindowFact(11, owner="Files", pid_app="Files",
                             class_app="Browser")
        with self.assertRaises(table.OutcomeError):
            table.WindowFact(11, owner="Files", pid_app="Browser",
                             class_app="Files")

    def test_an_unattributed_window_is_never_addressable(self):
        fact = attributed("Browser", windows=(
            window(12, owner="", pid_app="", class_app=""),))
        assert_rows(self, (
            ("line 530", self.assertEqual, lambda: table.addressable_window(fact), lambda: 0),
            ("line 531", self.assertEqual, lambda: table.decide(fact).token, lambda: 'refused:no_window'),
        ))

    def test_an_unattributed_row_carries_no_liveness_of_its_own(self):
        # By design (#1115 rule 4) an owner is a pid, so a withheld
        # attribution cannot claim the app is running. The host must supply
        # liveness from pid evidence separately; this pins that boundary.
        fact = facts("Browser", running=False, authorised=True, windows=(
            window(12, owner="", pid_app="Browser", class_app="Mail"),))
        self.assertFalse(table.is_running(fact))
        self.assertEqual(table.resolve_intent(fact), "LAUNCH")

    def test_the_address_is_the_lowest_window_owned_by_the_tile(self):
        fact = attributed("Browser", windows=(
            window(30, "Browser"), window(12, "Browser"),
            window(9, "Mail")))
        assert_rows(self, (
            ("line 546", self.assertEqual, lambda: table.addressable_window(fact), lambda: 12),
            ("line 547", self.assertEqual, lambda: table.decide(fact).window_id, lambda: 12),
        ))

    def test_duplicate_window_ids_are_refused(self):
        with self.assertRaises(table.OutcomeError):
            table.ClickFacts("Browser", windows=(
                window(11, "Browser"), window(11, "Browser")))


class VerificationTests(unittest.TestCase):
    """`focused` claims the request; only a read-back may claim the state."""

    def test_focused_records_a_request_basis_in_this_tree(self):
        outcome = table.decide(attributed("Browser"))
        # The stronger basis exists as a value but is only reachable with a fact.
        assert_rows(self, (
            ("outcome.verification", self.assertEqual, lambda: outcome.verification, lambda: table.VERIFICATION_REQUEST),
            ("table.VERIFICATION_REQUEST", self.assertEqual, lambda: table.VERIFICATION_REQUEST, lambda: "request"),
            ("table.VERIFICATION_READ_BACK", self.assertEqual, lambda: table.VERIFICATION_READ_BACK, lambda: "read_back"),
        ))

    def test_a_contradicting_read_back_is_reported_not_downgraded(self):
        # Observational, not authoritative: the raise was accepted, so the
        # token stays `focused`; the disagreement rides beside it.
        outcome = table.decide(attributed("Browser", read_back=False))
        assert_rows(self, (
            ("line 569", self.assertEqual, lambda: outcome.token, lambda: 'focused'),
            ("line 570", self.assertEqual, lambda: outcome.observed_active, lambda: 'other_active'),
            ("line 571", self.assertIn, lambda: "active=other_active", lambda: outcome.line),
            ("line 572", self.assertIn, lambda: "requested=11", lambda: outcome.line),
        ))

    def test_a_confirming_read_back_is_recorded_without_a_new_token(self):
        outcome = table.decide(attributed("Browser", read_back=True))
        assert_rows(self, (
            ("line 575", self.assertEqual, lambda: outcome.token, lambda: 'focused'),
            ("line 576", self.assertEqual, lambda: outcome.verification, lambda: table.VERIFICATION_READ_BACK),
            ("line 577", self.assertEqual, lambda: outcome.observed_active, lambda: 'active'),
            ("line 578", self.assertIn, lambda: "active=active", lambda: outcome.line),
        ))

    def test_a_missing_observer_reports_not_observed_or_unsupported(self):
        for state in ("not_observed", "unsupported"):
            with self.subTest(state=state):
                outcome = table.decide(
                    attributed("Browser", observed_active=state))
                self.assertEqual(outcome.token, "focused")
                self.assertIn("active=" + state, outcome.line)

    def test_no_outcome_claims_a_read_back_basis_without_the_fact(self):
        for label, make, _intent, _token in STATE_TABLE:
            with self.subTest(state=label):
                fact = make()
                outcome = table.decide(fact)
                if outcome.verification == table.VERIFICATION_READ_BACK:
                    self.assertIn(fact.observed_active, ("active", "other_active"))

    def test_focused_cannot_be_logged_without_an_accepted_raise(self):
        fact = attributed("Browser", raise_accepted=None)
        with self.assertRaises(table.OutcomeError):
            table.decide(fact)

    def test_launched_cannot_be_logged_without_a_launch_attempt(self):
        fact = facts("Mail", launch_accepted=None)
        with self.assertRaises(table.OutcomeError):
            table.decide(fact)

    def test_a_rejected_raise_never_logs_focused(self):
        outcome = table.decide(attributed("Browser", raise_accepted=False))
        assert_rows(self, (
            ("line 598", self.assertEqual, lambda: outcome.token, lambda: 'refused:raise_failed'),
            ("line 599", self.assertEqual, lambda: outcome.focus_log, lambda: 'CANOPY_DOCK_FOCUS_RAISE_FAILED "Browser" request-refused'),
        ))


class SurfaceTests(unittest.TestCase):
    """In-window tiles keep their one action and never reach the focus branch."""

    def test_files_previews_even_when_the_app_is_running(self):
        fact = attributed("Files", windows=(window(11, "Files"),))
        outcome = table.decide(fact)
        assert_rows(self, (
            ("outcome.token", self.assertEqual, lambda: outcome.token, lambda: "preview"),
            ("outcome.token #2", self.assertNotEqual, lambda: outcome.token, lambda: "focused"),
            ("table.resolve_intent(fact)", self.assertEqual, lambda: table.resolve_intent(fact), lambda: "PREVIEW"),
        ))

    def test_a_preview_names_the_state_the_view_is_in(self):
        # The measured defect: one directionless token for both directions of
        # a toggle, so the line contradicted the screen on half the clicks.
        opened = table.decide(facts("Files", preview_visible=True))
        closed = table.decide(facts("Files", preview_visible=False))
        assert_rows(self, (
            ("opened.token", self.assertEqual, lambda: opened.token, lambda: "preview"),
            ("closed.token", self.assertEqual, lambda: closed.token, lambda: "preview"),
            ("opened.detail", self.assertEqual, lambda: opened.detail, lambda: "opened"),
            ("closed.detail", self.assertEqual, lambda: closed.detail, lambda: "closed"),
            ("opened.line", self.assertEqual, lambda: opened.line, lambda: 'CANOPY_DOCK_ACTIVATED "Files" preview opened'),
            ("closed.line", self.assertEqual, lambda: closed.line, lambda: 'CANOPY_DOCK_ACTIVATED "Files" preview closed'),
        ))

    def test_the_reported_state_is_derived_from_the_observed_boolean(self):
        # Not a word the caller chooses: preview_state() is the only mapping,
        # and it refuses a non-boolean instead of truth-testing it.
        assert_rows(self, (
            ("line 633", self.assertEqual, lambda: table.preview_state(True), lambda: 'opened'),
            ("line 634", self.assertEqual, lambda: table.preview_state(False), lambda: 'closed'),
        ))
        for value in (1, 0, "opened", None):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    table.preview_state(value)

    def test_a_preview_without_the_observed_state_is_unrepresentable(self):
        for tile in ("Files", "Trash"):
            with self.subTest(tile=tile):
                with self.assertRaises(table.OutcomeError):
                    table.decide(table.ClickFacts(tile, installed=True))

    def test_a_directionless_or_unknown_preview_detail_is_unrepresentable(self):
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Files", "PREVIEW", "preview", detail="maybe")
        # Only a preview carries a view state.
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Mail", "LAUNCH", "launched", detail="opened")
        self.assertEqual(
            table.Outcome("Files", "PREVIEW", "preview", detail="opened").line,
            'CANOPY_DOCK_ACTIVATED "Files" preview opened')

    def test_files_preview_missing_is_named(self):
        # The sentence names the surface that is missing, not a generic
        # "unavailable": the only fact the table holds is that no preview was
        # created for this session.
        outcome = table.decide(facts("Files", surface_available=False))
        assert_rows(self, (
            ("line 661", self.assertEqual, lambda: outcome.token, lambda: 'refused:no_preview'),
            ("line 662", self.assertIn, lambda: 'preview was not created in this session', lambda: outcome.message),
            ("line 664", self.assertNotIn, lambda: 'unavailable', lambda: outcome.message),
        ))

    def test_settings_opens_the_panel_or_names_its_absence(self):
        self.assertEqual(table.decide(facts("Settings")).token, "panel")
        missing = table.decide(facts("Settings", surface_available=False))
        assert_rows(self, (
            ("missing.token", self.assertEqual, lambda: missing.token, lambda: "refused:no_target"),
            ("no usable panel target", self.assertIn, lambda: "no usable panel target", lambda: missing.message),
            ("unavailable", self.assertNotIn, lambda: "unavailable", lambda: missing.message),
        ))

    def test_trash_previews_the_location_or_names_its_absence(self):
        self.assertEqual(table.decide(facts("Trash")).token, "preview")
        missing = table.decide(facts("Trash", surface_available=False))
        assert_rows(self, (
            ("line 678", self.assertEqual, lambda: missing.token, lambda: 'refused:no_trash_location'),
            ("line 679", self.assertIn, lambda: 'Trash', lambda: missing.message),
        ))

    def test_surface_tiles_never_launch(self):
        for tile in ("Files", "Settings", "Trash"):
            for installed in (False, True):
                with self.subTest(tile=tile, installed=installed):
                    outcome = table.decide(facts(tile, installed=installed))
                    self.assertNotEqual(outcome.token, "launched")
                    self.assertNotEqual(outcome.intent, "LAUNCH")


class HostileInputTests(unittest.TestCase):
    """The fold fails closed on anything the grammar cannot express."""

    def test_wrong_types_are_rejected_before_any_decision(self):
        with self.assertRaises(TypeError):
            table.ClickFacts(1)
        with self.assertRaises(TypeError):
            table.ClickFacts("Browser", backend=1)
        with self.assertRaises(TypeError):
            table.ClickFacts("Browser", windows=[window(11, "Browser")])
        with self.assertRaises(TypeError):
            table.ClickFacts("Browser", raise_accepted=1)
        with self.assertRaises(TypeError):
            table.ClickFacts("Browser", running="yes")
        with self.assertRaises(TypeError):
            table.decide("Browser")

    def test_unknown_tile_backend_and_app_are_rejected(self):
        with self.assertRaises(table.OutcomeError):
            table.ClickFacts("Files;rm -rf /")
        with self.assertRaises(table.OutcomeError):
            table.ClickFacts("Browser", backend="xlib")
        with self.assertRaises(table.OutcomeError):
            window(11, "Nautilus")

    def test_the_outcome_is_frozen(self):
        outcome = table.decide(attributed("Browser"))
        with self.assertRaises(FrozenInstanceError):
            outcome.token = "launched"

    def test_an_outcome_outside_the_grammar_is_unrepresentable(self):
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Files", "PREVIEW", "opened")
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Files", "REJECT", "refused:no_window",
                          reason="no_window", message="focus unavailable")
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Files", "PREVIEW", "focused")
        with self.assertRaises(table.OutcomeError):
            table.Outcome("Files", "REJECT", "refused:no_window",
                          reason="no_window",
                          message="Files is running; focus is unavailable",
                          focus_log='CANOPY_DOCK_ACTIVATED "Files" preview')


class MergedSurfaceTests(unittest.TestCase):
    """The compiled shell speaks this table through #1114's merged surface.

    Source contract, NOT runtime evidence: this reads the bytes the Qt build
    compiles and asserts that the outcome table above is the one the shell
    implements -- ``focused`` as a first-class token on ``logDockActivated()``,
    refusals on ``DockDisclosure::show()``, and no bridge on the deleted
    ``openLauncher``/``selectionMessage`` surface.
    """

    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN_CPP.read_text(encoding="utf-8")
        cls.focus = function_body(
            cls.cpp, "static bool reportDockFocus(WindowActivationState &state,")

    def test_focused_is_a_token_the_shell_really_emits(self):
        # One producer, and it is the fold the focus path asks -- not a comment,
        # a fixture string, or a second copy of the rule in the bridge. The
        # probe pins the rendered line the owner earns.
        assert_rows(self, (
            ("line 755", self.assertEqual, lambda: self.cpp.count('logDockActivated(name, QStringLiteral("focused"))'), lambda: 0),
            ("line 756", self.assertIn, lambda: 'dock::decide(name.toStdString(), sheet)', lambda: self.focus),
            # The observed read-back rides beside the focused token on the
            # same line, through the fold owner's detail argument.
            ("line 757", self.assertIn, lambda: "logDockDecision(decision, observedDetail)", lambda: self.focus),
            ("line 758", self.assertIn, lambda: "requested=%1 observed=%2 active=%3", lambda: self.cpp),
        ))

    def test_every_focus_refusal_reason_is_documented_in_the_table(self):
        # The FOCUS family's reasons belong to the fold's owner now, not to the
        # bridge: the body carries no token, and the owner names all three.
        emitted = set(re.findall(r'"(refused:[a-z_]+)"', (CLASSIC / "DockActivationMirror.cpp").read_text(encoding="utf-8")))
        self.assertEqual(set(re.findall(r'"(refused:[a-z_]+)"', self.focus)), set())
        self.assertTrue({"refused:unsupported", "refused:no_window", "refused:raise_failed"} <= emitted
                        and {"unsupported", "no_window", "raise_failed"} <= table.REASONS)

    def test_the_no_grant_reason_is_reachable_from_the_shell(self):
        # A running tile without the ("Canopy", tile) grant never launches and
        # never raises: the table names that cause, and so must the shell.
        assert_rows(self, (
            ("line 769", self.assertIn, lambda: 'refused:no_grant', lambda: self.cpp),
            ("line 770", self.assertIn, lambda: 'no_grant', lambda: table.REASONS),
        ))

    def test_refusals_go_through_the_card_and_the_shared_sentence(self):
        # The same DockDisclosure and the same activationRefusal() composer
        # #1114 uses; no parallel surface and no invented sentence. The
        # sentence a decided refusal shows is the fold's own, and the one
        # undecided arm still asks the pre-existing composer.
        self.assertTrue(
            "disclosure->show(QString::fromStdString(decision.sentence))" in self.focus
            and "disclosure->show(activationRefusal(state, launcher, name, intent))"
            in function_body(self.cpp, "static bool reportUndecidedClick("))
        # The static helper is the only place that consults the launcher, and
        # it delegates the sentence table rather than composing its own arms.
        helper = function_body(
            self.cpp,
            "static QString activationRefusal(const WindowActivationState &state,")
        assert_rows(self, (
            ("line 786", self.assertIn, lambda: 'launcher.refusalFor(name)', lambda: helper),
            ("line 787", self.assertIn, lambda: 'DockRefusalText::activationRefusal', lambda: helper),
        ))
        composer = (
            CLASSIC / "DockRefusalText.cpp").read_text(encoding="utf-8")
        refusal = function_body(
            composer, "QString activationRefusal(const QString &name,")
        self.assertIn("is running; focus is unavailable", refusal)

    def test_no_app_bridge_is_left_on_the_deleted_surface(self):
        for bridge in APP_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                assert_rows(self, (
                    ("setProperty(\"selectionMessage\"", self.assertNotIn, lambda: 'setProperty("selectionMessage"', lambda: body),
                    ("\"openLauncher\"", self.assertNotIn, lambda: '"openLauncher"', lambda: body),
                    ("reportDockFocus(", self.assertIn, lambda: "reportDockFocus(", lambda: body),
                ))
        self.assertEqual(self.cpp.count('setProperty("selectionMessage"'), 1)

    def test_liveness_is_tested_before_launch_in_every_app_bridge(self):
        # #1121's binding rule: live evidence means FOCUS, never LAUNCH, so a
        # running app is never started twice and a stopped app never focuses.
        # The attempt is `launchOutcome()` -- it replaced the bool that could
        # not tell an accepted request from a started process -- and, for the
        # Terminal tile, the probe that spawns the process itself.
        for bridge in APP_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                liveness = min(body.index("isRunning(name)"),
                               body.index("resolveActivation("))
                attempts = [body.index(anchor) for anchor in
                            ("launchOutcome(name)", "m_backend.open()")
                            if anchor in body]
                self.assertTrue(attempts, "bridge has no launch attempt")
                self.assertLess(liveness, min(attempts))

    def test_the_raise_never_claims_observed_focus(self):
        # `focused` is the request basis the table records, not a read-back.
        assert_rows(self, (
            ("self.focus.count(\"CANOPY_DOCK_FOCUS_RAISE_REQUESTED\")", self.assertEqual, lambda: self.focus.count("CANOPY_DOCK_FOCUS_RAISE_REQUESTED"), lambda: 0),
            ("the owner's companion line", self.assertEqual, lambda: (CLASSIC / "DockActivationMirror.cpp").read_text(encoding="utf-8").count("CANOPY_DOCK_FOCUS_RAISE_REQUESTED"), lambda: 1),
            ("CANOPY_DOCK_FOCUS_CONFIRMED", self.assertNotIn, lambda: "CANOPY_DOCK_FOCUS_CONFIRMED", lambda: self.cpp),
            ("table.VERIFICATION_REQUEST", self.assertEqual, lambda: table.VERIFICATION_REQUEST, lambda: "request"),
        ))


if __name__ == "__main__":
    unittest.main()
