"""Offline tests for the pure dock autohide state machine."""
from dataclasses import FrozenInstanceError
import inspect
import unittest

from canopy_features.dock import autohide_state as autohide


class AutohideStateTests(unittest.TestCase):
    def test_initial_state_is_visible_with_autohide_off(self):
        state = autohide.initial_state()
        self.assertFalse(state.autohide_enabled)
        self.assertTrue(state.visible)
        self.assertEqual(state.reason, "initial")

    def test_enabling_autohide_without_focus_hides(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        self.assertTrue(state.autohide_enabled)
        self.assertFalse(state.visible)

    def test_focus_shows_and_focus_loss_hides(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.FocusGained())
        self.assertTrue(state.visible)
        state = autohide.transition(state, autohide.FocusLost())
        self.assertFalse(state.visible)

    def test_modal_hides_and_closing_restores_prior_focus(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.FocusGained())
        state = autohide.transition(state, autohide.ModalOpened())
        self.assertFalse(state.visible)
        state = autohide.transition(state, autohide.ModalClosed())
        self.assertTrue(state.visible)

    def test_edge_entering_shows_even_without_focus(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.EdgeEntered())
        self.assertTrue(state.visible)
        state = autohide.transition(state, autohide.EdgeLeft())
        self.assertFalse(state.visible)

    def test_disabled_autohide_is_always_visible(self):
        state = autohide.initial_state()
        for event in (autohide.FocusLost(), autohide.ModalOpened(),
                      autohide.EdgeLeft()):
            with self.subTest(event=type(event).__name__):
                state = autohide.transition(state, event)
                self.assertTrue(state.visible)

    def test_event_batches_apply_in_order(self):
        state = autohide.apply_events(autohide.initial_state(), (
            autohide.AutohideToggled(enabled=True),
            autohide.FocusGained(),
            autohide.FocusLost(),
        ))
        self.assertFalse(state.visible)
        self.assertEqual(state.reason, "focus-lost")

    def test_unknown_event_is_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(autohide.initial_state(), object())
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(autohide.initial_state(), "focus")

    def test_invalid_states_and_batches_are_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(object(), autohide.FocusGained())
        with self.assertRaises(autohide.AutohideError):
            autohide.apply_events(autohide.initial_state(), "events")
        with self.assertRaises(autohide.AutohideError):
            autohide.apply_events(
                autohide.initial_state(),
                (autohide.FocusGained(),) * (autohide.MAX_EVENTS + 1))

    def test_contradictory_state_is_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.AutohideState(autohide_enabled=True, visible=True)
        with self.assertRaises(autohide.AutohideError):
            autohide.AutohideState(reason="")

    def test_non_bool_toggle_is_refused(self):
        for value in (1, 0, "true", None):
            with self.subTest(value=repr(value)):
                with self.assertRaises(autohide.AutohideError):
                    autohide.AutohideToggled(enabled=value)

    def test_state_is_immutable(self):
        state = autohide.initial_state()
        with self.assertRaises(FrozenInstanceError):
            state.visible = False

    def test_source_imports_only_the_dataclass_helper(self):
        source = inspect.getsource(autohide)
        imports = [line.strip() for line in source.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "from dataclasses import dataclass",
        ])


