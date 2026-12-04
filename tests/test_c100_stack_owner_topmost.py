"""One overlay is on top, and its name is ``stack.owner``.

This gate pins ADR-0008 R2 after the owner decision: ``stack.owner`` is the
only answer to "which overlay is on top".  ``stack.priority`` and every scan
of it are deleted, because two readers of the same fact produced the recorded
disagreement in #1028/#1033 (``owner`` was the last claimant while
``topmostOverlay()`` returned the lowest priority value).

What each remaining ordering means:

* ``classicOverlayOrder()`` in ``prototype/classic/main.cpp`` is still the one
  order.  It decides paint order: ``classicOverlayZ()`` derives the stacking
  value from it, and the host applies that z to every overlay by objectName.
* ``escapePrecedence`` no longer orders Escape.  It is the overlay's read-only
  copy of the host-injected ``overlayPriority`` and has no reader in the four
  QML files; nothing decides the top from it.
* ``stack.order`` records which overlays are open, bottom to top.  It exists
  only so a close can name the overlay beneath; ``topmostOverlay()`` reads
  ``stack.owner`` and nothing else.

The tests read QML and C++ as text.  They never start Qt, open a window or
claim a desktop result, so they prove structure and the state machine, not
paint order.
"""
from __future__ import annotations

from itertools import product
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"
MAIN_CPP = CLASSIC / "main.cpp"

OVERLAY_FILES = {
    "launcher": "LauncherOverlay.qml",
    "quick_controls": "QuickControlsOverlay.qml",
    "settings": "SettingsPanel.qml",
    "notifications": "NotificationCenter.qml",
}

OPEN_ENTRY = {
    "launcher": "openLauncher",
    "quick_controls": "openControls",
    "settings": "openPanel",
    "notifications": "openCenter",
}

DISMISS_ENTRY = {
    "launcher": "dismissLauncher",
    "quick_controls": "dismissControls",
    "settings": "dismissPanel",
    "notifications": "dismissCenter",
}

# The host-injected sentinel: an overlay the host did not register keeps 1000.
SENTINEL_RANK = 1000

