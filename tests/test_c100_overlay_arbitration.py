"""Arbitration between two Classic overlays that want the same stack.

Four overlays share one focus stack: launcher (rank 2), quick controls (3),
settings (4) and notifications (5).  ``classicOverlayOrder()`` in
``prototype/classic/main.cpp`` is the one order; each overlay registers one
handler and one ``{priority, open}`` entry in the carrier it discovers by
``objectName``.

This gate names the arbitration rules **as the base implements them**, not as
they ought to be:

R1  PEER-CLOSE.  When B opens while A is open, A is closed, not stacked
    above.  ``claimOverlayFocus()`` calls every other registered handler
    before it writes its own entry, so the second opener closes the first.
    All four overlays report the close as
    ``close overlay=<A> target=peer``; the two that used to be silent
    (launcher, notification centre) were given the same signal and the same
    reason vocabulary, which is what ``tests/test_c100_overlay_event_coverage.py``
    now locks.

R2  LAST-CLAIMANT OWNER.  ``stack.owner`` is one string, written by the last
    overlay to claim.  It is **not** the definition of "on top":
    ``topmostOverlay()`` scans ``stack.meta`` for the lowest priority and
    never reads ``owner``.  The two agree only because peer-close leaves at
    most one meta entry; if two entries ever coexist, ``owner`` is the last
    opener while ``topmostOverlay()`` is the highest-ranked one.  Two more
    second authorities survive: ``Main.qml`` still creates the launcher at
    ``z: 20`` and the notification centre at ``z: 101`` (the notification
    centre is above the launcher at creation, the reverse of the order), and
    the launcher/notification files ignore the injected ``overlayPriority``
    in favour of literal ranks 2 and 5.

R3  DOWNWARD, THEN DOCK, THEN ROOT.  Closing the top overlay gives focus to
    the overlay beneath, else the dock tile the user came from, else the
    first dock tile, else ``Window.window.contentItem`` with event
    ``focus target=none``.  Only the owned pair implements the first two
    steps and the event; the launcher and notification centre restore
    ``previousFocusItem`` and emit nothing.  The final ``contentItem`` branch
    is the window root, which R3 as stated forbids.

R4  GUARDED ENTRY, UNGUARDED CLAIM.  ``openControls()`` and ``openPanel()``
    begin with ``if (opened) return``.  ``openLauncher()`` and
    ``openCenter()`` do not.  ``claimOverlayFocus()`` itself is unguarded in
    all four: a direct second claim rewrites the same keyed meta/handler (so
    no duplicate entry) but captures ``previousFocusItem`` from inside the
    overlay and emits a second ``open`` event.  The ``toggle*`` entry points
    are not idempotent by design: the second activation closes.

The source is read as text.  This file never starts Qt, opens a window or
claims a desktop result, so it proves structure, not paint order.  Line
numbers in docstrings are the base this gate was written against
(``integration/canopy-plasma6-20261127`` at 40c34ec7); assertion messages
carry the current line number as well.

Known rule debts are pinned in ``RULE_DEBTS`` and in the skipped
``test_rule_*_decided`` cases at the end.  Those skips are the tests that must
be enabled once the owner decides the rule; they assert the stronger form and
would fail on today's base.
"""
from __future__ import annotations

from itertools import permutations
from pathlib import Path
from typing import Callable
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

OVERLAY_FILES = {
    "launcher": "LauncherOverlay.qml",
    "quick_controls": "QuickControlsOverlay.qml",
    "settings": "SettingsPanel.qml",
    "notifications": "NotificationCenter.qml",
}

# Root ids and entry points, read from each QML file and checked by name.
ROOTS = {
    "launcher": "launcher",
    "quick_controls": "quickControls",
    "settings": "settingsPanel",
    "notifications": "notificationCenter",
}

# The arbitration matrix as the base implements it.  A change here is a rule
# change, not a refactor: update the docstring and the owner decision first.
EXPECTED = {
    "launcher": {
        "emits": True,
        "open_guard": False,
        "claim_guard": False,
        "downward": False,
        "dock_restore": False,
        "priority_init": 99,
        "priority_reset": 99,
        "root_fallbacks": 0,
        "quick_override": True,
    },
    "quick_controls": {
        "emits": True,
        "open_guard": True,
        "claim_guard": False,
        "downward": True,
        "dock_restore": True,
        "priority_init": 1000,
        "priority_reset": 1000,
        "root_fallbacks": 2,
        "quick_override": False,
    },
    "settings": {
        "emits": True,
        "open_guard": True,
        "claim_guard": False,
        "downward": True,
        "dock_restore": True,
        "priority_init": 99,
        "priority_reset": 1000,
        "root_fallbacks": 0,
        "quick_override": False,
    },
    "notifications": {
        "emits": True,
        "open_guard": True,
        "claim_guard": False,
        "downward": True,
        "dock_restore": True,
        "priority_init": 99,
        "priority_reset": 1000,
        "root_fallbacks": 0,
        "quick_override": True,
    },
}

