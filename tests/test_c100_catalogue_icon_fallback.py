"""C100: the launcher catalogue icon falls back to something real.

``#1085`` bounded the launcher's tile URL to the six bundled SVGs, but the
catalogue is the host's installed-application list: every other row returned
``""`` and drew no artwork. One guest run logged 58 distinct failing
``qrc:/Canopy/Classic/assets/icons/<title>.svg`` URLs, so every installed
application outside the six drew a blank tile.

The resolution chain is stated in ``prototype/classic/CatalogueIconResolver.qml``
and implemented once:

1. ``bundled`` -- the row names one of the six SVGs the pack ships. Only this
   branch may build a qrc URL.
2. ``theme``   -- otherwise the row's own ``Icon=`` value is a safe freedesktop
   icon name and is looked up in the desktop icon theme by name.
3. ``label``   -- neither resolves: the tile shows its label only, with no
   broken-image placeholder, empty icon square or changed accessible name.

Static tests pin the source contract. ``QtDecisionTests`` runs the real QML
component through the Qt ``qml`` runtime and checks the decision for every
branch; it is skipped when that runtime is absent. No test here renders a
pixel, loads a theme or touches a desktop: whether the guest's installed theme
actually contains a given name is ``NOT_RUN`` and is never claimed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

try:  # unittest from the repository root
    from tests.test_c100_qrc_asset_references import (
        CLASSIC,
        ROOT,
        load_bundle,
        references_in,
    )
except ModuleNotFoundError:  # ``python tests/test_c100_catalogue_icon_fallback.py``
    from test_c100_qrc_asset_references import (  # type: ignore[no-redef]
        CLASSIC,
        ROOT,
        load_bundle,
        references_in,
    )

RESOLVER = CLASSIC / "CatalogueIconResolver.qml"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"
CMAKE = CLASSIC / "CMakeLists.txt"
EVIDENCE = ROOT / "docs" / "evidence" / "accept-20261204" / "trunk-run-c470bccf.log"

BUNDLED = ("browser", "files", "photos", "settings", "terminal", "trash")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def guest_titles() -> list[str]:
    """Distinct titles from the 58 failing URLs in the recorded guest log."""
    text = read(EVIDENCE)
    prefix = "qrc:/Canopy/Classic/assets/icons/"
    titles = []
    for line in text.splitlines():
        start = line.find(prefix)
        if start < 0:
            continue
        url = line[start + len(prefix):]
        if not url.endswith(".svg"):
            continue
        title = url[:-len(".svg")]
        if title not in titles:
            titles.append(title)
    return titles


def bundled_title(title: str) -> str:
    """The bundled stem a guest title names, or "" (log classification only)."""
    key = title.lower()
    if key == "system settings":
        key = "settings"
    return key if key in BUNDLED else ""


class SourceContractTests(unittest.TestCase):
    """The checked-in QML: one chain, one qrc builder, one theme lookup."""

    def setUp(self) -> None:
        self.resolver = read(RESOLVER)
        self.launcher = read(LAUNCHER)
        self.bundle = load_bundle(CLASSIC)

    def test_resolver_is_part_of_the_compiled_qml_module(self):
        self.assertIn("CatalogueIconResolver.qml", read(CMAKE))

    def test_stated_order_is_bundled_then_theme_then_label(self):
        body = self.resolver.split("function resolve(", 1)[1]
        ordered = ["bundledIconUrl(", "themeFallback", "no Icon= value"]
        positions = [body.index(marker) for marker in ordered]
        self.assertEqual(positions, sorted(positions))

    def test_bundled_names_are_exactly_the_six_shipped_files(self):
        listed = self.resolver.split("bundledIconNames: [", 1)[1].split("]", 1)[0]
        names = [part.strip().strip('"') for part in listed.split(",")]
        self.assertEqual(tuple(n for n in names if n), BUNDLED)
        for name in BUNDLED:
            self.assertTrue(self.bundle.contains(
                "qrc:/Canopy/Classic/assets/icons/" + name + ".svg"), name)

    def test_alias_only_reuses_a_bundled_name(self):
        self.assertIn('"system settings": "settings"', self.resolver)
        self.assertIn('"settings"', self.resolver)

    def test_qrc_url_is_built_once_inside_the_guarded_builder(self):
        references = references_in(self.resolver, "CatalogueIconResolver.qml")
        qrc = [r for r in references if r.indirect]
        self.assertEqual(len(qrc), 1)
        self.assertEqual(qrc[0].prefix,
                         "qrc:/Canopy/Classic/assets/icons/")
        builder = self.resolver.split("function bundledIconUrl", 1)[1]
        builder = builder.split("function ", 1)[0]
        self.assertIn("bundledIconNames.indexOf(key) < 0", builder)
        self.assertIn('return ""', builder)

    def test_launcher_no_longer_builds_a_qrc_url(self):
        self.assertNotIn("qrc:/Canopy/Classic/assets/icons/", self.launcher)
        self.assertIn("catalogueIcons.resolve(", self.launcher)
        self.assertIn("modelData.title, modelData.icon,", self.launcher)
        self.assertIn("launcher.approvedMode ? approvedArtworkSource : \"\"",
                      self.launcher)

    def test_theme_name_is_the_entry_icon_value_not_the_title(self):
        self.assertIn("function usableThemeName(iconName)", self.resolver)
        self.assertIn("iconNamePattern.test(iconName)", self.resolver)
        self.assertIn("name: theme,", self.resolver)
        self.assertNotIn("iconName.toLowerCase()", self.resolver)

    def test_icon_name_grammar_refuses_paths_and_separators(self):
        # Same PART grammar as canopy_features/launcher/icon_theme_resolution.py.
        self.assertIn(
            "iconNamePattern: /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/",
            self.resolver)
        for shape in ("absolute path", "drive-qualified", "backslash"):
            self.assertIn(shape, self.resolver)
        self.assertIn("maxIconNameChars: 128", self.resolver)

    def test_recorded_fallback_is_declared_and_used(self):
        self.assertIn(
            'readonly property string themeFallback: "desktop icon theme"',
            self.resolver)
        self.assertIn("reason: themeFallback", self.resolver)


class TileContractTests(unittest.TestCase):
    """The tile degrades to a label, never to a broken or blank square."""

    def setUp(self) -> None:
        self.launcher = read(LAUNCHER)

    def test_bundled_and_themed_images_are_both_gated_on_ready(self):
        self.assertIn("visible: resolution.kind === \"bundled\"\n"
                      "                                             && artReady",
                      self.launcher)
        self.assertIn("visible: appButton.iconResolution.kind === \"theme\"\n"
                      "                                             && artReady",
                      self.launcher)

    def test_readiness_is_assigned_after_a_synchronous_load(self):
        # A qrc/provider image can reach Ready during construction, before a
        # `status === Image.Ready` binding has connected. Both images assign
        # readiness explicitly so visibility cannot miss that first change.
        self.assertEqual(
            self.launcher.count(
                "Component.onCompleted: artReady = status === Image.Ready"), 2)
        self.assertEqual(
            self.launcher.count(
                "onStatusChanged: artReady = status === Image.Ready"), 2)

    def test_icon_slot_collapses_when_no_image_is_ready(self):
        self.assertIn("id: iconSlot", self.launcher)
        self.assertIn("height: visible ? 54 : 0", self.launcher)
        self.assertIn("visible: bundledIconArt.artReady\n"
                      "                                         || themeIconArt.artReady",
                      self.launcher)
        self.assertIn("IconImage", self.launcher)

    def test_label_is_unconditional_and_still_the_title(self):
        self.assertIn('text: appButton.modelData.title', self.launcher)
        label = self.launcher.split("Label {\n", 1)[1]
        self.assertNotIn("visible:", label.split("}", 1)[0])

    def test_accessible_name_does_not_depend_on_the_icon(self):
        self.assertIn('Accessible.name: "Select " + modelData.title',
                      self.launcher)
        self.assertNotIn('Accessible.name: appButton.iconResolution', self.launcher)

    def test_approved_catalogue_artwork_is_unchanged(self):
        # The approved pack is still served from the same two pinned provider
        # prefixes, chosen by framingReviewMode. The id is now the artwork key
        # the resolver and the legacy path share, so a row the pack does not
        # ship can no longer be requested by its title.
        self.assertIn('"image://canopy-dock/"', self.launcher)
        self.assertIn('"image://canopy-launcher-review/"', self.launcher)
        self.assertIn("approvedArtworkSource + key", read(RESOLVER))

    def test_no_new_image_provider_is_registered(self):
        # The theme branch uses Qt Quick Controls' existing icon loader; no
        # "icon" provider and no extra stack is added to the host.
        self.assertNotIn('QStringLiteral("icon")', read(CLASSIC / "main.cpp"))


class GuestLogTests(unittest.TestCase):
    """The recorded failure set, classified honestly and offline."""

    def test_log_contains_58_distinct_failing_urls(self):
        self.assertEqual(len(guest_titles()), 58)

    def test_one_title_maps_to_a_bundled_alias_and_57_do_not(self):
        titles = guest_titles()
        bundled = [title for title in titles if bundled_title(title)]
        self.assertEqual(bundled, ["system settings"])
        self.assertEqual(len(titles) - len(bundled), 57)


def _qml_runtime() -> str | None:
    for candidate in (os.environ.get("CANOPY_QML_RUNTIME"),
                      shutil.which("qml"), shutil.which("qml6"),
                      "C:/msys64/ucrt64/bin/qml.exe"):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


CASES = [
    # (title, Icon= value or None, expected kind, expected source/name)
    ("Files", None, "bundled", "qrc:/Canopy/Classic/assets/icons/files.svg"),
    ("FILES", None, "bundled", "qrc:/Canopy/Classic/assets/icons/files.svg"),
    ("System Settings", "systemsettings", "bundled",
     "qrc:/Canopy/Classic/assets/icons/settings.svg"),
    ("Web Browser", "browser", "bundled",
     "qrc:/Canopy/Classic/assets/icons/browser.svg"),
    ("Dolphin", "dolphin", "theme", "dolphin"),
    ("LibreOffice Calc", "libreoffice-calc", "theme", "libreoffice-calc"),
    ("Kate", "kate", "theme", "kate"),
    ("Mystery App", "definitely-not-installed-xyz", "theme",
     "definitely-not-installed-xyz"),
    ("No Icon App", None, "label", ""),
    ("Empty Icon App", "", "label", ""),
    ("Path App", "/usr/share/pixmaps/foo.png", "label", ""),
    ("Drive App", "C:/tmp/foo.png", "label", ""),
    ("Backslash App", "folder\\icon", "label", ""),
    ("Traversal App", "../foo", "label", ""),
    ("Spaced App", "libreoffice calc", "label", ""),
    ("Oversized App", "a" * 129, "label", ""),
]


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class QtDecisionTests(unittest.TestCase):
    """The real resolver QML, evaluated by the Qt runtime (no window shown)."""

    @classmethod
    def setUpClass(cls) -> None:
        runtime = _qml_runtime()
        if not runtime:
            raise unittest.SkipTest("Qt qml runtime not available")
        rows = json.dumps([list(case) for case in CASES])
        straight = ""

        for index, (title, icon, kind, target) in enumerate(CASES):
            straight += (
                "        var r%(i)d = resolver.resolve(%(title)s, %(icon)s)\n"
                "        console.log(\"PROBE\\t%(i)d\\t\" + r%(i)d.kind"
                " + \"\\t\" + r%(i)d.source + \"\\t\" + r%(i)d.name)\n"
                % {"i": index, "title": json.dumps(title),
                   "icon": "null" if icon is None else json.dumps(icon)})
        harness = f"""import QtQuick

