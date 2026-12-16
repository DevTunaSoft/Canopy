"""CDX-IMPL-ART07: native dock pin-model wiring, executed at the exact head.

The compiled dock cannot be launched here (no VM, no visual claim). This module
therefore proves two things without pretending to run Qt:

* source contracts: Main.qml keeps the owner-frozen dock block and the approved
  eight-candidate list byte-identical, and its composition is now derived from
  a bridge-fed pin list with a hard cap, duplicate refusal, a usable ``+N``
  overflow tile and a bounded keyboard index helper;
* execution: the *actual* composer function text is extracted from Main.qml and
  run in Node for the full 0/4/8/12/16/24/32/64 ladder, overflow, cap, duplicate
  and keyboard cases. Nothing here is a re-implementation of the production
  logic -- the JS under test is the bytes shipped in Main.qml.

A host without the pin bridge yields the approved composition, so this change is
behaviour-preserving at the base head; a host with a published pin list drives
the same frozen dock Repeater from that list.
"""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
    from tests.test_classic_dock_frozen import APPROVED_DOCK_FNV64, fnv1a64
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded
    from test_classic_dock_frozen import APPROVED_DOCK_FNV64, fnv1a64

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "Main.qml"
BEGIN = "    // dock-pin-composer:begin"
END = "    // dock-pin-composer:end"
MAX_PINS = 64
NODE_TIMEOUT = 15

COUNTS = (0, 4, 8, 12, 16, 24, 32, 64)


def qml() -> str:
    return MAIN.read_bytes().decode("utf-8").replace("\r\n", "\n")


def frozen_block(source: str) -> str:
    start = source.index("    Rectangle {\n        id: dock")
    return source[start:-1]


def composer_js(source: str) -> str:
    """The shipped function text, with only the begin-marker line removed."""
    start = source.index(BEGIN)
    end = source.index(END, start)
    body = source[start:end]
    return body[body.index("\n") + 1:]


def run_composer(source: str, cases: list[dict]) -> list[dict]:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is required to execute the shipped QML composer")
    harness = (
        composer_js(source)
        + "\nvar cases = " + json.dumps(cases) + ";\n"
        + "var out = cases.map(function (c) {\n"
        + "  return {\n"
        + "    composed: dockComposeTiles(c.ids, c.fallback, c.maxPins,\n"
        + "                               c.viewWidth, c.minTileWidth, c.spacing),\n"
        + "    indices: c.indices.map(function (i) { return dockNextPinIndex(i, c.count); })\n"
        + "  };\n"
        + "});\n"
        + "console.log(JSON.stringify(out));\n"
    )
    result = run_bounded([node, "-"], NODE_TIMEOUT, input=harness)
    if result.returncode != 0:
        raise AssertionError("node composer failed: %s %s" % (
            result.returncode, result.stderr[-1200:]))
    return json.loads(result.stdout.strip())


def case(**overrides):
    base = dict(ids=[], fallback=[], maxPins=MAX_PINS, viewWidth=8000,
                minTileWidth=56, spacing=8, count=0,
                indices=[-1, 0, 1, 7, 8, 9, -9])
    base.update(overrides)
    return base