# Closed debt ledger.  Each entry is an exact count, so a third instance fails
# and removing one without shrinking the ledger fails too.
RULE_DEBTS = {
    "R3_ROOT_FOCUS_FALLBACK": {
        "quick_controls": 2,
    },
    # Closed by #1080: the launcher and the notification centre declare the
    # signal and emit open/close. The key stays so the ledger is still a
    # ledger: an entry here must name a panel that genuinely keeps the debt.
    "R1_SILENT_LEGACY_ARBITRATION": [],
    # The notification centre gained the guarded open with its keyboard
    # contract (#1144); the launcher's open remains unguarded.
    "R4_UNGUARDED_LEGACY_OPEN": ["launcher"],
    "R2_LEGACY_QUICK_OVERRIDE": ["launcher", "notifications"],
}


def read(name: str) -> str:
    return (CLASSIC / name).read_text(encoding="utf-8")


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop full-line comments so a comment cannot satisfy a code assertion."""
    return "\n".join(line for line in normalized(source).split("\n")
                     if not line.lstrip().startswith("//"))


def function_body(source: str, name: str) -> str:
    match = re.search(r"\bfunction\s+" + re.escape(name) + r"\s*\(", source)
    if not match:
        raise AssertionError("missing function " + name)
    brace = source.index("{", match.end())
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function " + name)


def line_of(source: str, needle: str, nth: int = 0) -> int:
    """1-based line of the nth occurrence, for failure messages."""
    index = -1
    for _ in range(nth + 1):
        index = source.find(needle, index + 1)
        if index < 0:
            raise AssertionError("missing source text: " + needle)
    return source.count("\n", 0, index) + 1


def parse_order(main_source: str) -> list[str]:
    """The one order, read from main.cpp, never re-declared by this test."""
    source = code_only(main_source)
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{(.*?)\}",
        source, re.S)
    if not match:
        raise AssertionError("main.cpp has no classicOverlayOrder()")
    order = re.findall(r'QStringLiteral\("([a-z_]+)"\)', match.group(1))
    if not order:
        raise AssertionError("classicOverlayOrder() names no overlays")
    return order


class Contract:
    """Parsed structure of one overlay's arbitration functions."""

    def __init__(self, overlay_id: str, order: list[str]):
        self.id = overlay_id
        self.file = OVERLAY_FILES[overlay_id]
        self.root = ROOTS[overlay_id]
        self.text = normalized(read(self.file))
        self.code = code_only(self.text)
        self.order = order
        self.rank = order.index(overlay_id) + 1
        self.open = function_body(
            self.code, {
                "launcher": "openLauncher",
                "quick_controls": "openControls",
                "settings": "openPanel",
                "notifications": "openCenter",
            }[overlay_id])
        self.claim = function_body(self.code, "claimOverlayFocus")
        self.release = function_body(self.code, "releaseOverlayFocus")
        self.topmost = function_body(self.code, "topmostOverlay")
        self.close = function_body(self.code, "closeTopmostOverlay")
        self.dismiss = function_body(
            self.code, {
                "launcher": "dismissLauncher",
                "quick_controls": "dismissControls",
                "settings": "dismissPanel",
                "notifications": "dismissCenter",
            }[overlay_id])
        self.toggle = function_body(
            self.code, {
                "launcher": "toggleLauncher",
                "quick_controls": "toggleControls",
                "settings": "togglePanel",
                "notifications": "toggleCenter",
            }[overlay_id])
        self.emits = "signal overlayStackEvent" in self.code
        # The literal quick-controls rank override is a source fact, not a
        # consequence of being silent: #1080 gave the legacy pair the signal
        # without touching topmostOverlay(), so the model must read the
        # override from the file instead of inferring it from ``emits``.
        override = re.search(
            r'quick\.opened === true && (\d+) < bestPriority', self.topmost)
        self.quick_override = override is not None
        self.quick_override_rank = int(override.group(1)) if override else 0
        self.open_guard = bool(
            re.match(r"\s*if\s*\(opened\)\s*return\b", self.open))
        self.claim_guard = bool(
            re.match(r"\s*if\s*\(opened\)\s*return\b", self.claim))
        self.downward = "topmostOverlay()" in self.release
        self.dock_restore = "dockTile()" in self.release
        self.priority_init = int(re.search(
            r"property\s+int\s+priority\s*:\s*(\d+)", self.code).group(1))
        reset = re.search(r"stack\.priority\s*=\s*(\d+)", self.release)
        self.priority_reset = int(reset.group(1)) if reset else -1
        self.root_fallbacks = (
            self.release.count("contentItem.forceActiveFocus")
            + self.close.count("contentItem.forceActiveFocus"))
        self.priority_writes = self.code.count("stack.priority")

    def where(self, location: str) -> str:
        return "%s:%d" % (self.file, line_of(self.text, location))