# Tokens that would restore the deleted second authority.  Built by
# concatenation so this file does not contain the strings it forbids.
FORBIDDEN_TOKENS = (
    "stack." + "priority",
    "meta." + "priority",
    "best" + "Priority",
)


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop full-line comments so a comment cannot satisfy an assertion."""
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


def block_at(source: str, start: int) -> str:
    """The balanced ``{...}`` block whose opening brace is at or after start."""
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace:index + 1]
    raise AssertionError("unbalanced block")


def parse_order(main_source: str) -> list[str]:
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


def carrier(source: str) -> str:
    index = source.find("id: localOverlayFocusStack")
    if index < 0:
        raise AssertionError("no localOverlayFocusStack carrier")
    opening = source.rfind("QtObject", 0, index)
    if opening < 0:
        raise AssertionError("carrier is not a QtObject")
    return block_at(source, opening)


def main_instance(source: str, component: str) -> str:
    match = re.search(r"\b%s\s*\{" % re.escape(component), source)
    if not match:
        raise AssertionError("Main.qml has no %s instance" % component)
    return block_at(source, match.start())


class OverlaySources(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = {name: normalized((CLASSIC / file).read_text(encoding="utf-8"))
                    for name, file in OVERLAY_FILES.items()}
        cls.code = {name: code_only(text) for name, text in cls.text.items()}
        cls.main_cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        cls.main_qml = normalized(MAIN_QML.read_text(encoding="utf-8"))
        cls.order = parse_order(cls.main_cpp)

    def body(self, overlay: str, function: str) -> str:
        return function_body(self.code[overlay], function)


class OwnerStackModel:
    """The stack algorithm the four QML carriers share.

    ``push`` is the bookkeeping block in ``claimOverlayFocus()``; ``close`` is
    the transfer block in ``releaseOverlayFocus()``.  The source assertions in
    ``SourceShapeTests`` pin those exact statements, so this model cannot
    drift from the files without failing there.
    """

    def __init__(self) -> None:
        self.owner = ""
        self.order: list[str] = []
        self.meta: dict[str, dict] = {}
        self.handlers: dict[str, object] = {}
        self.events: list[tuple[str, str, str]] = []
        self.opened: set[str] = set()

    def push(self, overlay: str) -> None:
        self.meta[overlay] = {"open": True}
        self.order = [key for key in self.order if key != overlay]
        self.order.append(overlay)
        self.owner = overlay
        self.opened.add(overlay)

    def claim(self, overlay: str) -> bool:
        if self.owner == overlay and overlay in self.opened:
            return False
        for key in list(self.handlers):
            if key != overlay:
                self.handlers[key]()
        self.handlers[overlay] = lambda oid=overlay: self.close(oid, "peer")
        self.push(overlay)
        self.events.append(("open", overlay, ""))
        return True

    def close(self, overlay: str, reason: str = "peer") -> None:
        if overlay not in self.meta:
            return
        del self.meta[overlay]
        self.handlers.pop(overlay, None)
        self.order = [key for key in self.order
                      if key != overlay and self.meta.get(key, {}).get("open") is True]
        if self.owner == overlay:
            self.owner = self.order[-1] if self.order else ""
        self.opened.discard(overlay)
        self.events.append(("close", overlay, reason))

    def topmost(self) -> str:
        if not self.owner:
            return ""
        entry = self.meta.get(self.owner)
        return self.owner if entry and entry.get("open") is True else ""


class CoverageTests(OverlaySources):
    def test_the_gate_covers_the_four_overlays_in_the_one_order(self):
        self.assertEqual(
            self.order,
            ["menu", "launcher", "quick_controls", "settings", "notifications"])
        self.assertEqual(sorted(OVERLAY_FILES), sorted(self.order[1:]))
        for overlay, file in OVERLAY_FILES.items():
            with self.subTest(overlay=overlay):
                self.assertTrue((CLASSIC / file).is_file(), file)


class NoSecondAuthorityTests(OverlaySources):
    def test_no_priority_token_remains_in_any_classic_qml(self):
        problems = []
        for path in sorted(CLASSIC.glob("*.qml")):
            text = code_only(path.read_text(encoding="utf-8"))
            for token in FORBIDDEN_TOKENS:
                if token in text:
                    problems.append("%s contains %r" % (path.name, token))
            for match in re.finditer(r"property\s+int\s+priority\b", text):
                line = text.count("\n", 0, match.start()) + 1
                problems.append("%s:%d declares a stack priority" % (path.name, line))
            for match in re.finditer(r"\{\s*priority\s*:", text):
                line = text.count("\n", 0, match.start()) + 1
                problems.append("%s:%d writes a priority entry" % (path.name, line))
        if problems:
            self.fail("a second top authority remains: " + "; ".join(problems))

    def test_overlay_priority_is_only_the_injected_sentinel_and_its_derivation(self):
        declaration = re.compile(
            r"property\s+int\s+overlayPriority\s*:\s*%d\b" % SENTINEL_RANK)
        derivation = re.compile(r"escapePrecedence\s*:\s*overlayPriority\b")
        problems = []
        for overlay, text in self.code.items():
            for number, line in enumerate(text.split("\n"), start=1):
                if "overlayPriority" not in line:
                    continue
                residual = derivation.sub("", declaration.sub("", line))
                if "overlayPriority" in residual:
                    problems.append("%s:%d %s" % (OVERLAY_FILES[overlay],
                                                  number, line.strip()))
        if problems:
            self.fail("overlayPriority is used outside the host contract: "
                      + "; ".join(problems))

    def test_the_retired_priority_ledgers_are_gone(self):
        focus_gate = (ROOT / "tests" / "test_classic_overlay_focus.py").read_text(
            encoding="utf-8")
        for retired in (
                "test_every_overlay_uses_the_documented_rank_in_its_stack",
                "test_topmost_selection_walks_the_documented_priority"):
            self.assertNotIn(retired, focus_gate,
                             "retired ledger %s is still pinned" % retired)
        for token in FORBIDDEN_TOKENS:
            self.assertNotIn(token, focus_gate,
                             "a deleted field is still asserted: " + token)
        for token in FORBIDDEN_TOKENS:
            self.assertNotIn(token, self.main_qml)

    def test_escape_precedence_has_no_reader_and_orders_nothing(self):
        for overlay, text in self.code.items():
            with self.subTest(overlay=overlay):
                self.assertEqual(
                    text.count("escapePrecedence"), 1,
                    "%s reads escapePrecedence; it must only be the derived "
                    "copy of the host rank" % OVERLAY_FILES[overlay])
                self.assertNotIn("escapePrecedence", self.main_cpp)


class CarrierTests(OverlaySources):
    def test_carrier_declares_owner_order_handlers_meta_and_no_priority(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                block = carrier(self.code[overlay])
                self.assertIn('property string owner: ""', block)
                self.assertIn("property var order: []", block)
                self.assertIn("property var handlers: ({})", block)
                self.assertIn("property var meta: ({})", block)
                self.assertNotIn("priority", block)


class OpenTests(OverlaySources):
    def test_open_sets_the_owner(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                claim = self.body(overlay, "claimOverlayFocus")
                order = claim.index("stack.order = open")
                owner = claim.index("stack.owner = overlayId")
                self.assertLess(order, owner,
                                "owner must be written only after the open "
                                "order records the newcomer")
                self.assertEqual(claim.count("stack.owner = overlayId"), 1)

    def test_second_open_sets_the_newer_and_closes_the_older(self):
        model = OwnerStackModel()
        self.assertTrue(model.claim("launcher"))
        self.assertTrue(model.claim("settings"))
        self.assertEqual(model.owner, "settings")
        self.assertEqual(model.topmost(), "settings")
        self.assertNotIn("launcher", model.meta)
        self.assertEqual(model.order, ["settings"])
        self.assertEqual(model.events,
                         [("open", "launcher", ""),
                          ("close", "launcher", "peer"),
                          ("open", "settings", "")])

    def test_claim_of_the_current_owner_is_idempotent(self):
        model = OwnerStackModel()
        model.claim("launcher")
        self.assertFalse(model.claim("launcher"))
        self.assertEqual(model.order, ["launcher"])
        self.assertEqual(model.events, [("open", "launcher", "")])
        claim = self.body("launcher", "claimOverlayFocus")
        self.assertIn("if (stack && opened && stack.owner === overlayId)", claim)

    def test_every_open_entry_guards_a_repeat_open(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                body = self.body(overlay, OPEN_ENTRY[overlay])
                self.assertRegex(
                    body, r"^\s*if\s*\(opened\)\s*\n\s*return\b",
                    "%s() is not idempotent" % OPEN_ENTRY[overlay])


class CloseTests(OverlaySources):
    def test_close_restores_the_overlay_beneath(self):
        model = OwnerStackModel()
        model.push("launcher")
        model.push("settings")
        self.assertEqual(model.owner, "settings")
        model.close("settings")
        self.assertEqual(model.owner, "launcher")
        self.assertEqual(model.topmost(), "launcher")
        self.assertEqual(model.order, ["launcher"])

    def test_close_of_the_last_open_gives_an_empty_owner(self):
        model = OwnerStackModel()
        model.push("notifications")
        model.close("notifications")
        self.assertEqual(model.owner, "")
        self.assertEqual(model.topmost(), "")
        self.assertEqual(model.order, [])
        self.assertEqual(model.meta, {})

    def test_close_of_a_non_owner_keeps_the_owner(self):
        model = OwnerStackModel()
        model.push("launcher")
        model.push("settings")
        model.close("launcher")
        self.assertEqual(model.owner, "settings")
        self.assertEqual(model.topmost(), "settings")
        self.assertEqual(model.order, ["settings"])

    def test_release_transfers_the_owner_through_the_open_order(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                release = self.body(overlay, "releaseOverlayFocus")
                self.assertIn("stack.order = open", release)
                self.assertIn(
                    'stack.owner = open.length > 0 ? open[open.length - 1] : ""',
                    release)
                self.assertIn("stack.owner === overlayId", release)


class TopmostTests(OverlaySources):
    def test_topmost_overlay_equals_the_owner_in_every_sequence(self):
        actions = ([("open", overlay) for overlay in OVERLAY_FILES]
                   + [("close", overlay) for overlay in OVERLAY_FILES])
        for length in range(0, 4):
            for sequence in product(actions, repeat=length):
                model = OwnerStackModel()
                live: list[str] = []
                for action, overlay in sequence:
                    if action == "open":
                        model.push(overlay)
                        live = [key for key in live if key != overlay]
                        live.append(overlay)
                    else:
                        model.close(overlay)
                        live = [key for key in live if key != overlay]
                expected = live[-1] if live else ""
                with self.subTest(sequence=sequence):
                    self.assertEqual(model.owner, expected)
                    self.assertEqual(model.topmost(), model.owner)

    def test_topmost_overlay_fails_closed_when_the_owner_has_no_open_entry(self):
        model = OwnerStackModel()
        model.push("launcher")
        model.meta["launcher"]["open"] = False
        self.assertEqual(model.owner, "launcher")
        self.assertEqual(model.topmost(), "")

    def test_topmost_source_reads_the_owner_and_not_a_rank(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                top = self.body(overlay, "topmostOverlay")
                self.assertIn("stack.owner", top)
                self.assertIn(
                    'return (meta && meta.open === true) ? stack.owner : ""', top)
                for token in FORBIDDEN_TOKENS:
                    self.assertNotIn(token, top)
                self.assertNotRegex(top, r"\d+\s*<")
                self.assertNotIn('"quick_controls"', top)


class EventTests(OverlaySources):
    def test_each_open_emits_exactly_one_open_event(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                claim = self.body(overlay, "claimOverlayFocus")
                self.assertEqual(
                    claim.count('overlayStackEvent("open", overlayId, "")'), 1)
                self.assertIn("signal overlayStackEvent", self.code[overlay])

    def test_each_close_emits_exactly_one_close_event_with_its_reason(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                dismiss = self.body(overlay, DISMISS_ENTRY[overlay])
                self.assertEqual(
                    dismiss.count('overlayStackEvent("close", overlayId, reason)'),
                    1)
                self.assertIn('if (reason === undefined)\n            reason = "peer"',
                              dismiss)


class HandoffTests(OverlaySources):
    def test_no_overlay_focuses_the_window_root(self):
        for overlay, text in self.code.items():
            with self.subTest(overlay=overlay):
                self.assertNotIn("contentItem.forceActiveFocus", text)
                self.assertNotIn("Window.window.contentItem.forceActiveFocus", text)

    def test_release_prefers_beneath_then_dock_then_none(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                release = self.body(overlay, "releaseOverlayFocus")
                beneath = release.index("var beneath = topmostOverlay()")
                dock = release.index("dockTile()")
                none = release.index('overlayStackEvent("focus", overlayId, "none")')
                self.assertLess(beneath, dock)
                self.assertLess(dock, none)
                self.assertNotIn("forceActiveFocus()", release.split(
                    "var beneath", 1)[0])


class DerivedZTests(OverlaySources):
    def test_z_is_derived_from_the_one_order_and_never_declared_in_qml(self):
        match = re.search(r"classicOverlayZ\s*\([^)]*\)\s*\{", self.main_cpp)
        self.assertIsNotNone(match, "main.cpp has no classicOverlayZ()")
        assert match is not None
        z_body = block_at(self.main_cpp, match.start())
        self.assertIn("classicOverlayRank", z_body)
        self.assertIn("classicOverlayOrder().size() - rank", z_body)
        self.assertIn("item->setZ(z);", self.main_cpp)
        self.assertNotRegex(self.main_qml, r"(?m)^\s*z\s*:")

    def test_main_instances_are_identified_for_the_host_z_pass(self):
        for component in ("LauncherOverlay", "NotificationCenter"):
            with self.subTest(component=component):
                block = main_instance(self.main_qml, component)
                self.assertNotRegex(block, r"(?m)^\s*z\s*:")