class NativePinSourceContracts(unittest.TestCase):
    """The frozen surfaces did not move and the wiring is the required shape."""

    def test_frozen_dock_block_and_candidate_lists_are_unchanged(self):
        source = qml()
        self.assertTrue(source.endswith("\n}\n"))
        self.assertEqual(fnv1a64(frozen_block(source).encode("ascii")),
                         APPROVED_DOCK_FNV64)
        for name, expected in (("approvedDockCandidates", 8),
                               ("previewDockCandidates", 6)):
            with self.subTest(name=name):
                marker = "readonly property var %s: [" % name
                start = source.index(marker)
                block = source[start:source.index("\n    ]", start)]
                self.assertEqual(block.count("{ title:"), expected)

    def test_composition_is_pin_driven_with_approved_fallback(self):
        source = qml()
        self.assertIn("readonly property int dockMaxPins: 64", source)
        self.assertIn("canopyDockPopulation.pinnedIds", source)
        self.assertIn('typeof canopyDockPopulation !== "undefined"', source)
        self.assertIn("readonly property var approvedDockTiles: dockPinnedIds.length > 0",
                      source)
        self.assertIn("? dockComposeTiles(dockPinnedIds, [], dockMaxPins,", source)
        self.assertIn(": offeredDockTiles(approvedDockCandidates)", source)
        # The frozen Repeater still consumes the same composition property.
        self.assertIn("? root.approvedDockTiles\n                    : root.previewDockTiles",
                      frozen_block(source))

    def test_cap_dedupe_overflow_and_keyboard_are_declared(self):
        source = qml()
        composer = composer_js(source)
        for needle in ("seen[id]", "out.length < maxPins", "fallback.slice(0)",
                       "Math.max(1, cap - 1)", "overflow: true",
                       "if (count <= 0) return -1", "index % count"):
            with self.subTest(needle=needle):
                self.assertIn(needle, composer)


class NativePinComposerExecution(unittest.TestCase):
    """Run the shipped JS for the required pin-count ladder and overflow."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node is required to execute the shipped QML composer")
        cls.source = qml()

    def test_pin_count_ladder_without_overflow(self):
        ids = ["pin-%03d" % i for i in range(64)]
        cases = [case(ids=ids[:n], count=n) for n in COUNTS]
        out = run_composer(self.source, cases)
        self.assertEqual(len(out), len(COUNTS))
        for n, record in zip(COUNTS, out):
            with self.subTest(pins=n):
                composed = record["composed"]
                self.assertEqual(len(composed), n)
                self.assertEqual([t["title"] for t in composed], ids[:n])
                self.assertEqual(len(set(t["title"] for t in composed)), n)
                self.assertFalse(any(t.get("overflow") for t in composed))

    def test_overflow_keeps_the_row_usable_and_bounded(self):
        ids = ["pin-%03d" % i for i in range(64)]
        # 1000px view -> capacity floor((1000-32)/(56+8)) == 15 tiles.
        out = run_composer(self.source, [case(ids=ids, count=64, viewWidth=1000)])
        composed = out[0]["composed"]
        self.assertEqual(len(composed), 15)
        self.assertTrue(composed[-1]["overflow"])
        self.assertEqual(composed[-1]["title"], "+50")
        self.assertEqual([t["title"] for t in composed[:-1]], ids[:14])
        self.assertEqual(len(set(t["title"] for t in composed)), 15)

    def test_cap_duplicates_and_invalid_ids(self):
        ids = ["pin-%03d" % i for i in range(70)]
        out = run_composer(self.source, [
            case(ids=ids, count=70),                       # hard 64 cap
            case(ids=ids[:8] + ids[:8], count=16),         # duplicates refused
            case(ids=["", 42, None, "app", "app"], count=5),
        ])
        self.assertEqual(len(out[0]["composed"]), 64)
        self.assertEqual(len(set(t["title"] for t in out[0]["composed"])), 64)
        self.assertEqual([t["title"] for t in out[1]["composed"]], ids[:8])
        self.assertEqual([t["title"] for t in out[2]["composed"]], ["app"])

    def test_keyboard_index_is_bounded_and_wraps(self):
        cases = [case(count=n) for n in COUNTS]
        out = run_composer(self.source, cases)
        for n, record in zip(COUNTS, out):
            with self.subTest(pins=n):
                indices = record["indices"]
                self.assertEqual(len(indices), 7)
                if n == 0:
                    self.assertEqual(indices, [-1] * 7)
                    continue
                self.assertTrue(all(0 <= i < n for i in indices))
                self.assertEqual((indices[0], indices[2], indices[3],
                                  indices[4], indices[5], indices[6]),
                                 (n - 1, 1, 7 % n, 8 % n, 9 % n, (-9) % n))


if __name__ == "__main__":
    unittest.main()