class AutohideRejectionCodeTests(unittest.TestCase):
    """Unrepresentable inputs are refused by name, never defaulted."""

    def _code(self, **kwargs):
        with self.assertRaises(autohide.AutohideRejected) as caught:
            autohide.initial_state(**kwargs)
        return caught.exception.code

    def test_non_integer_delay_is_refused(self):
        for value in (1.0, "3", True, None):
            with self.subTest(value=repr(value)):
                self.assertEqual(self._code(delay_ticks=value),
                                 autohide.CODE_NON_INTEGER_DELAY)

    def test_negative_delay_is_refused(self):
        self.assertEqual(self._code(delay_ticks=-1),
                         autohide.CODE_NEGATIVE_DELAY)

    def test_non_integer_edge_margin_is_refused(self):
        for value in (2.0, "4", False, None):
            with self.subTest(value=repr(value)):
                self.assertEqual(self._code(edge_margin=value),
                                 autohide.CODE_NON_INTEGER_EDGE_MARGIN)

    def test_negative_edge_margin_is_refused(self):
        self.assertEqual(self._code(edge_margin=-1),
                         autohide.CODE_NEGATIVE_EDGE_MARGIN)

    def test_non_integer_tick_is_refused(self):
        builders = (
            lambda: autohide.FocusGained(tick=1.0),
            lambda: autohide.AutohideToggled(True, tick="1"),
            lambda: autohide.PointerMoved(0, tick=None),
            lambda: autohide.MenuOpened(tick=True),
        )
        for build in builders:
            with self.subTest():
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    build()
                self.assertEqual(caught.exception.code,
                                 autohide.CODE_NON_INTEGER_TICK)

    def test_negative_tick_is_refused(self):
        for build in (lambda: autohide.FocusGained(tick=-1),
                      lambda: autohide.EdgeEntered(tick=-9)):
            with self.subTest():
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    build()
                self.assertEqual(caught.exception.code,
                                 autohide.CODE_NEGATIVE_TICK)

    def test_non_monotonic_tick_is_refused(self):
        with self.assertRaises(autohide.AutohideRejected) as caught:
            autohide.replay((autohide.FocusGained(tick=2),
                             autohide.FocusLost(tick=1)))
        self.assertEqual(caught.exception.code,
                         autohide.CODE_NON_MONOTONIC_TICK)

    def test_invalid_pointer_distance_is_refused(self):
        for value in (-4, 1.5, "2", None):
            with self.subTest(value=repr(value)):
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    autohide.PointerMoved(value)
                self.assertEqual(caught.exception.code,
                                 autohide.CODE_INVALID_POINTER_DISTANCE)

    def test_unknown_reveal_reason_is_refused(self):
        for reason in ("telepathy", "", "POINTER-EDGE", None):
            with self.subTest(reason=repr(reason)):
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    autohide.RevealRequested(reason)
                self.assertEqual(caught.exception.code,
                                 autohide.CODE_UNKNOWN_REVEAL_REASON)
        with self.assertRaises(autohide.AutohideRejected) as caught:
            autohide.RevealReleased("menu-open")
        self.assertEqual(caught.exception.code,
                         autohide.CODE_UNKNOWN_REVEAL_REASON)

    def test_simultaneous_reveal_owners_are_refused(self):
        with self.assertRaises(autohide.AutohideRejected) as caught:
            autohide.replay((autohide.FocusGained(tick=3),
                             autohide.MenuOpened(tick=3)))
        self.assertEqual(caught.exception.code,
                         autohide.CODE_SIMULTANEOUS_OWNERS)
        with self.assertRaises(autohide.AutohideRejected) as caught:
            autohide.replay((autohide.RevealRequested("attention", tick=4),
                             autohide.DragStarted(tick=4)))
        self.assertEqual(caught.exception.code,
                         autohide.CODE_SIMULTANEOUS_OWNERS)

    def test_one_claimant_per_tick_is_allowed(self):
        result = autohide.replay((autohide.MenuOpened(tick=1),
                                  autohide.MenuClosed(tick=1)))
        self.assertEqual(len(result.transitions), 2)
        self.assertFalse(result.final.menu_open)

    def test_unknown_event_is_refused_by_code(self):
        for event in (object(), "focus-gained"):
            with self.subTest(event=repr(event)):
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    autohide.replay((event,))
                self.assertEqual(caught.exception.code,
                                 autohide.CODE_UNKNOWN_INPUT)

    def test_every_declared_rejection_code_is_reachable(self):
        raisers = {
            autohide.CODE_NON_INTEGER_DELAY:
                lambda: autohide.initial_state(delay_ticks=1.0),
            autohide.CODE_NEGATIVE_DELAY:
                lambda: autohide.initial_state(delay_ticks=-1),
            autohide.CODE_NON_INTEGER_EDGE_MARGIN:
                lambda: autohide.initial_state(edge_margin=1.0),
            autohide.CODE_NEGATIVE_EDGE_MARGIN:
                lambda: autohide.initial_state(edge_margin=-1),
            autohide.CODE_NON_INTEGER_TICK:
                lambda: autohide.FocusGained(tick=1.0),
            autohide.CODE_NEGATIVE_TICK:
                lambda: autohide.FocusGained(tick=-1),
            autohide.CODE_NON_MONOTONIC_TICK:
                lambda: autohide.replay((autohide.FocusGained(tick=1),
                                         autohide.FocusGained(tick=0))),
            autohide.CODE_INVALID_POINTER_DISTANCE:
                lambda: autohide.PointerMoved(-1),
            autohide.CODE_UNKNOWN_REVEAL_REASON:
                lambda: autohide.RevealRequested("hotkey"),
            autohide.CODE_SIMULTANEOUS_OWNERS:
                lambda: autohide.replay((autohide.FocusGained(tick=1),
                                         autohide.FocusGained(tick=1))),
            autohide.CODE_UNKNOWN_INPUT:
                lambda: autohide.replay((object(),)),
        }
        self.assertEqual(tuple(raisers), autohide.REJECTION_CODES)
        for code, raise_it in raisers.items():
            with self.subTest(code=code):
                with self.assertRaises(autohide.AutohideRejected) as caught:
                    raise_it()
                self.assertEqual(caught.exception.code, code)


