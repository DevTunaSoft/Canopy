"""C100: approved mode draws the host's icon for a catalogue row.

``#1103`` made both modes share ``artworkKey()``. It did not change the theme
branch: in approved mode -- the mode the product ships -- a theme name resolved
to a label with the reason ``approved mode draws shipped art only``. ``#1094``
routes 57 of the 58 catalogue rows recorded in the guest log through the theme
by their own ``Icon=`` value. Composed, those two facts meant the shipping mode
drew a label and no icon for almost every installed application.

The owner decision is that such a launcher is broken, and that the desktop's
icon theme is the host's art, not invented art. So approved mode now asks the
theme for a catalogue row the shipped packs have nothing for, and says in the
resolution record that the artwork is the host's and is deliberately not
digest-pinned. The reproducibility guarantee still holds everywhere it can:
everything the approved pack and the bundled SVGs supply stays pinned. The
dock's eight tiles are untouched -- ``DockTile.qml`` builds its URL itself and
never calls the resolver, and its bytes and the frozen dock block fingerprint
are pinned here.

The five rows, approved mode (``image://canopy-dock/`` prefix supplied):

============================  ========  ==========================  ======  ====================================
row                           kind      source                      name    reason
============================  ========  ==========================  ======  ====================================
shipped stem ``Settings``     bundled   ``image://canopy-dock/      ""      ``approved icon pack``
                                        settings``
alias ``System Settings``     bundled   ``image://canopy-dock/      ""      ``approved icon pack``
                                        settings``
theme name with the icon      theme     ""                          dolphin ``host icon theme, not digest-
``Dolphin``/``dolphin``                                                       pinned``
theme name the theme lacks    label     ""                          ""      ``theme has no such icon``
``Kate``/``kate``
absent ``Mystery App``        label     ""                          ""      ``no Icon= value``
============================  ========  ==========================  ======  ====================================

``themeHasIcon`` is the fourth ``resolve()`` argument: ``true`` when the host
theme provides the name, ``false`` when it does not, ``null``/omitted when the
caller cannot ask before drawing. The QML tile has no synchronous theme query,
so it passes nothing, and its ``IconImage`` loader decides at load time; a name
the theme does not provide stays ``Image.Null``, which collapses the icon slot
instead of drawing a wrong icon or a blank square.

``QtDecisionTests`` evaluates the real QML component through the Qt ``qml``
runtime (no window) and is skipped when that runtime is absent.
``NegativeControlTests`` puts ``approved mode draws shipped art only`` back and
proves the checks above reject it. No test here renders a pixel or loads a
theme; whether a particular guest theme contains a particular name is
``NOT_RUN`` and is never claimed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

try:  # unittest from the repository root
    from tests.test_c100_qrc_asset_references import CLASSIC, ROOT
except ModuleNotFoundError:  # ``python tests/test_c100_approved_catalogue_icons.py``
    from test_c100_qrc_asset_references import CLASSIC, ROOT  # type: ignore[no-redef]

RESOLVER = CLASSIC / "CatalogueIconResolver.qml"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"
DOCK_TILE = CLASSIC / "DockTile.qml"
MAIN = CLASSIC / "Main.qml"
MANIFEST = CLASSIC / "assets" / "approved" / "manifest.json"

APPROVED = "image://canopy-dock/"

# The frozen dock: same constants tests/test_classic_dock_frozen.py pins.
APPROVED_DOCK_FNV64 = 0x4ac162b6d0fd5d40
DOCK_TILE_GIT_BLOB_SHA1 = "07dbf4f447eb0a67f8df5e15948d40559539cc6e"
APPROVED_MANIFEST_GIT_BLOB_SHA1 = "b120dc891a614ddbc5ef863514424112c02efee6"

# (label, title, Icon= value or None, host theme's answer or None)
ROWS = [
    ("shipped stem", "Settings", None, None),
    ("alias", "System Settings", None, None),
    ("theme with an icon", "Dolphin", "dolphin", True),
    ("theme without the icon", "Kate", "kate", False),
    ("absent", "Mystery App", None, None),
]

# (kind, source, name, reason) for each row, in ROWS order.
EXPECTED = {
    "shipped stem": ("bundled", APPROVED + "settings", "",
                     "approved icon pack"),
    "alias": ("bundled", APPROVED + "settings", "", "approved icon pack"),
    "theme with an icon": ("theme", "", "dolphin",
                           "host icon theme, not digest-pinned"),
    "theme without the icon": ("label", "", "", "theme has no such icon"),
    "absent": ("label", "", "", "no Icon= value"),
}

# SHA-256 of the five-row projection above: one "\t"-joined
# ``label, kind, source, name, reason`` line per row, in ROWS order.
# The digest before this change (at 6ef2c9ec, where a theme name was refused
# in approved mode with "approved mode draws shipped art only") was
# d74d8e8c515fac0b937da83318ee9499081ea04189c92a74adfe4f14f70a394f --
# measured by running that commit's resolver through the same probe.
APPROVED_PROJECTION_SHA256 = (
    "4b1efa5385f1f18558ad572d81434b02a204282b374d4751f104cc32cb6eabc2")

# The approved theme branch as committed. NegativeControlTests replaces it
# with the pre-change refusal and requires the checks here to reject it.
APPROVED_THEME_BRANCH = """\
            if (approved) {
                return {
                    kind: themeKind,
                    source: "",
                    name: theme,
                    reason: approvedThemeReason
                }
            }"""

RESTORED_REFUSAL = """\
            if (approved) {
                return {
                    kind: labelKind,
                    source: "",
                    name: "",
                    reason: "approved mode draws shipped art only"
                }
            }"""

REFUSAL_REASON = "approved mode draws shipped art only"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def git_blob_sha1(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode()
                        + b"\0" + content).hexdigest()


def fnv1a64(content: bytes) -> int:
    digest = 0xcbf29ce484222325
    for byte in content:
        digest = ((digest ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return digest


def committed(relative: str) -> bytes:
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "show", "HEAD:" + relative])


def draws_a_host_icon(decision: tuple[str, str, str, str]) -> bool:
    """The approved-mode outcome this change exists to produce."""
    kind, source, name, reason = decision
    return (kind == "theme" and source == "" and name != ""
            and "not digest-pinned" in reason)


def restore_refusal(resolver_text: str) -> str:
    """The resolver with the pre-change approved refusal put back."""
    if resolver_text.count(APPROVED_THEME_BRANCH) != 1:
        raise AssertionError("could not locate the approved theme branch")
    return resolver_text.replace(APPROVED_THEME_BRANCH, RESTORED_REFUSAL, 1)


def projection_digest(rows: list[tuple[str, str, str, str, str]]) -> str:
    payload = "\n".join("\t".join(row) for row in rows)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _qml_runtime() -> str | None:
    for candidate in (os.environ.get("CANOPY_QML_RUNTIME"),
                      shutil.which("qml"), shutil.which("qml6"),
                      "C:/msys64/ucrt64/bin/qml.exe"):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def run_probe(qml_source: str, folder_prefix: str,
              workdir: Path | None = None) -> tuple[str, int]:
    """Run one QML harness offscreen and return (output, exit code)."""
    runtime = _qml_runtime()
    if not runtime:
        raise unittest.SkipTest("Qt qml runtime not available")
    folder = tempfile.TemporaryDirectory(prefix=folder_prefix)
    try:
        harness = Path(folder.name) / "probe.qml"
        harness.write_text(qml_source, encoding="utf-8")
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env.pop("DISPLAY", None)
        run = subprocess.run([runtime, str(harness)],
                             cwd=str(workdir or folder.name),
                             env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120,
                             check=False)
        return run.stdout.decode("utf-8", "replace"), run.returncode
    finally:
        folder.cleanup()


def approved_probe(resolver_path: Path) -> tuple[str, int]:
    """One offscreen run of a resolver over the five approved-mode rows."""
    calls = []
    for index, (_label, title, icon, available) in enumerate(ROWS):
        calls.append(
            "        var r = resolver.resolve(%s, %s, %s, %s)\n"
            "        console.log(\"PROBE\\t%d\\t\" + r.kind + \"\\t\" + r.source"
            " + \"\\t\" + r.name + \"\\t\" + r.reason)"
            % (json.dumps(title),
               "null" if icon is None else json.dumps(icon),
               json.dumps(APPROVED),
               "null" if available is None else
               ("true" if available else "false"),
               index))
    harness = """import QtQuick