class ArbitrationModel:
    """A small model of the QML state machine, parameterized by the parse.

    It exists to answer "what happens next" over every pair without a Qt
    runtime.  The source assertions next to each model test pin the same
    operations, so the model cannot drift from the files silently.
    """

    def __init__(self, contracts: dict[str, Contract], order: list[str]):
        self.contracts = contracts
        self.order = order
        self.meta: dict[str, dict] = {}
        self.handlers: dict[str, Callable[[], None]] = {}
        self.owner = ""
        self.opened: set[str] = set()
        self.focus = "dock"
        self.previous = "dock"
        self.events: list[tuple] = []

    def priority(self, overlay_id: str) -> int:
        return self.order.index(overlay_id) + 1

    def topmost(self, caller: str) -> str:
        best = ""
        best_priority = 1000
        for key, meta in self.meta.items():
            if meta["open"] is True and meta["priority"] < best_priority:
                best = key
                best_priority = meta["priority"]
        # LauncherOverlay.qml and NotificationCenter.qml special-case quick
        # controls at its numeric rank even when it never joined the stack.
        if (self.contracts[caller].quick_override
                and "quick_controls" in self.opened
                and self.priority("quick_controls") < best_priority):
            best = "quick_controls"
            best_priority = self.priority("quick_controls")
        return best

    def claim(self, overlay_id: str) -> None:
        for key in list(self.handlers):
            if key != overlay_id:
                self.handlers[key]()
        self.meta.pop(overlay_id, None)
        self.handlers[overlay_id] = (
            lambda oid=overlay_id: self.dismiss(oid, "peer"))
        self.meta[overlay_id] = {
            "priority": self.priority(overlay_id),
            "open": True,
        }
        self.owner = overlay_id
        self.previous = self.focus
        self.opened.add(overlay_id)
        if self.contracts[overlay_id].emits:
            self.events.append(("open", overlay_id, ""))
        self.focus = overlay_id

    def open(self, overlay_id: str) -> bool:
        if self.contracts[overlay_id].open_guard and overlay_id in self.opened:
            return False
        self.claim(overlay_id)
        return True

    def dismiss(self, overlay_id: str, reason: str = "peer") -> None:
        if overlay_id not in self.opened:
            return
        self.opened.discard(overlay_id)
        self.meta.pop(overlay_id, None)
        self.handlers.pop(overlay_id, None)
        if self.owner == overlay_id:
            self.owner = ""
        contract = self.contracts[overlay_id]
        if contract.emits:
            self.events.append(("close", overlay_id, reason))
        beneath = self.topmost(overlay_id)
        if contract.downward and beneath:
            self.focus = beneath
            self.events.append(("focus", overlay_id, beneath))
            self.previous = None
            return
        if contract.dock_restore:
            self.focus = "dock"
            self.events.append(("focus", overlay_id, "dock"))
            self.previous = None
            return
        # Legacy release restores whatever was focused, without checking that
        # it still lives in a visible overlay or in the dock.
        self.focus = self.previous or overlay_id
        self.previous = None

    def close_topmost(self, caller: str) -> str:
        top = self.topmost(caller)
        if top == "":
            if self.contracts[caller].dock_restore:
                self.focus = "dock"
                self.events.append(("focus", caller, "dock"))
                return "dock"
            if caller in self.opened:
                self.dismiss(caller, "topmost")
                return "self"
            return "nothing"
        if top == caller:
            self.dismiss(caller, "topmost")
            return "self"
        if top in self.handlers:
            self.handlers[top]()
            return "peer"
        if caller in self.opened:
            self.dismiss(caller, "topmost")
            return "self"
        return "nothing"

    def toggle(self, overlay_id: str) -> str:
        if overlay_id in self.opened:
            self.close_topmost(overlay_id)
            return "closed"
        self.open(overlay_id)
        return "opened"


class ArbitrationSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = normalized(read("main.cpp"))
        cls.order = parse_order(cls.main)
        cls.ids = [name for name in cls.order if name != "menu"]
        cls.contracts = {name: Contract(name, cls.order) for name in cls.ids}

    def model(self) -> ArbitrationModel:
        return ArbitrationModel(self.contracts, self.order)


class CoverageTests(ArbitrationSource):
    def test_the_gate_covers_the_four_shared_overlays_in_the_one_order(self):
        """main.cpp:3020-3028 declares the order this gate reads."""
        self.assertEqual(
            self.order,
            ["menu", "launcher", "quick_controls", "settings", "notifications"],
            "order changed; update every rule in this gate")
        self.assertEqual(self.ids, list(OVERLAY_FILES))
        for name, filename in OVERLAY_FILES.items():
            self.assertTrue((CLASSIC / filename).is_file(), filename)
            self.assertEqual(self.contracts[name].rank,
                             self.order.index(name) + 1)

    def test_the_contract_matrix_is_the_named_rule_set(self):
        """The matrix at EXPECTED, one row per parsed overlay.

        Rows are read from the whole of each overlay file; the merged tree is
        LauncherOverlay.qml (812 lines), QuickControlsOverlay.qml (1132),
        SettingsPanel.qml (1089) and NotificationCenter.qml (1012).
        """
        parsed = {
            name: {
                field: getattr(contract, field)
                for field in EXPECTED[name]
            }
            for name, contract in self.contracts.items()
        }
        self.assertEqual(parsed, EXPECTED)