class AutohideReplayTests(unittest.TestCase):
    """The replay list is the Rust port's comparison surface."""

    def test_reveal_hide_reveal_sequence_is_exact(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.FocusGained(tick=2),
            autohide.FocusLost(tick=3),
            autohide.PointerMoved(0, tick=4),
            autohide.PointerMoved(60, tick=5),
        ))
        self.assertEqual(result.decisions(), (
            (1, "AutohideToggled", "hidden-idle", False),
            (2, "FocusGained", "revealed-focus", True),
            (3, "FocusLost", "hidden-idle", False),
            (4, "PointerMoved", "revealed-edge", True),
            (5, "PointerMoved", "hidden-idle", False),
        ))
        reasons = tuple(step.event_reason for step in result.transitions)
        self.assertEqual(reasons, (
            "toggled", "focus-gained", "focus-lost", "edge-entered",
            "edge-left",
        ))
        self.assertEqual(tuple(step.index for step in result.transitions),
                         (0, 1, 2, 3, 4))
        self.assertFalse(result.final.visible)

    def test_replay_is_deterministic(self):
        events = (
            autohide.AutohideToggled(True, tick=1),
            autohide.MenuOpened(tick=2),
            autohide.MenuClosed(tick=3),
        )
        first = autohide.replay(events)
        second = autohide.replay(list(events))
        self.assertEqual(first.rows(), second.rows())
        self.assertEqual(first.final, second.final)
        self.assertEqual(autohide.replay(events).rows(), first.rows())

    def test_transition_rows_have_stable_keys(self):
        rows = autohide.replay((autohide.FocusGained(tick=1),)).rows()
        self.assertEqual(list(rows[0]), [
            "index", "tick", "event", "event_reason", "decision", "visible",
        ])
        self.assertEqual(rows[0]["event"], "FocusGained")
        self.assertIs(rows[0]["visible"], True)
        self.assertIsInstance(rows[0]["tick"], int)

    def test_menu_open_inhibits_autohide(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.MenuOpened(tick=2),
            autohide.FocusLost(tick=3),
            autohide.PointerMoved(80, tick=4),
            autohide.MenuClosed(tick=5),
        ))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "hidden-idle", "held-menu-open", "held-menu-open",
            "held-menu-open", "hidden-idle",
        ))
        self.assertEqual(tuple(step.visible for step in result.transitions), (
            False, True, True, True, False,
        ))
        self.assertFalse(result.final.visible)

    def test_fullscreen_window_hides_and_suppresses_reveals(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.FullscreenEntered(tick=2),
            autohide.PointerMoved(0, tick=3),
            autohide.FocusGained(tick=4),
            autohide.FullscreenLeft(tick=5),
        ))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "hidden-idle", "hidden-fullscreen", "hidden-fullscreen",
            "hidden-fullscreen", "revealed-edge",
        ))
        self.assertFalse(result.transitions[2].visible)
        self.assertTrue(result.final.visible)
        self.assertTrue(result.final.edge)

    def test_pointer_leaves_and_returns_within_one_tick(self):
        state = autohide.transition(autohide.initial_state(),
                                    autohide.AutohideToggled(True, tick=1))
        state = autohide.transition(state, autohide.PointerMoved(0, tick=2))
        self.assertTrue(state.visible)
        result = autohide.replay((
            autohide.PointerMoved(40, tick=3),
            autohide.PointerMoved(0, tick=3),
        ), state=state)
        self.assertEqual(result.decisions(), (
            (3, "PointerMoved", "hidden-idle", False),
            (3, "PointerMoved", "revealed-edge", True),
        ))
        ticks = tuple(step.tick for step in result.transitions)
        self.assertEqual(ticks, (3, 3))
        self.assertTrue(result.final.visible)
        self.assertTrue(result.final.edge)
        self.assertFalse(result.final.hold)

    def test_delay_holds_the_hide_until_the_tick_elapses(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=10),
            autohide.FocusGained(tick=11),
            autohide.FocusLost(tick=12),
            autohide.FocusLost(tick=13),
            autohide.FocusLost(tick=14),
        ), state=autohide.initial_state(delay_ticks=3))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "held-delay", "revealed-focus", "held-delay", "held-delay",
            "hidden-idle",
        ))
        self.assertEqual(tuple(step.visible for step in result.transitions), (
            True, True, True, True, False,
        ))
        self.assertEqual(result.transitions[2].state.last_reveal_tick, 11)

    def test_zero_delay_hides_immediately(self):
        events = (
            autohide.AutohideToggled(True, tick=1),
            autohide.FocusGained(tick=2),
            autohide.FocusLost(tick=3),
        )
        default = autohide.replay(events)
        explicit = autohide.replay(events, state=autohide.initial_state(
            delay_ticks=0))
        self.assertEqual(default.rows(), explicit.rows())
        self.assertFalse(default.final.visible)

    def test_every_reveal_reason_feeds_its_fact(self):
        for reason, fact in autohide._REVEAL_FACTS:
            with self.subTest(reason=reason):
                result = autohide.replay((
                    autohide.AutohideToggled(True, tick=1),
                    autohide.RevealRequested(reason, tick=2),
                ))
                self.assertTrue(getattr(result.final, fact))
                self.assertIn(result.final.visible, (True,))

    def test_reveal_release_clears_the_fact(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.RevealRequested(autohide.REVEAL_MENU, tick=2),
            autohide.RevealReleased(autohide.REVEAL_MENU, tick=3),
        ))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "hidden-idle", "held-menu-open", "hidden-idle",
        ))
        self.assertFalse(result.final.menu_open)

    def test_attention_reveals_without_focus(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.AttentionRequested(tick=2),
            autohide.AttentionCleared(tick=3),
        ))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "hidden-idle", "revealed-attention", "hidden-idle",
        ))

    def test_drag_outranks_a_modal_and_focus_outranks_idle(self):
        result = autohide.replay((
            autohide.AutohideToggled(True, tick=1),
            autohide.DragStarted(tick=2),
            autohide.ModalOpened(tick=3),
            autohide.DragEnded(tick=4),
        ))
        self.assertEqual(tuple(step.decision for step in result.transitions), (
            "hidden-idle", "revealed-drag", "revealed-drag", "hidden-modal",
        ))
        self.assertFalse(result.final.visible)

    def test_empty_replay_returns_the_initial_state(self):
        result = autohide.replay(())
        self.assertEqual(result.transitions, ())
        self.assertEqual(result.rows(), ())
        self.assertEqual(result.final, autohide.initial_state())
        self.assertEqual(result.final.reason, "initial")

    def test_replay_bounds_and_shape_are_refused(self):
        for events in ("events", 3, None):
            with self.subTest(events=repr(events)):
                with self.assertRaises(autohide.AutohideError):
                    autohide.replay(events)
        with self.assertRaises(autohide.AutohideError):
            autohide.replay(
                (autohide.FocusGained(),) * (autohide.MAX_EVENTS + 1))

    def test_transition_does_not_mutate_the_input_state(self):
        state = autohide.initial_state(delay_ticks=2, edge_margin=3)
        before = state
        autohide.transition(state, autohide.FocusGained(tick=4))
        self.assertEqual(state, before)


