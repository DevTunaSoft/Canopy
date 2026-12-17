"""CDX-FIX-PINS-01: host-side read-only publication of the approved pin IDs.

The compiled Classic host registers ``canopyDockPopulation`` with only
``offered()``/``withheldSentence()``, so the merged QML pin composer receives an
empty pin list at runtime. This module guards the host-side publication shim:
it must republish *only* the already-approved eight dock IDs, in the same order
as the frozen QML candidate list and the host's own approved-label contract,
and it must publish them read-only onto the population object the host already
registers. No pin value, digest, QML, pin table or ``main.cpp`` is changed here.

The composer execution below runs the *shipped* Main.qml JS with the exact IDs
the shim publishes. It is host-side synthetic evidence (SYNTHETIC/CI-SCOPED):
no VM, no compiled host launch, no pixel capture and no final visual claim.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.test_c100_dock_native_pin_model import case, qml, run_composer

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
SHIM = CLASSIC / "HostPinnedIdsPublication.h"
MAIN = CLASSIC / "main.cpp"


def function_body(text: str, signature: str) -> str:
    """The literal body of one C++ function, braces balanced."""
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[brace + 1:index]
    raise AssertionError("unbalanced braces in " + signature)


def cpp_ids(body: str) -> list[str]:
    return re.findall(r'QStringLiteral\("([^"]+)"\)', body)


class HostPinnedIdsPublication(unittest.TestCase):
    def test_publication_reuses_existing_approved_ids_and_is_read_only(self):
        shim = SHIM.read_bytes().decode("utf-8").replace("\r\n", "\n")
        main = MAIN.read_bytes().decode("utf-8").replace("\r\n", "\n")
        source = qml()

        # The shim's IDs are the existing approved IDs, not a new pin table.
        published = cpp_ids(function_body(
            shim, "inline QStringList approvedPinnedIds()"))
        host_approved = cpp_ids(function_body(
            main, "static QStringList approvedDockLabels()"))
        candidates_block = source[
            source.index("readonly property var approvedDockCandidates"):
            source.index("\n    ]", source.index(
                "readonly property var approvedDockCandidates"))]
        qml_approved = re.findall(
            r'\{ title: "([^"]+)" \}', candidates_block)
        with self.subTest(contract="approved IDs unchanged and ordered"):
            self.assertEqual(published, host_approved)
            self.assertEqual(published, qml_approved)
            self.assertEqual(len(published), 8)
            self.assertEqual(len(set(published)), len(published))

        # Publication targets the bridge QML already reads, in one read-only
        # snapshot; no invokable setter, file write, timer or poll is added.
        with self.subTest(contract="read-only publication path"):
            self.assertIn('QStringLiteral("canopyDockPopulation")', shim)
            self.assertIn('"pinnedIds"', shim)
            self.assertIn('setProperty("pinnedIds", QVariant::fromValue(ids))', shim)
            self.assertIn('canopyDockPopulation.pinnedIds', source)
            for forbidden in ("setPinnedIds", "Q_INVOKABLE", "QFile",
                              "QSaveFile", "QTimer", "QProcess", "poll("):
                self.assertNotIn(forbidden, shim)

        filter_body = function_body(shim, "inline QStringList publishedPinnedIds()")
        with self.subTest(contract="bounded and duplicate-free"):
            self.assertIn("kMaxPublishedPins = 64", shim)
            self.assertIn("out.contains(id)", filter_body)
            self.assertIn("out.size() >= kMaxPublishedPins", filter_body)

        # The published list, fed to the shipped composer, yields exactly the
        # approved composition: eight tiles, no clipping and no overflow.
        with self.subTest(contract="published IDs drive the shipped composer"):
            out = run_composer(source, [
                case(ids=published, count=len(published), viewWidth=8000)])
            composed = out[0]["composed"]
            self.assertEqual([tile["title"] for tile in composed], published)
            self.assertFalse(any(tile.get("overflow") for tile in composed))


if __name__ == "__main__":
    unittest.main()