Item {
    Component.onCompleted: {
        var component = Qt.createComponent(%s)
        if (component.status !== Component.Ready) {
            console.log("PROBE_ERROR " + component.errorString())
            Qt.quit()
            return
        }
        var resolver = component.createObject(null)
%s
        console.log("PROBE_DONE")
        Qt.quit()
    }
}
""" % (json.dumps(resolver_path.as_uri()), "\n".join(calls))
    return run_probe(harness, "canopy-approved-catalogue-")


def parse_probe(output: str) -> dict[int, tuple[str, str, str, str]]:
    results = {}
    for line in output.splitlines():
        marker = line.find("PROBE\t")
        if marker < 0:
            continue
        parts = line[marker + len("PROBE\t"):].split("\t")
        if len(parts) == 5:
            results[int(parts[0])] = tuple(parts[1:])
    return results


class SourceContractTests(unittest.TestCase):
    """The record says what it did, and the dock is not in the path."""

    def setUp(self) -> None:
        self.resolver = read(RESOLVER)

    def test_approved_theme_reason_is_declared_and_states_the_art_is_unpinned(self):
        reason = re.search(
            r'readonly\s+property\s+string\s+approvedThemeReason\s*:\s*"([^"]+)"',
            self.resolver)
        self.assertIsNotNone(reason)
        self.assertIn("not digest-pinned", reason.group(1))
        self.assertIn("reason: approvedThemeReason", self.resolver)

    def test_the_miss_has_its_own_declared_reason(self):
        reason = re.search(
            r'readonly\s+property\s+string\s+themeMissReason\s*:\s*"([^"]+)"',
            self.resolver)
        self.assertIsNotNone(reason)
        self.assertEqual(reason.group(1), "theme has no such icon")
        self.assertIn("reason: themeMissReason", self.resolver)

    def test_the_pinned_pack_reason_is_still_the_bundled_one(self):
        self.assertIn(
            'readonly property string approvedArtworkReason: "approved icon pack"',
            self.resolver)
        self.assertIn("reason: approvedArtworkReason", self.resolver)

    def test_the_old_blanket_refusal_is_gone_from_the_shipping_path(self):
        self.assertNotIn('"%s"' % REFUSAL_REASON, self.resolver)

    def test_resolver_states_that_the_dock_is_out_of_its_scope(self):
        self.assertIn("catalogue rows only", self.resolver)
        self.assertIn("DockTile.qml", self.resolver)

    def test_dock_tile_never_consults_the_catalogue_resolver(self):
        dock = read(DOCK_TILE)
        self.assertNotIn("catalogueIcons", dock)
        self.assertNotIn("CatalogueIconResolver", dock)
        self.assertNotIn('kind === "theme"', dock)
        # It still builds its shipped-pack URL itself.
        self.assertIn('"image://canopy-dock/" + iconName.toLowerCase()', dock)
        self.assertIn('"qrc:/Canopy/Classic/assets/icons/"', dock)

    def test_launcher_keeps_exactly_one_resolution_call(self):
        launcher = read(LAUNCHER)
        self.assertEqual(launcher.count("catalogueIcons.resolve("), 1)

    def test_theme_icon_is_drawn_by_the_existing_loader_not_a_new_provider(self):
        launcher = read(LAUNCHER)
        self.assertIn("IconImage", launcher)
        self.assertIn('name: appButton.iconResolution.kind === "theme"',
                      launcher)
        self.assertIn("visible: appButton.iconResolution.kind === \"theme\"",
                      launcher)

    def test_the_slot_collapses_instead_of_reserving_a_blank_square(self):
        launcher = read(LAUNCHER)
        self.assertIn("height: visible ? 54 : 0", launcher)
        self.assertIn("visible: bundledIconArt.artReady", launcher)


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class ApprovedDecisionTests(unittest.TestCase):
    """The five rows, decided by the real QML component in approved mode."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.output, cls.returncode = approved_probe(RESOLVER)
        cls.results = parse_probe(cls.output)

    def decision(self, label: str) -> tuple[str, str, str, str]:
        index = [row[0] for row in ROWS].index(label)
        return self.results[index]

    def test_every_row_ran_in_approved_mode(self):
        self.assertEqual(self.returncode, 0, self.output[-4000:])
        self.assertIn("PROBE_DONE", self.output)
        self.assertNotIn("PROBE_ERROR", self.output)
        self.assertEqual(len(self.results), len(ROWS))

    def test_shipped_stem_draws_the_pinned_approved_pack(self):
        self.assertEqual(self.decision("shipped stem"),
                         ("bundled", APPROVED + "settings", "",
                          "approved icon pack"))

    def test_alias_draws_the_same_approved_art_as_its_stem(self):
        self.assertEqual(self.decision("alias"), self.decision("shipped stem"))

    def test_alias_is_not_the_blank_tile_it_used_to_be(self):
        # The old approved branch asked the provider for "system settings".
        kind, source, _name, _reason = self.decision("alias")
        self.assertEqual(kind, "bundled")
        self.assertNotIn("system settings", source)
        self.assertTrue(source.startswith(APPROVED))

    def test_theme_with_an_icon_draws_the_host_icon(self):
        self.assertTrue(draws_a_host_icon(self.decision("theme with an icon")))

    def test_theme_hit_names_the_exact_icon_value(self):
        _kind, _source, name, _reason = self.decision("theme with an icon")
        self.assertEqual(name, "dolphin")

    def test_theme_hit_reason_says_the_art_is_not_digest_pinned(self):
        self.assertEqual(self.decision("theme with an icon")[3],
                         "host icon theme, not digest-pinned")

    def test_theme_without_the_icon_is_label_only(self):
        self.assertEqual(self.decision("theme without the icon"),
                         ("label", "", "", "theme has no such icon"))

    def test_theme_miss_draws_neither_a_wrong_icon_nor_a_url(self):
        kind, source, name, _reason = self.decision("theme without the icon")
        self.assertEqual(kind, "label")
        self.assertEqual(source, "")
        self.assertEqual(name, "")

    def test_absent_name_is_label_only(self):
        self.assertEqual(self.decision("absent"),
                         ("label", "", "", "no Icon= value"))

    def test_all_five_rows_are_the_stated_table(self):
        for label, *_rest in ROWS:
            with self.subTest(row=label):
                self.assertEqual(self.decision(label), EXPECTED[label])

    def test_bundled_theme_and_label_are_all_reachable(self):
        kinds = {self.decision(label)[0] for label, *_rest in ROWS}
        self.assertEqual(kinds, {"bundled", "theme", "label"})

    def test_reasons_distinguish_a_theme_miss_from_the_other_label_paths(self):
        miss = self.decision("theme without the icon")[3]
        absent = self.decision("absent")[3]
        self.assertNotEqual(miss, absent)
        self.assertNotEqual(miss, "approved icon pack")
        self.assertEqual(len({self.decision(label)[3] for label, *_ in ROWS}),
                         len(ROWS) - 1)  # stem and alias share one reason

    def test_only_bundled_rows_carry_an_artwork_url(self):
        for label, *_rest in ROWS:
            kind, source, _name, _reason = self.decision(label)
            with self.subTest(row=label):
                if kind == "bundled":
                    self.assertTrue(source.startswith(APPROVED))
                else:
                    self.assertEqual(source, "")

    def test_approved_projection_digest_is_pinned(self):
        rows = [(label, *self.decision(label)) for label, *_rest in ROWS]
        self.assertEqual(projection_digest(rows), APPROVED_PROJECTION_SHA256)
        self.assertNotEqual(
            APPROVED_PROJECTION_SHA256,
            "d74d8e8c515fac0b937da83318ee9499081ea04189c92a74adfe4f14f70a394f")