def _expected_visible(enabled, focused, modal, edge, menu_open, fullscreen,
                      attention, dragging, hold):
    """Independent oracle for the documented decision precedence."""
    if not enabled:
        return True
    if fullscreen:
        return False
    if menu_open or dragging:
        return True
    if modal:
        return False
    return edge or focused or attention or hold


class AutohideTotalityTests(unittest.TestCase):
    """Every input is enumerated and every flag combination has a verdict."""

    def test_inputs_cover_every_state_field(self):
        declared = {entry.name for entry in autohide.INPUTS
                    if entry.origin == "state"}
        fields = set(autohide.AutohideState.__dataclass_fields__)
        self.assertEqual(declared, fields)

    def test_every_event_field_is_enumerated(self):
        listed = set(autohide.input_names())
        for name in dir(autohide):
            value = getattr(autohide, name)
            is_event = (isinstance(value, type)
                        and issubclass(value, autohide.AutohideEvent)
                        and value is not autohide.AutohideEvent)
            if is_event:
                for field in value.__dataclass_fields__:
                    self.assertIn(field, listed, msg=name + "." + field)

    def test_visible_is_total_over_the_flag_space(self):
        flags = [False, True]
        for enabled in flags:
            for focused in flags:
                for modal in flags:
                    for edge in flags:
                        for menu_open in flags:
                            for fullscreen in flags:
                                for attention in flags:
                                    for dragging in flags:
                                        for hold in flags:
                                            with self.subTest(
                                                    enabled=enabled,
                                                    focused=focused,
                                                    modal=modal, edge=edge,
                                                    menu=menu_open,
                                                    full=fullscreen,
                                                    attention=attention,
                                                    dragging=dragging,
                                                    hold=hold):
                                                expected = _expected_visible(
                                                    enabled, focused, modal,
                                                    edge, menu_open,
                                                    fullscreen, attention,
                                                    dragging, hold)
                                                state = autohide.AutohideState(
                                                    autohide_enabled=enabled,
                                                    focused=focused,
                                                    modal=modal,
                                                    edge=edge,
                                                    visible=expected,
                                                    menu_open=menu_open,
                                                    fullscreen=fullscreen,
                                                    attention=attention,
                                                    dragging=dragging,
                                                    hold=hold,
                                                )
                                                self.assertIs(state.visible,
                                                              expected)

    def test_decision_precedence_is_fixed(self):
        base = dict(enabled=True, focused=False, modal=False, edge=False,
                    menu_open=False, fullscreen=False, attention=False,
                    dragging=False, tick=4, last_reveal_tick=4, delay_ticks=0)

        def decide(**overrides):
            merged = dict(base)
            merged.update(overrides)
            return autohide._decide(**merged)[1]

        self.assertEqual(decide(), autohide.DECISION_HIDDEN_IDLE)
        self.assertEqual(decide(focused=True),
                         autohide.DECISION_REVEALED_FOCUS)
        self.assertEqual(decide(focused=True, edge=True),
                         autohide.DECISION_REVEALED_EDGE)
        self.assertEqual(decide(edge=True, attention=True),
                         autohide.DECISION_REVEALED_ATTENTION)
        self.assertEqual(decide(attention=True, modal=True),
                         autohide.DECISION_HIDDEN_MODAL)
        self.assertEqual(decide(modal=True, dragging=True),
                         autohide.DECISION_REVEALED_DRAG)
        self.assertEqual(decide(dragging=True, menu_open=True),
                         autohide.DECISION_HELD_MENU_OPEN)
        self.assertEqual(decide(menu_open=True, fullscreen=True),
                         autohide.DECISION_HIDDEN_FULLSCREEN)
        self.assertEqual(decide(fullscreen=True, enabled=False),
                         autohide.DECISION_ALWAYS_VISIBLE)

    def test_module_has_no_io_clock_or_mutable_globals(self):
        source = inspect.getsource(autohide)
        for token in ("open(", "time.", "time(", "datetime", "subprocess",
                      "socket", "random", "os.", "Path("):
            self.assertNotIn(token, source)
        for name, value in vars(autohide).items():
            if name.startswith("__"):
                continue
            self.assertNotIsInstance(value, (list, dict, set, bytearray),
                                     msg="mutable module global: " + name)