Item {{
    Component.onCompleted: {{
        var component = Qt.createComponent({json.dumps(RESOLVER.as_uri())})
        if (component.status !== Component.Ready) {{
            console.log("PROBE_ERROR " + component.errorString())
            Qt.quit()
            return
        }}
        var resolver = component.createObject(null)
        var cases = {rows}
        var total = cases.length
{straight}        console.log("PROBE_DONE " + total)
        Qt.quit()
    }}
}}
"""
        cls._folder = tempfile.TemporaryDirectory(prefix="canopy-icon-chain-")
        work = Path(cls._folder.name)
        harness_path = work / "probe.qml"
        harness_path.write_text(harness, encoding="utf-8")
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env.pop("DISPLAY", None)
        run = subprocess.run([runtime, str(harness_path)], cwd=str(work),
                             env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120,
                             check=False)
        cls.output = run.stdout.decode("utf-8", "replace")
        cls.returncode = run.returncode
        cls.results = {}
        for line in cls.output.splitlines():
            marker = line.find("PROBE\t")
            if marker < 0:
                continue
            parts = line[marker + len("PROBE\t"):].split("\t")
            if len(parts) == 4:
                cls.results[int(parts[0])] = (parts[1], parts[2], parts[3])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._folder.cleanup()

    def test_every_probe_row_ran(self):
        self.assertEqual(self.returncode, 0, self.output[-4000:])
        self.assertIn("PROBE_DONE %d" % len(CASES), self.output)
        self.assertNotIn("PROBE_ERROR", self.output)
        self.assertEqual(sorted(self.results), list(range(len(CASES))))

    def test_bundled_hit_wins_and_names_a_shipped_file(self):
        for index, (title, icon, kind, target) in enumerate(CASES):
            if kind != "bundled":
                continue
            with self.subTest(title=title, icon=icon):
                self.assertEqual(self.results[index][0], "bundled")
                self.assertEqual(self.results[index][1], target)
                self.assertEqual(self.results[index][2], "")

    def test_theme_hit_uses_the_exact_icon_value(self):
        for index, (title, icon, kind, target) in enumerate(CASES):
            if kind != "theme":
                continue
            with self.subTest(title=title, icon=icon):
                self.assertEqual(self.results[index][0], "theme")
                self.assertEqual(self.results[index][2], target)
                self.assertEqual(self.results[index][1], "")

    def test_both_miss_is_a_label_only_decision(self):
        for index, (title, icon, kind, target) in enumerate(CASES):
            if kind != "label":
                continue
            with self.subTest(title=title, icon=icon):
                self.assertEqual(self.results[index],
                                 ("label", "", ""))

    def test_absent_icon_resolves_by_title_only(self):
        index = [case[0] for case in CASES].index("No Icon App")
        self.assertEqual(self.results[index], ("label", "", ""))

    def test_absolute_path_is_refused_before_the_theme(self):
        for title in ("Path App", "Drive App", "Backslash App"):
            index = [case[0] for case in CASES].index(title)
            with self.subTest(title=title):
                self.assertEqual(self.results[index], ("label", "", ""))


if __name__ == "__main__":
    unittest.main()