class DockIsStillShippedArtTests(unittest.TestCase):
    """The eight dock tiles keep the frozen pack, byte for byte."""

    def test_main_qml_dock_fingerprint_is_unchanged(self):
        source = read(MAIN)
        start = source.index("    Rectangle {\n        id: dock")
        self.assertTrue(source.endswith("\n}\n"))
        self.assertEqual(fnv1a64(source[start:-1].encode("ascii")),
                         APPROVED_DOCK_FNV64)

    def test_dock_tile_source_bytes_are_unchanged(self):
        self.assertEqual(git_blob_sha1(committed("prototype/classic/DockTile.qml")),
                         DOCK_TILE_GIT_BLOB_SHA1)

    def test_approved_manifest_bytes_are_unchanged(self):
        self.assertEqual(
            git_blob_sha1(committed("prototype/classic/assets/approved/manifest.json")),
            APPROVED_MANIFEST_GIT_BLOB_SHA1)

    def test_dock_provider_url_is_the_same_shipped_id_as_before(self):
        dock = read(DOCK_TILE)
        self.assertIn('canopyApprovedMode', dock)
        self.assertIn("+ iconName.toLowerCase()", dock)
        # No theme name, no resolver record, no fallback branch in the dock.
        self.assertNotIn("usableThemeName", dock)
        self.assertNotIn("themeFallback", dock)


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class ThemeMissDegradesToLabelTests(unittest.TestCase):
    """A theme that has no such icon draws nothing rather than a blank slot."""

    def test_an_unresolvable_theme_name_never_reaches_ready(self):
        harness = """import QtQuick
import QtQuick.Controls
import QtQuick.Controls.impl

Item {
    Component.onCompleted: {
        var image = Qt.createQmlObject(
            "import QtQuick; import QtQuick.Controls.impl; IconImage { }",
            this, "canopy-icon-miss")
        image.name = "canopy-definitely-not-a-theme-icon-20261204"
        console.log("STATUS\\t" + image.status + "\\t" + (image.status === Image.Ready))
        Qt.quit()
    }
}
"""
        output, returncode = run_probe(harness, "canopy-theme-miss-")
        self.assertEqual(returncode, 0, output[-4000:])
        line = [part for part in output.splitlines() if "STATUS\t" in part][0]
        status = line[line.find("STATUS\t") + len("STATUS\t"):].split("\t")
        self.assertEqual(status[0], "0")  # Image.Null
        self.assertEqual(status[1], "false")

    def test_label_only_hands_the_loader_no_name_at_all(self):
        launcher = read(LAUNCHER)
        self.assertIn(
            'name: appButton.iconResolution.kind === "theme"\n'
            '                                          ? appButton.iconResolution.name : ""',
            launcher)
        self.assertIn(
            "visible: appButton.iconResolution.kind === \"theme\"\n"
            "                                             && artReady",
            launcher)


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class NegativeControlTests(unittest.TestCase):
    """Put ``approved mode draws shipped art only`` back; the checks must fail."""

    def setUp(self) -> None:
        self.resolver = read(RESOLVER)

    def test_restoring_the_refusal_lands_on_the_theme_row(self):
        restored = restore_refusal(self.resolver)
        self.assertIn('"%s"' % REFUSAL_REASON, restored)
        self.assertNotIn("reason: approvedThemeReason", restored)

    def test_the_restored_refusal_fails_the_approved_theme_check(self):
        restored = restore_refusal(self.resolver)
        folder = tempfile.TemporaryDirectory(prefix="canopy-restored-refusal-")
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "CatalogueIconResolver.qml"
        path.write_text(restored, encoding="utf-8")
        output, returncode = approved_probe(path)
        self.assertEqual(returncode, 0, output[-4000:])
        results = parse_probe(output)
        index = [row[0] for row in ROWS].index("theme with an icon")
        restored_decision = results[index]
        self.assertEqual(restored_decision,
                         ("label", "", "", REFUSAL_REASON))
        self.assertFalse(draws_a_host_icon(restored_decision))
        self.assertTrue(draws_a_host_icon(self.decision_for(RESOLVER)))

    def decision_for(self, resolver_path: Path) -> tuple[str, str, str, str]:
        output, returncode = approved_probe(resolver_path)
        self.assertEqual(returncode, 0, output[-4000:])
        index = [row[0] for row in ROWS].index("theme with an icon")
        return parse_probe(output)[index]


if __name__ == "__main__":
    unittest.main()
