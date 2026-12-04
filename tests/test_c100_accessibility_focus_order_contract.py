"""Offline unit tests for the Classic focus-order contract.

No Qt, X11, Wayland, Mint or window manager is exercised here; every case is a
pure transition over frozen data.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.accessibility import focus_order_contract as contract


def _three_ring(wraps=True, modal=False):
    return contract.FocusView(
        "ring",
        (contract.FocusTarget("one"),
         contract.FocusTarget("two"),
         contract.FocusTarget("three")),
        initial="two",
        wraps=wraps,
        modal=modal,
    )


class FocusRingTests(unittest.TestCase):
    def test_initial_target_and_forward_wrap(self):
        session = contract.new_session((_three_ring(),))
        session = contract.set_base(session, "ring")
        self.assertEqual(contract.current_target(session), ("ring", "two"))
        session = contract.focus_next(session)
        self.assertEqual(contract.current_target(session), ("ring", "three"))
        session = contract.focus_next(session)
        self.assertEqual(contract.current_target(session), ("ring", "one"))
        session = contract.focus_next(session)
        self.assertEqual(contract.current_target(session), ("ring", "two"))

    def test_backward_wrap_from_initial(self):
        session = contract.set_base(contract.new_session((_three_ring(),)), "ring")
        session = contract.focus_previous(session)
        self.assertEqual(contract.current_target(session), ("ring", "one"))
        session = contract.focus_previous(session)
        self.assertEqual(contract.current_target(session), ("ring", "three"))

    def test_missing_initial_defaults_to_first_enabled(self):
        # initial="two" is declared disabled: focus must not land on it.
        view = contract.FocusView(
            "ring",
            (contract.FocusTarget("one"),
             contract.FocusTarget("two", enabled=False),
             contract.FocusTarget("three")),
            initial="two",
        )
        session = contract.set_base(contract.new_session((view,)), "ring")
        self.assertEqual(contract.current_target(session), ("ring", "one"))
        session = contract.focus_next(session)
        # A disabled target is never focused; the ring closes over it.
        self.assertEqual(contract.current_target(session), ("ring", "three"))

    def test_non_wrapping_ring_clamps(self):
        session = contract.set_base(
            contract.new_session((_three_ring(wraps=False),)), "ring")
        for _ in range(6):
            session = contract.focus_next(session)
        self.assertEqual(contract.current_target(session), ("ring", "three"))
        for _ in range(6):
            session = contract.focus_previous(session)
        self.assertEqual(contract.current_target(session), ("ring", "one"))

    def test_empty_view_has_no_focus_and_is_stable(self):
        empty = contract.FocusView("launcher_grid", (), wraps=True)
        session = contract.open_view(contract.new_session((empty,)), "launcher_grid")
        self.assertIsNone(contract.current_target(session))
        stepped = contract.focus_next(session)
        self.assertIsNone(contract.current_target(stepped))
        self.assertEqual(stepped, session)

    def test_transitions_do_not_mutate_their_input(self):
        session = contract.set_base(contract.new_session((_three_ring(),)), "ring")
        before = session
        contract.focus_next(session)
        self.assertEqual(session, before)
        self.assertEqual(contract.current_target(session), ("ring", "two"))
        with self.assertRaises(FrozenInstanceError):
            session.stack = ()
        with self.assertRaises(FrozenInstanceError):
            session.views[0].wraps = False


class ModalTrapTests(unittest.TestCase):
    def test_modal_overlay_keeps_navigation_inside_itself(self):
        views = (_three_ring(),
                 contract.FocusView(
                     "overlay", (contract.FocusTarget("only"),),
                     initial="only", modal=True))
        session = contract.set_base(contract.new_session(views), "ring")
        session = contract.open_view(session, "overlay")
        self.assertEqual(contract.active_view(session).name, "overlay")
        for _ in range(5):
            session = contract.focus_next(session)
            self.assertEqual(contract.current_target(session), ("overlay", "only"))

    def test_set_base_is_refused_while_modal_open(self):
        views = (_three_ring(), contract.FocusView(
            "overlay", (contract.FocusTarget("only"),), modal=True))
        session = contract.set_base(contract.new_session(views), "ring")
        session = contract.open_view(session, "overlay")
        with self.assertRaises(contract.FocusContractError):
            contract.set_base(session, "ring")

    def test_escape_closes_overlay_and_restores_base_cursor(self):
        views = (_three_ring(), contract.FocusView(
            "overlay", (contract.FocusTarget("only"),), modal=True))
        session = contract.set_base(contract.new_session(views), "ring")
        session = contract.focus_next(session)
        self.assertEqual(contract.current_target(session), ("ring", "three"))
        session = contract.open_view(session, "overlay")
        self.assertEqual(contract.current_target(session), ("overlay", "only"))
        session = contract.escape(session)
        self.assertEqual(contract.current_target(session), ("ring", "three"))
        # Escape on an empty stack is a no-op, not an error.
        self.assertEqual(contract.escape(contract.new_session(views)).stack, ())


class RefusalTests(unittest.TestCase):
    def test_unknown_view_is_refused(self):
        session = contract.new_session((_three_ring(),))
        for call in (lambda: contract.open_view(session, "missing"),
                     lambda: contract.set_base(session, "missing")):
            with self.subTest(call=call):
                with self.assertRaises(contract.FocusContractError):
                    call()

    def test_duplicate_targets_and_views_are_refused(self):
        with self.assertRaises(contract.FocusContractError):
            contract.FocusView(
                "ring", (contract.FocusTarget("one"), contract.FocusTarget("one")))
        with self.assertRaises(contract.FocusContractError):
            contract.new_session((_three_ring(), _three_ring()))

    def test_bad_shapes_and_types_are_refused(self):
        session = contract.new_session((_three_ring(),))
        with self.assertRaises(contract.FocusContractError):
            contract.FocusView("ring", [contract.FocusTarget("one")])
        with self.assertRaises(contract.FocusContractError):
            contract.FocusView("  ")
        with self.assertRaises(contract.FocusContractError):
            contract.FocusTarget("one", enabled=1)
        with self.assertRaises(contract.FocusContractError):
            contract.new_session("ring")
        with self.assertRaises(contract.FocusContractError):
            contract.active_view("not a session")
        with self.assertRaises(contract.FocusContractError):
            contract.step_focus(session, 0)
        with self.assertRaises(contract.FocusContractError):
            contract.step_focus(session, True)
        # Stack depth is bounded: 16 pushes, the 17th is refused.
        ring = contract.new_session((_three_ring(),))
        stacked = ring
        for _ in range(contract.MAX_STACK_DEPTH):
            stacked = contract.open_view(stacked, "ring")
        with self.assertRaises(contract.FocusContractError):
            contract.open_view(stacked, "ring")


class ClassicViewsTests(unittest.TestCase):
    def test_declared_rings_are_valid(self):
        views = contract.classic_focus_views()
        self.assertEqual(len(views), len(contract.MENU_NAMES) + 3)
        for view in views:
            with self.subTest(view=view.name):
                self.assertEqual(contract.verify_focus_order(view), ())

    def test_launcher_and_menus_are_modal_traps(self):
        views = {view.name: view for view in contract.classic_focus_views()}
        self.assertTrue(views["launcher"].modal)
        self.assertEqual(views["launcher"].initial, "canopyLauncherSearch")
        for name in contract.MENU_NAMES:
            menu = views["menu_" + name.lower()]
            self.assertTrue(menu.modal)
            self.assertEqual(menu.initial, menu.targets[0].name)
        self.assertEqual(views["menu_bar"].initial, "File menu")
        self.assertFalse(views["launcher_grid"].modal)

    def test_empty_catalogue_models_no_matching_applications(self):
        views = {view.name: view
                 for view in contract.classic_focus_views(filtered_apps=())}
        self.assertEqual(views["launcher_grid"].targets, ())
        self.assertEqual(contract.verify_focus_order(views["launcher_grid"]), ())

    def test_broken_initial_is_reported(self):
        missing = contract.FocusView(
            "ring", (contract.FocusTarget("one"),), initial="two")
        self.assertEqual(contract.verify_focus_order(missing),
                         ("initial target missing",))
        disabled = contract.FocusView(
            "ring", (contract.FocusTarget("one", enabled=False),), initial="one")
        self.assertEqual(contract.verify_focus_order(disabled),
                         ("initial target disabled",))

    def test_menu_order_matches_menu_bar_declaration(self):
        views = contract.classic_focus_views()
        menu_bar = views[0]
        self.assertEqual(
            tuple(target.name for target in menu_bar.targets),
            tuple(name + " menu" for name in contract.MENU_NAMES))


class DeterminismTests(unittest.TestCase):
    def test_replay_is_identical_across_runs(self):
        commands = (("set_base", "menu_bar"), "next", "next", "previous",
                    ("push", "menu_file"), "next", "pop")
        first = contract.deterministic_trace(contract.classic_focus_views(), commands)
        second = contract.deterministic_trace(contract.classic_focus_views(), commands)
        self.assertEqual(first, second)
        # The full replay, spelled out from the declared menu-bar order
        # (File, Edit, View, Go, Window, Help) and the menu_file item names.
        self.assertEqual(first, (
            ("menu_bar", "File menu"),
            ("menu_bar", "Edit menu"),
            ("menu_bar", "View menu"),
            ("menu_bar", "Edit menu"),
            ("menu_file", "canopyMenuFileOpen"),
            ("menu_file", "canopyMenuFileClose"),
            ("menu_bar", "Edit menu"),
        ))
        self.assertEqual(first[0], ("menu_bar", "File menu"))
        self.assertEqual(first[1], ("menu_bar", "Edit menu"))
        self.assertEqual(first[3], ("menu_bar", "Edit menu"))
        self.assertEqual(first[4], ("menu_file", "canopyMenuFileOpen"))
        self.assertEqual(first[5], ("menu_file", "canopyMenuFileClose"))
        self.assertEqual(first[6], ("menu_bar", "Edit menu"))

    def test_unknown_or_oversized_commands_are_refused(self):
        views = contract.classic_focus_views()
        with self.assertRaises(contract.FocusContractError):
            contract.deterministic_trace(views, ("jump",))
        with self.assertRaises(contract.FocusContractError):
            contract.deterministic_trace(views, (("push", "menu_file", "x"),))
        with self.assertRaises(contract.FocusContractError):
            contract.deterministic_trace(views, "next")
        with self.assertRaises(contract.FocusContractError):
            contract.deterministic_trace(
                views, ("next",) * (contract.MAX_COMMANDS + 1))


class HygieneTests(unittest.TestCase):
    def test_no_qt_clock_randomness_or_network(self):
        source = Path(contract.__file__).read_text(encoding="utf-8")
        for token in ("QTimer", "PyQt", "PySide", "time.sleep", "while True",
                      "Thread(", "asyncio", "socket", "subprocess", "import random",
                      "datetime", "open("):
            with self.subTest(token=token):
                self.assertNotIn(token, source)


if __name__ == "__main__":
    unittest.main()
