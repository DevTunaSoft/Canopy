"""``stack.owner`` is the only answer to "which overlay is on top".

The four Classic overlays share one carrier object (``localOverlayFocusStack``)
and one arbitration rule: a claim closes the peers, then writes its own
``meta`` entry and its own name into ``stack.owner``. Before this gate, two
different readers answered "who is on top":

* ``claimOverlayFocus()`` wrote ``stack.owner``;
* ``topmostOverlay()`` ignored it and scanned ``meta`` for the lowest
  ``priority``, and the launcher and the notification centre additionally
  forced quick controls to the literal rank 3 whenever it was visible.

The scan and the owner agree only while exactly one overlay is open, which
peer-close usually makes true -- so the defect is not a user-visible wrong
close today, it is a second authority that is allowed to disagree, plus a
write-only ``stack.priority`` field with two different reset sentinels (99 and
1000). ``test_topmost_equals_owner_over_every_sequence`` holds the two
together now; the source assertions stop the rank scan from coming back.

What this gate does NOT prove: it reads QML and C++ as text and runs a Python
model of the state machine. It never starts Qt, paints a frame or claims a
guest result. The operator-facing proof is the ``CLASSIC_OVERLAY_EVENT`` lines
in a real run; this file is the contract that keeps the sources matching it.

Paint order is untouched here: ``classicOverlayOrder()`` in main.cpp still
derives ``z`` and the host still applies it by ``objectName``.
"""
from __future__ import annotations

from itertools import permutations
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = CLASSIC / "main.cpp"

OVERLAY_FILES = {
    "launcher": "LauncherOverlay.qml",
    "quick_controls": "QuickControlsOverlay.qml",
    "settings": "SettingsPanel.qml",
    "notifications": "NotificationCenter.qml",
}