class AutohideDifferentialTests(unittest.TestCase):
    """Every pre-existing vector replays to the verdict it already had."""

    PREEXISTING_VECTOR_COUNT = 128

    OLD_EVENT_REASONS = (
        ("toggled", autohide.AutohideToggled(enabled=True)),
        ("toggled", autohide.AutohideToggled(enabled=False)),
        ("focus-gained", autohide.FocusGained()),
        ("focus-lost", autohide.FocusLost()),
        ("modal-opened", autohide.ModalOpened()),
        ("modal-closed", autohide.ModalClosed()),
        ("edge-entered", autohide.EdgeEntered()),
        ("edge-left", autohide.EdgeLeft()),
    )

    @staticmethod
    def _old_visible(enabled, focused, modal, edge):
        if not enabled:
            return True
        if modal:
            return False
        return edge or focused

    def _preexisting_vectors(self):
        cases = []
        for enabled in (False, True):
            for focused in (False, True):
                for modal in (False, True):
                    for edge in (False, True):
                        state = autohide.AutohideState(
                            autohide_enabled=enabled,
                            focused=focused,
                            modal=modal,
                            edge=edge,
                            visible=self._old_visible(enabled, focused, modal,
                                                      edge),
                            reason="initial",
                        )
                        for reason, event in self.OLD_EVENT_REASONS:
                            cases.append((state, event, reason))
        return cases

    def test_preexisting_corpus_is_complete(self):
        self.assertEqual(len(self._preexisting_vectors()),
                         self.PREEXISTING_VECTOR_COUNT)
        self.assertEqual(len(self.OLD_EVENT_REASONS), 8)

    def test_preexisting_vectors_replay_unchanged(self):
        for state, event, reason in self._preexisting_vectors():
            enabled = state.autohide_enabled
            focused = state.focused
            modal = state.modal
            edge = state.edge
            if isinstance(event, autohide.AutohideToggled):
                enabled = event.enabled
            elif isinstance(event, autohide.FocusGained):
                focused = True
            elif isinstance(event, autohide.FocusLost):
                focused = False
            elif isinstance(event, autohide.ModalOpened):
                modal = True
            elif isinstance(event, autohide.ModalClosed):
                modal = False
            elif isinstance(event, autohide.EdgeEntered):
                edge = True
            elif isinstance(event, autohide.EdgeLeft):
                edge = False
            with self.subTest(state=state, event=type(event).__name__,
                              enabled=event.enabled
                              if isinstance(event, autohide.AutohideToggled)
                              else None):
                actual = autohide.transition(state, event)
                self.assertIs(actual.autohide_enabled, enabled)
                self.assertIs(actual.focused, focused)
                self.assertIs(actual.modal, modal)
                self.assertIs(actual.edge, edge)
                self.assertIs(actual.visible,
                              self._old_visible(enabled, focused, modal, edge))
                self.assertEqual(actual.reason, reason)
                self.assertFalse(actual.menu_open)
                self.assertFalse(actual.fullscreen)
                self.assertFalse(actual.attention)
                self.assertFalse(actual.dragging)
                self.assertFalse(actual.hold)
                self.assertEqual(actual.delay_ticks, 0)
                self.assertEqual(actual.edge_margin, 0)

    def test_old_event_reason_strings_are_unchanged(self):
        expected = {
            "toggled", "focus-gained", "focus-lost", "modal-opened",
            "modal-closed", "edge-entered", "edge-left",
        }
        for reason, event in self.OLD_EVENT_REASONS:
            with self.subTest(event=type(event).__name__, reason=reason):
                state = autohide.transition(autohide.initial_state(), event)
                self.assertEqual(state.reason, reason)
                self.assertIn(reason, expected)


if __name__ == "__main__":
    unittest.main()