class Rule1PeerCloseTests(ArbitrationSource):
    def test_rule1_a_second_open_closes_the_first_instead_of_stacking_it(self):
        """Every ordered pair: A then B leaves B alone, with A dismissed.

        Source: claimOverlayFocus() peer loop, e.g.
        QuickControlsOverlay.qml:757-781 and LauncherOverlay.qml:347-371.
        """
        for first, second in permutations(self.ids, 2):
            with self.subTest(first=first, second=second):
                model = self.model()
                model.open(first)
                model.open(second)
                self.assertEqual(set(model.meta), {second})
                self.assertNotIn(first, model.opened)
                self.assertEqual(model.owner, second)
                self.assertEqual(model.focus, second)
                contract = self.contracts[first]
                if contract.emits:
                    self.assertIn(("close", first, "peer"), model.events)
                else:
                    self.assertFalse(
                        [event for event in model.events if event[0] == "close"],
                        "%s should stay silent" % contract.where(
                            "function dismiss"))

    def test_rule1_each_peer_handler_calls_that_overlays_dismiss(self):
        """The handler is the peer's dismiss, not a direct visibility write.

        QuickControlsOverlay.qml:770-773, SettingsPanel.qml:457-460,
        LauncherOverlay.qml:358-361, NotificationCenter.qml:562-565.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                match = re.search(
                    r"stack\.handlers\[overlayId\]\s*=\s*function\(\)\s*\{\s*"
                    r"(\w+)\.(\w+)\(\)", contract.claim, re.S)
                self.assertIsNotNone(
                    match, contract.where("stack.handlers[overlayId] = function"))
                assert match is not None
                self.assertEqual(match.group(1), contract.root)
                self.assertEqual(match.group(2), {
                    "launcher": "dismissLauncher",
                    "quick_controls": "dismissControls",
                    "settings": "dismissPanel",
                    "notifications": "dismissCenter",
                }[name])

    def test_rule1_peer_close_is_reported_as_a_reason_not_a_target(self):
        """``close ... target=peer`` is the third field holding a *reason*.

        QuickControlsOverlay.qml:584-592 and SettingsPanel.qml:243-252:
        the default reason is "peer"; Escape passes "topmost".
        """
        for name in ("quick_controls", "settings"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertIn('overlayStackEvent("close", overlayId, reason)',
                              contract.dismiss,
                              contract.where("overlayStackEvent(\"close\""))
                self.assertIn('reason = "peer"', contract.dismiss)
                self.assertIn("reason === undefined", contract.dismiss)
                self.assertIn("reason", contract.dismiss)

    def test_rule1_every_panel_emits_its_own_peer_close(self):
        """All four overlays declare the signal and report a peer close.

        #1080 closed the last silent panel: LauncherOverlay.qml:457-461
        dismissed without a word while main.cpp:3107-3116 connected the
        logger only when the signal existed. The notification centre had
        already gained the signal with its keyboard contract (#1144), which
        is the shape both files now share: one signal, a close carrying the
        reason, and a default reason of "peer".
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertTrue(contract.emits)
                self.assertIn('overlayStackEvent("close", overlayId, reason)',
                              contract.dismiss,
                              contract.where('overlayStackEvent("close"'))
                self.assertIn('reason = "peer"', contract.dismiss)
        self.assertIn(
            'indexOfSignal(\n                "overlayStackEvent'
            '(QString,QString,QString)") >= 0',
            self.main)
        self.assertEqual(
            self.main.count("overlayStackEvent(QString,QString,QString)"), 2)

    def test_rule1_peer_loop_reads_a_snapshot_before_a_dismiss_mutates_it(self):
        """Closing a peer deletes its handler; the keys snapshot keeps the loop.

        QuickControlsOverlay.qml:759-768: keys are copied before any handler
        runs, so a handler that removes itself cannot skip the next peer.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                claim = contract.claim
                keys = claim.index("var keys = []")
                snapshot = claim.index("for (var key in stack.handlers)")
                call = claim.index("stack.handlers[keys[i]]()")
                self.assertLess(keys, snapshot)
                self.assertLess(snapshot, call)
                self.assertLess(call, claim.index("stack.meta[overlayId] ="))

    def test_rule1_open_over_open_never_leaves_two_meta_entries(self):
        """Three openers in sequence still leave exactly one entry.

        claimOverlayFocus() deletes its own key before writing it, and the
        peer loop runs first (QuickControlsOverlay.qml:769-774).
        """
        for sequence in permutations(self.ids, 3):
            with self.subTest(sequence=sequence):
                model = self.model()
                for name in sequence:
                    model.open(name)
                self.assertEqual(len(model.meta), 1)
                self.assertEqual(set(model.meta), {sequence[-1]})
                self.assertEqual(model.opened, {sequence[-1]})
                self.assertEqual(model.owner, sequence[-1])
        for name, contract in self.contracts.items():
            with self.subTest(source=name):
                self.assertLess(
                    contract.claim.index("delete stack.meta[overlayId]"),
                    contract.claim.index("stack.meta[overlayId] ="))

    def test_rule1_focus_lands_on_the_second_opener(self):
        """focusFirst() runs after the claim writes ownership.

        QuickControlsOverlay.qml:778-781; SettingsPanel.qml:468-471;
        LauncherOverlay.qml:367-370; NotificationCenter.qml:571-574.
        """
        for first, second in permutations(self.ids, 2):
            with self.subTest(first=first, second=second):
                model = self.model()
                model.open(first)
                model.open(second)
                self.assertEqual(model.focus, second)
                if self.contracts[second].emits:
                    self.assertEqual(model.events[-1], ("open", second, ""))
        for name, contract in self.contracts.items():
            with self.subTest(source=name):
                self.assertLess(contract.claim.index("stack.owner = overlayId"),
                                contract.claim.index("focusFirst()"))


class Rule2OwnerTests(ArbitrationSource):
    def test_rule2_owner_is_one_string_written_by_the_last_claimant(self):
        """``property string owner`` plus one write per claim.

        QuickControlsOverlay.qml:618,774; SettingsPanel.qml:280,463;
        LauncherOverlay.qml:215,364; NotificationCenter.qml:419,568.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertEqual(
                    contract.code.count('property string owner: ""'), 1,
                    contract.where("property string owner"))
                self.assertEqual(contract.claim.count("stack.owner = overlayId"),
                                 1)
                self.assertNotIn("owner = [", contract.claim)
                self.assertNotIn("owner.add", contract.claim)
                self.assertLess(
                    contract.claim.index("stack.meta[overlayId] ="),
                    contract.claim.index("stack.owner = overlayId"))

    def test_rule2_owner_means_last_claimant_not_topmost(self):
        """``owner`` is never consulted to decide who receives Escape.

        topmostOverlay() scans meta by priority only, e.g.
        QuickControlsOverlay.qml:827-841.  With two entries (a rule the
        peer-close currently prevents) owner and topmost disagree:
        notifications opened last owns the stack, launcher still outranks it.
        """
        for name, contract in self.contracts.items():
            with self.subTest(source=name):
                self.assertNotIn("owner", contract.topmost)
        model = self.model()
        model.meta = {
            "launcher": {"priority": model.priority("launcher"), "open": True},
            "notifications": {
                "priority": model.priority("notifications"), "open": True},
        }
        model.owner = "notifications"
        self.assertEqual(model.topmost("settings"), "launcher")
        self.assertNotEqual(model.owner, model.topmost("settings"))

    def test_rule2_release_clears_owner_only_when_it_still_owns(self):
        """The guard prevents a late release stealing a newer owner.

        QuickControlsOverlay.qml:789-792; SettingsPanel.qml:479-482;
        LauncherOverlay.qml:378-381; NotificationCenter.qml:583-586.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertIn("if (stack.owner === overlayId)",
                              contract.release)
                self.assertIn('stack.owner = ""', contract.release)
        model = self.model()
        model.open("quick_controls")
        model.open("settings")
        model.owner = "settings"
        model.dismiss("quick_controls")
        self.assertEqual(model.owner, "settings")

    def test_rule2_stack_priority_is_write_only_and_disagrees_on_its_sentinel(
            self):
        """``stack.priority`` is assigned twice and never read.

        Claim writes it, release resets it, topmostOverlay() reads
        ``meta.priority`` instead.  LauncherOverlay.qml:380 resets to 99;
        QuickControlsOverlay.qml:791, SettingsPanel.qml:481 and
        NotificationCenter.qml now reset to the fail-closed 1000.  Settings
        also starts at 99 (SettingsPanel.qml:281) and resets to 1000.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertEqual(contract.priority_writes, 2)
                self.assertNotIn("stack.priority", contract.topmost)
                self.assertNotIn("stack.priority", contract.close)
                self.assertNotIn("stack.priority", contract.claim.replace(
                    "stack.priority = escapePrecedence", ""))
        self.assertEqual(
            {name: contract.priority_init
             for name, contract in self.contracts.items()},
            {"launcher": 99, "quick_controls": 1000,
             "settings": 99, "notifications": 99})
        self.assertEqual(
            {name: contract.priority_reset
             for name, contract in self.contracts.items()},
            {"launcher": 99, "quick_controls": 1000,
             "settings": 1000, "notifications": 1000})

    def test_rule2_main_qml_creation_z_disagrees_with_the_one_order(self):
        """At QML creation the notification centre is above the launcher.

        Main.qml:289-292 creates LauncherOverlay at ``z: 20`` and
        Main.qml:305-308 creates NotificationCenter at ``z: 101``.  The one
        order derives 103 for the launcher and 100 for notifications, so the
        two sources disagree until main.cpp:3076-3116 overwrites every item
        and exits on failure (main.cpp:4001-4006).  This is why a QML-only
        scene is not evidence of the shipped order.
        """
        qml = normalized(read("Main.qml"))
        launcher = re.search(r"LauncherOverlay\s*\{[^}]*?\bz:\s*(\d+)",
                             qml, re.S)
        notifications = re.search(
            r"NotificationCenter\s*\{[^}]*?\bz:\s*(\d+)", qml, re.S)
        self.assertIsNotNone(launcher, "Main.qml:292")
        self.assertIsNotNone(notifications, "Main.qml:308")
        assert launcher is not None and notifications is not None
        launcher_z = int(launcher.group(1))
        notifications_z = int(notifications.group(1))
        derived = {
            name: 100 + (len(self.order) - self.order.index(name) - 1)
            for name in self.ids
        }
        self.assertEqual(launcher_z, 20)
        self.assertEqual(notifications_z, 101)
        self.assertNotEqual(launcher_z, derived["launcher"])
        self.assertNotEqual(notifications_z, derived["notifications"])
        # At creation the QML order is notification above launcher; the one
        # order is launcher above notification.
        self.assertGreater(notifications_z, launcher_z)
        self.assertGreater(derived["launcher"], derived["notifications"])
        self.assertIn('item->setZ(z)', self.main)
        self.assertIn('item->setProperty("overlayPriority", rank)', self.main)
        self.assertIn("CLASSIC_OVERLAY_ORDER_FAIL", self.main)

    def test_rule2_legacy_pair_ignores_the_injected_priority(self):
        """The host injects a rank into all four; two files ignore it.

        main.cpp:3103 writes ``overlayPriority`` for every scene entry.
        QuickControlsOverlay.qml:607-608 and SettingsPanel.qml:267-268 read
        it.  LauncherOverlay.qml:204 and NotificationCenter.qml:408 keep a
        literal ``escapePrecedence`` and never mention ``overlayPriority``,
        a second authority that agrees today only because the literals match
        the current order.
        """
        self.assertIn('item->setProperty("overlayPriority", rank)', self.main)
        for name in ("quick_controls", "settings"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertIn("escapePrecedence: overlayPriority",
                              contract.code)
                self.assertIn("property int overlayPriority: 1000",
                              contract.code)
        for name in ("launcher", "notifications"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertEqual(contract.code.count("overlayPriority"), 0)
                match = re.search(
                    r"readonly property int escapePrecedence: (\d+)",
                    contract.code)
                self.assertIsNotNone(
                    match, contract.where("readonly property int "
                                          "escapePrecedence"))
                assert match is not None
                self.assertEqual(int(match.group(1)), contract.rank)

    def test_rule2_one_visible_overlay_is_the_focus_binding(self):
        """``visible: opened`` and ``focus: opened`` in all four roots.

        LauncherOverlay.qml:437-438, QuickControlsOverlay.qml:885-886,
        SettingsPanel.qml:575-576, NotificationCenter.qml:641-642.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertIn("visible: opened", contract.code)
                self.assertIn("focus: opened", contract.code)
        model = self.model()
        for name in self.ids:
            model.open(name)
            self.assertEqual(len(model.opened), 1)


class Rule3FocusDownTests(ArbitrationSource):
    def test_rule3_close_topmost_consults_menu_then_the_registered_top(self):
        """A shell menu consumes Escape first; then the top's handler runs.

        QuickControlsOverlay.qml:843-865; SettingsPanel.qml:533-560;
        LauncherOverlay.qml:410-435; NotificationCenter.qml:614-639.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertLess(contract.close.index("closeShellMenus()"),
                                contract.close.index("topmostOverlay()"))
                self.assertIn("top === overlayId", contract.close)
                self.assertIn("stack.handlers[top]()", contract.close)

    def test_rule3_downward_handoff_exists_only_in_the_owned_pair(self):
        """The emitting overlays prefer the overlay beneath before the dock.

        QuickControlsOverlay.qml:795-804, SettingsPanel.qml:485-494 and
        NotificationCenter's keyboard contract (#1047) all take the beneath
        step and emit the focus target. LauncherOverlay.qml:373-387 has no
        beneath step and no event.
        """
        for name in ("quick_controls", "settings", "notifications"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertIn("var beneath = topmostOverlay()", contract.release)
                self.assertIn("overlayStackEvent(\"focus\", overlayId, beneath)",
                              contract.release)
                self.assertLess(
                    contract.release.index("var beneath = topmostOverlay()"),
                    contract.release.index("dockTile()"))
        for name in ("launcher",):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertNotIn("topmostOverlay()", contract.release)
                self.assertNotIn("overlayStackEvent", contract.release)
        model = self.model()
        model.meta = {
            "quick_controls": {
                "priority": model.priority("quick_controls"), "open": True},
            "settings": {"priority": model.priority("settings"), "open": True},
        }
        model.opened = {"quick_controls", "settings"}
        model.focus = "quick_controls"
        model.dismiss("quick_controls", "topmost")
        self.assertEqual(model.focus, "settings")
        self.assertIn(("focus", "quick_controls", "settings"), model.events)

    def test_rule3_dock_tile_is_the_second_target_and_is_a_button(self):
        """The emitting release checks dock membership, then the first tile.

        QuickControlsOverlay.qml:806-820, SettingsPanel.qml:496-510 and the
        notification centre's keyboard contract. DockTile.qml:7-9 is a
        Button, so the handoff is a visible focus ring.
        """
        for name in ("quick_controls", "settings", "notifications"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                release = contract.release
                self.assertIn("dockContains(previousFocusItem)", release)
                self.assertLess(release.index("dockContains(previousFocusItem)"),
                                release.index("var dock = dockTile()"))
                self.assertIn('overlayStackEvent("focus", overlayId, "dock")',
                              release)
        dock_tile = code_only(read("DockTile.qml"))
        self.assertTrue(dock_tile.lstrip().startswith("import"))
        self.assertIn("Button {", dock_tile)
        self.assertIn('objectName: "canopyDockTile"', dock_tile)

    def test_rule3_the_root_fallback_is_reachable_and_is_a_contradiction(self):
        """R3 says never the window root; the base has two root fallbacks.

        QuickControlsOverlay.qml:828 and :867 call
        ``Window.window.contentItem.forceActiveFocus()`` and emit
        ``focus target=none``.  This is debt R3_ROOT_FOCUS_FALLBACK.

        SettingsPanel's two were closed by #1099: its last resort is
        ``shellFocusFallback()``, the first shell tab stop outside the panel,
        so this panel never hands focus to the window root at all.
        """
        counts = {name: contract.root_fallbacks
                  for name, contract in self.contracts.items()}
        self.assertEqual(counts, {"launcher": 0, "quick_controls": 2,
                                  "settings": 0, "notifications": 0})
        contract = self.contracts["quick_controls"]
        self.assertIn("Window.window.contentItem.forceActiveFocus()",
                      contract.release)
        settings = self.contracts["settings"]
        self.assertNotIn("Window.window.contentItem.forceActiveFocus()",
                         settings.release)
        self.assertNotIn("Window.window.contentItem.forceActiveFocus()",
                         settings.close)
        self.assertIn("shellFocusFallback()", settings.release)
        self.assertIn("Window.window.contentItem.forceActiveFocus()",
                      contract.close)
        self.assertIn('overlayStackEvent("focus", overlayId, "none")',
                      contract.release)

    def test_rule3_legacy_topmost_overrides_the_fail_closed_sentinel(self):
        """A quick-controls copy that never joined the stack can still win.

        LauncherOverlay.qml:400-405 and NotificationCenter.qml:604-609 force
        ``best = "quick_controls"`` when ``opened`` is true, even though its
        own escapePrecedence is the 1000 sentinel.  The owned pair returns ""
        in the same state, so the two generations disagree about the top.
        """
        quick_rank = self.order.index("quick_controls") + 1
        for name in ("launcher", "notifications"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                match = re.search(
                    r'quick\.opened === true && (\d+) < bestPriority',
                    contract.topmost)
                self.assertIsNotNone(
                    match, contract.where("quick.opened === true"))
                assert match is not None
                self.assertEqual(int(match.group(1)), quick_rank)
                self.assertIn('best = "quick_controls"', contract.topmost)
        for name in ("quick_controls", "settings"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertNotIn('"quick_controls"', contract.topmost)
                self.assertNotRegex(contract.topmost,
                                    r"\d+\s*<\s*bestPriority")
        model = self.model()
        model.opened = {"quick_controls"}
        self.assertEqual(model.topmost("launcher"), "quick_controls")
        self.assertEqual(model.topmost("settings"), "")

    def test_rule3_close_topmost_falls_back_to_self_rather_than_stranding(self):
        """If the shared handler is gone, the focused overlay closes itself."""
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertIn("%s.opened" % contract.root, contract.close)
                tail = contract.close[contract.close.index("stack.handlers[top]"):]
                self.assertRegex(tail, r"dismiss\w*\(")


class Rule4IdempotenceTests(ArbitrationSource):
    def test_rule4_only_the_owned_pair_guards_a_second_open(self):
        """``if (opened) return`` is in openControls/openPanel/openCenter.

        QuickControlsOverlay.qml:565-571; SettingsPanel.qml:231-237;
        LauncherOverlay.qml:449-453 stays unguarded. The notification centre
        gained the guard with its keyboard contract (#1047).
        """
        self.assertEqual(
            {name: contract.open_guard
             for name, contract in self.contracts.items()},
            {"launcher": False, "quick_controls": True,
             "settings": True, "notifications": True})
        for name in ("quick_controls", "settings", "notifications"):
            contract = self.contracts[name]
            with self.subTest(overlay=name):
                self.assertTrue(contract.open.lstrip().startswith("if (opened)"))

    def test_rule4_claim_is_unguarded_so_a_second_claim_is_not_idempotent(self):
        """The guard is on the entry, not on claimOverlayFocus().

        QuickControlsOverlay.qml:757; SettingsPanel.qml:446;
        LauncherOverlay.qml:347; NotificationCenter.qml:551.  A second claim
        re-runs the capture and (for the owned pair) the open event.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertFalse(contract.claim_guard)
                self.assertNotIn("if (opened)", contract.claim)
                self.assertLess(
                    contract.claim.index("previousFocusItem = Window.window"),
                    contract.claim.index("focusFirst()"))
        model = self.model()
        model.open("quick_controls")
        model.claim("quick_controls")
        self.assertEqual(len(model.meta), 1)
        self.assertEqual(model.owner, "quick_controls")
        self.assertEqual(
            [event for event in model.events if event[0] == "open"],
            [("open", "quick_controls", ""), ("open", "quick_controls", "")])

    def test_rule4_second_claim_keeps_one_entry_but_recaptures_focus(self):
        """Storage is keyed, so no second entry; focus capture is not keyed.

        The second claim captures ``activeFocusItem`` from inside the overlay
        (claim line ``previousFocusItem = ...``), so the original dock tile is
        lost.  Owned release falls back to the first dock tile; legacy release
        restores the inner item of a now-hidden overlay.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                model = self.model()
                model.open(name)
                model.claim(name)
                self.assertEqual(len(model.meta), 1)
                self.assertEqual(len(model.handlers), 1)
                self.assertEqual(model.previous, name)
                model.dismiss(name)
                if contract.dock_restore:
                    self.assertEqual(model.focus, "dock")
                else:
                    self.assertEqual(
                        model.focus, name,
                        "legacy release restores an item inside the hidden "
                        "overlay: " + contract.where(
                            "previousFocusItem.forceActiveFocus"))

    def test_rule4_toggle_closes_on_the_second_activation(self):
        """A double activation routed through toggle is open-then-close.

        QuickControlsOverlay.qml:594-597; SettingsPanel.qml:253-256;
        LauncherOverlay.qml:462-465; NotificationCenter.qml:396-401.
        """
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertRegex(
                    contract.toggle,
                    r"if\s*\(opened\)\s*close\w+\(\)\s*else\s*open\w+\(\)")
                model = self.model()
                model.open(name)
                self.assertEqual(model.toggle(name), "closed")
                self.assertNotIn(name, model.opened)
                self.assertEqual(len(model.meta), 0)

    def test_rule4_open_entry_sets_opened_before_claim_without_a_second_entry(
            self):
        """openControls() sets opened = true *and* claim sets it again.

        QuickControlsOverlay.qml:568 and :777.  The duplicate write does not
        create a second entry, but it means the visible flag is true before
        the stack is written; a claim that returned early would leave an
        unowned visible overlay.
        """
        contract = self.contracts["quick_controls"]
        self.assertEqual(contract.open.count("opened = true"), 1)
        self.assertEqual(contract.claim.count("opened = true"), 1)
        model = self.model()
        model.open("quick_controls")
        self.assertEqual(len(model.meta), 1)
        self.assertEqual(model.owner, "quick_controls")

    def test_rule4_named_rule_debts_are_exact_and_closed(self):
        """The contradiction ledger: a third instance or a silent fix fails.

        Root fallbacks: QuickControlsOverlay.qml:828,867 (SettingsPanel's two
        were closed by #1099, which hands the last resort to the first shell
        tab stop instead of the window root).  Unguarded opens:
        LauncherOverlay.qml:485 and NotificationCenter.qml:447.  Legacy quick
        override: LauncherOverlay.qml:403 and NotificationCenter.qml:607.
        The R1 silence debt is empty since #1080 gave both legacy panels the
        signal.
        """
        root_fallbacks = {
            name: contract.root_fallbacks
            for name, contract in self.contracts.items()
            if contract.root_fallbacks
        }
        self.assertEqual(root_fallbacks,
                         RULE_DEBTS["R3_ROOT_FOCUS_FALLBACK"])
        for name in RULE_DEBTS["R1_SILENT_LEGACY_ARBITRATION"]:
            self.assertFalse(self.contracts[name].emits)
        for name in RULE_DEBTS["R4_UNGUARDED_LEGACY_OPEN"]:
            self.assertFalse(self.contracts[name].open_guard)
        for name in RULE_DEBTS["R2_LEGACY_QUICK_OVERRIDE"]:
            self.assertIn('"quick_controls"', self.contracts[name].topmost)


class RuleDecisionPendingTests(ArbitrationSource):
    """Tests for the stronger rule.  Enable each when the owner decides it.

    They are skipped, not expected failures: an expected failure would turn
    into a suite failure the day the rule is fixed.
    """

    @unittest.skip("RULE_UNDECIDED R3: base can focus contentItem (4 sites)")
    def test_rule3_decided_focus_never_targets_the_window_root(self):
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                body = contract.release + contract.close
                detail = ("%s: release/close focus the window root"
                          % contract.file)
                if "contentItem.forceActiveFocus" in body:
                    detail = contract.where("contentItem.forceActiveFocus")
                self.assertNotIn("contentItem.forceActiveFocus", body, detail)

    @unittest.skip("RULE_UNDECIDED R4: launcher/notification open unguarded")
    def test_rule4_decided_every_open_entry_is_idempotent(self):
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertTrue(contract.open_guard,
                                contract.where("function open"))

    def test_rule1_decided_every_dismiss_reports_peer_close(self):
        for name, contract in self.contracts.items():
            with self.subTest(overlay=name):
                self.assertIn(
                    'overlayStackEvent("close", overlayId, reason)',
                    contract.dismiss,
                    contract.where("function dismiss"))

    @unittest.skip("RULE_UNDECIDED R2: owner is last claim, not topmost")
    def test_rule2_decided_owner_equals_topmost_when_two_entries_exist(self):
        model = self.model()
        model.meta = {
            "launcher": {"priority": model.priority("launcher"), "open": True},
            "notifications": {
                "priority": model.priority("notifications"), "open": True},
        }
        model.owner = "notifications"
        self.assertEqual(model.owner, model.topmost("settings"))


if __name__ == "__main__":
    unittest.main()