# Tokens that would restore the deleted second authority.  Built by
# concatenation so this file does not contain the strings it forbids.
FORBIDDEN_TOKENS = (
    "stack." + "priority",
    "meta." + "priority",
    "best" + "Priority",
    "{ priority:",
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


def carrier(source: str) -> str:
    """The one shared stack object every overlay discovers by objectName."""
    index = source.find("id: localOverlayFocusStack")
    if index < 0:
        raise AssertionError("no localOverlayFocusStack carrier")
    opening = source.rfind("QtObject", 0, index)
    if opening < 0:
        raise AssertionError("carrier is not a QtObject")
    return block_at(source, opening)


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


class OverlaySources(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = {name: normalized((CLASSIC / file).read_text(encoding="utf-8"))
                    for name, file in OVERLAY_FILES.items()}
        cls.code = {name: code_only(text) for name, text in cls.text.items()}
        cls.main_cpp = normalized(MAIN_CPP.read_text(encoding="utf-8"))
        cls.order = parse_order(cls.main_cpp)

    def body(self, overlay: str, function: str) -> str:
        return function_body(self.code[overlay], function)


class OwnerStackModel:
    """The stack algorithm the four carriers share, as a state machine.

    ``claim`` is the peer loop plus the owner write; ``close`` is the release
    block.  The source assertions below pin those statements, so the model
    cannot drift from the files without failing there first.
    """

    def __init__(self) -> None:
        self.owner = ""
        self.meta: dict[str, dict] = {}
        self.handlers: dict[str, object] = {}
        self.opened: set[str] = set()
        self.events: list[tuple[str, str, str]] = []

    def claim(self, overlay: str) -> None:
        for key in list(self.handlers):
            if key != overlay:
                self.handlers[key]()
        self.handlers[overlay] = lambda oid=overlay: self.close(oid, "peer")
        self.meta[overlay] = {"open": True}
        self.owner = overlay
        self.opened.add(overlay)
        self.events.append(("open", overlay, ""))

    def close(self, overlay: str, reason: str = "peer") -> None:
        if overlay not in self.meta:
            return
        del self.meta[overlay]
        self.handlers.pop(overlay, None)
        if self.owner == overlay:
            self.owner = ""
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
        for overlay, filename in OVERLAY_FILES.items():
            with self.subTest(overlay=overlay):
                self.assertTrue((CLASSIC / filename).is_file(), filename)

    def test_paint_order_still_comes_from_the_one_order_in_main_cpp(self):
        match = re.search(r"static int classicOverlayZ\([^)]*\)\s*\{",
                          self.main_cpp)
        self.assertIsNotNone(match, "main.cpp has no classicOverlayZ()")
        assert match is not None
        z_body = block_at(self.main_cpp, match.start())
        self.assertIn("classicOverlayRank", z_body)
        self.assertIn("classicOverlayOrder().size() - rank", z_body)
        self.assertIn("item->setZ(z);", self.main_cpp)


class CarrierTests(OverlaySources):
    def test_carrier_declares_owner_handlers_and_meta_and_no_priority(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                block = carrier(self.code[overlay])
                self.assertIn('property string owner: ""', block)
                self.assertIn("property var handlers: ({})", block)
                self.assertIn("property var meta: ({})", block)
                self.assertNotIn("priority", block,
                                 "the write-only rank field is back: " + overlay)

    def test_no_overlay_carries_a_rank_token_any_more(self):
        for overlay, code in self.code.items():
            with self.subTest(overlay=overlay):
                for token in FORBIDDEN_TOKENS:
                    self.assertNotIn(
                        token, code,
                        "%s still carries %r" % (OVERLAY_FILES[overlay], token))

    def test_the_meta_entry_records_openness_only(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                claim = self.body(overlay, "claimOverlayFocus")
                self.assertIn("stack.meta[overlayId] = { open: true }", claim)


class ClaimTests(OverlaySources):
    def test_open_sets_the_owner_after_the_peer_close_loop(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                claim = self.body(overlay, "claimOverlayFocus")
                self.assertEqual(claim.count("stack.owner = overlayId"), 1)
                self.assertLess(claim.index("stack.handlers[keys[i]]()"),
                                claim.index("stack.owner = overlayId"),
                                "the owner is written before the peers close")

    def test_claim_deletes_its_own_entry_before_writing_it(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                claim = self.body(overlay, "claimOverlayFocus")
                self.assertLess(claim.index("delete stack.meta[overlayId]"),
                                claim.index("stack.meta[overlayId] ="))

    def test_second_open_makes_the_newer_owner_and_closes_the_older(self):
        for first, second in permutations(OVERLAY_FILES, 2):
            with self.subTest(first=first, second=second):
                model = OwnerStackModel()
                model.claim(first)
                model.claim(second)
                self.assertEqual(model.owner, second)
                self.assertEqual(model.topmost(), second)
                self.assertEqual(set(model.meta), {second})
                self.assertNotIn(first, model.opened)
                self.assertIn(("close", first, "peer"), model.events)


class ReleaseTests(OverlaySources):
    def test_close_clears_the_owner_only_when_it_owned_it(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                release = self.body(overlay, "releaseOverlayFocus")
                self.assertIn("if (stack.owner === overlayId)", release)
                self.assertIn('stack.owner = ""', release)

    def test_release_writes_no_rank(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                release = self.body(overlay, "releaseOverlayFocus")
                for token in FORBIDDEN_TOKENS:
                    self.assertNotIn(token, release)

    def test_close_of_the_last_open_leaves_no_owner(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                model = OwnerStackModel()
                model.claim(overlay)
                model.close(overlay, "topmost")
                self.assertEqual(model.owner, "")
                self.assertEqual(model.meta, {})
                self.assertEqual(model.topmost(), "")

    def test_close_of_a_non_owner_keeps_the_owner(self):
        model = OwnerStackModel()
        model.claim("launcher")
        model.claim("settings")
        # A peer close of a panel that is not the owner cannot clear it.
        model.meta["launcher"] = {"open": True}
        model.close("launcher", "peer")
        self.assertEqual(model.owner, "settings")
        self.assertEqual(model.topmost(), "settings")


class TopmostTests(OverlaySources):
    def test_topmost_source_reads_the_owner_and_not_a_rank(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                top = self.body(overlay, "topmostOverlay")
                self.assertIn("stack.owner", top)
                self.assertIn("stack.meta[stack.owner]", top)
                self.assertIn('stack.owner : ""', top)
                for token in FORBIDDEN_TOKENS:
                    self.assertNotIn(token, top)
                self.assertNotRegex(top, r"\d+\s*<")
                self.assertNotIn('"quick_controls"', top,
                                 "a hardcoded overlay id is a second order")

    def test_the_four_topmost_functions_are_the_same_algorithm(self):
        bodies = {overlay: re.sub(r"\s+", " ",
                                  self.body(overlay, "topmostOverlay").strip())
                  for overlay in OVERLAY_FILES}
        self.assertEqual(len(set(bodies.values())), 1,
                         "the overlays disagree about the top: %r" % bodies)

    def test_topmost_equals_owner_over_every_sequence(self):
        ids = list(OVERLAY_FILES)
        for sequence in permutations(ids, 3):
            for mask in range(2 ** 3):
                with self.subTest(sequence=sequence, mask=mask):
                    model = OwnerStackModel()
                    for index, overlay in enumerate(sequence):
                        if mask & (1 << index):
                            model.close(overlay, "peer")
                        else:
                            model.claim(overlay)
                        self.assertEqual(model.topmost(), model.owner)
                    self.assertLessEqual(len(model.meta), 1,
                                         "peer-close left two open entries")

    def test_topmost_fails_closed_when_the_owner_has_no_open_entry(self):
        for overlay in OVERLAY_FILES:
            with self.subTest(overlay=overlay):
                model = OwnerStackModel()
                model.owner = overlay
                self.assertEqual(model.topmost(), "")
                model.meta[overlay] = {"open": False}
                self.assertEqual(model.topmost(), "")

    def test_escape_precedence_has_no_reader(self):
        for overlay, code in self.code.items():
            with self.subTest(overlay=overlay):
                self.assertEqual(
                    len(re.findall(r"escapePrecedence", code)), 1,
                    "escapePrecedence is read again in "
                    + OVERLAY_FILES[overlay])
                for function in ("topmostOverlay", "closeTopmostOverlay",
                                 "releaseOverlayFocus", "claimOverlayFocus"):
                    self.assertNotIn("escapePrecedence",
                                     self.body(overlay, function))


if __name__ == "__main__":
    unittest.main()
