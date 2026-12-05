"""C100: one launcher icon rule for *both* rendering modes.

``#1094`` gave the launcher a single resolution chain, but left the tile
branching in front of it::

    readonly property var iconResolution: launcher.approvedMode
        ? { kind: "bundled",
            source: "image://canopy-dock/" + modelData.title.toLowerCase(), ... }
        : catalogueIcons.resolve(modelData.title, modelData.icon)

In approved mode -- the mode the product ships -- the chain was therefore
never consulted: the image provider was asked for ``<title>``, and only the
eight ids the approved pack happens to ship could ever load. ``System
Settings`` asked for ``system settings``, which no pack contains, so the alias
``#1094`` added was invisible in every frame, and every CI frame is approved
mode. ``#1095``'s evidence page is what caught it: no frame contains either
launcher icon.

The rule is now one rule, stated once in ``CatalogueIconResolver.qml``:

============  ==============================  ==========================
name          approved mode                   legacy mode
============  ==============================  ==========================
shipped stem  approved pack PNG, else the      the bundled SVG for that
``Settings``  bundled SVG for that stem        stem
alias         same artwork as the stem it      same artwork as the stem it
``System      aliases: the approved settings   aliases: ``settings.svg``
Settings``    PNG
theme name    asked of the desktop icon        asked of the desktop icon
``Dolphin``   theme by the row's ``Icon=``,    theme by the row's ``Icon=``
              recorded as the host's art and
              therefore not digest-pinned
theme miss    label only, reason ``theme has   label only, reason
              no such icon``                  ``theme has no such icon``
absent name   label only                      label only
============  ==============================  ==========================

Both modes agree on the *name* a row means, and both ask the theme for a name
the packs do not ship. Approved mode used to refuse that branch outright so a
frame could be reproduced from pinned bytes; it now accepts the host's art for
*catalogue rows* and records that the art is unpinned, because a launcher that
draws no icon for an installed application is broken. Everything the shipped
packs supply stays pinned. The dock's eight tiles never call the resolver.

``QtDecisionTests`` evaluates the real QML component through the Qt ``qml``
runtime (no window) and is skipped when that runtime is absent.
``NegativeControlTests`` restores the old branch order and proves the checks
above fail on it. No test here renders a pixel or loads a theme.
"""
from __future__ import annotations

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
except ModuleNotFoundError:  # ``python tests/test_c100_icon_resolution_modes.py``
    from test_c100_qrc_asset_references import CLASSIC, ROOT  # type: ignore[no-redef]

RESOLVER = CLASSIC / "CatalogueIconResolver.qml"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"
MANIFEST = CLASSIC / "assets" / "approved" / "manifest.json"

APPROVED = "image://canopy-dock/"
REVIEW = "image://canopy-launcher-review/"
LEGACY = ""

# The four names the mode table is stated over.
STEM = ("Settings", None)
ALIAS = ("System Settings", None)
THEME = ("Dolphin", "dolphin")
ABSENT = ("Mystery App", None)

# (label, title, Icon= value or None) -- one probe row per name.
NAMES = [
    ("stem",) + STEM,
    ("alias",) + ALIAS,
    ("theme",) + THEME,
    ("absent",) + ABSENT,
]
# A row whose own Icon= value names shipped art under an unrelated title: the
# resolver must honour the value before the title, in both modes.
ICON_NAMED = ("Web Browser", "browser")
# A path-shaped Icon= value is refused before any lookup, in both modes.
PATH_SHAPED = ("Path App", "/usr/share/pixmaps/foo.png")
ROWS = NAMES + [("icon-named",) + ICON_NAMED,
                ("path-shaped",) + PATH_SHAPED]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def approved_ids() -> list[str]:
    """The lower-cased ids the approved pack actually ships."""
    manifest = json.loads(read(MANIFEST))
    return sorted(entry["name"].lower() for entry in manifest["icons"])


def declared_names(text: str, property_name: str) -> list[str]:
    """Members of ``readonly property var NAME: [ "a", ... ]``."""
    block = text.split(property_name + ": [", 1)[1].split("]", 1)[0]
    return [member for member in re.findall(r'"([^"\r\n]*)"', block)]


def declared_string(text: str, property_name: str) -> str:
    match = re.search(
        r'readonly\s+property\s+string\s+' + re.escape(property_name)
        + r'\s*:\s*"([^"\r\n]*)"', text)
    return match.group(1) if match else ""


def stem_of(source: str) -> str:
    """The artwork id a decision's source names, in either mode."""
    for prefix, suffix in ((APPROVED, ""), (REVIEW, ""),
                           ("qrc:/Canopy/Classic/assets/icons/", ".svg")):
        if source.startswith(prefix) and source.endswith(suffix):
            return source[len(prefix):len(source) - len(suffix)]
    return ""


# The approved branch as it stood at 64fcc123, verbatim. NegativeControlTests
# puts it back and requires the shared-rule checks to reject it.
OLD_APPROVED_BRANCH = """\
                        readonly property var iconResolution: launcher.approvedMode
                            ? {
                                kind: "bundled",
                                source: (launcher.framingReviewMode
                                         ? "image://canopy-launcher-review/"
                                         : "image://canopy-dock/")
                                        + modelData.title.toLowerCase(),
                                name: "",
                                reason: "approved dock artwork"
                              }
                            : catalogueIcons.resolve(modelData.title,
                                                     modelData.icon)"""

CALL_SITE = re.compile(
    r"readonly property var iconResolution: catalogueIcons\.resolve\(.*?\)\n",
    re.DOTALL)
PROVIDER_ID_FROM_TITLE = re.compile(
    r'"image://canopy-[a-z-]+/"\s*\n?\s*\+?\s*modelData\.title\.toLowerCase\(\)|'
    r'modelData\.title\.toLowerCase\(\)')


def approved_resolution_is_the_shared_rule(launcher: str) -> bool:
    """True only when approved mode reaches the resolver with its own prefix."""
    return ("catalogueIcons.resolve(" in launcher
            and "launcher.approvedMode ? approvedArtworkSource : \"\""
            in launcher
            and not PROVIDER_ID_FROM_TITLE.search(launcher))


def restore_old_branch(launcher: str) -> str:
    """The launcher with the pre-fix approved branch put back in place."""
    replaced, count = CALL_SITE.subn(OLD_APPROVED_BRANCH + "\n", launcher, 1)
    if count != 1:
        raise AssertionError("could not locate the iconResolution call site")
    return replaced


class SourceContractTests(unittest.TestCase):
    """One call site, one key function, one closed set of packaged names."""

    def setUp(self) -> None:
        self.resolver = read(RESOLVER)
        self.launcher = read(LAUNCHER)

    def test_launcher_has_exactly_one_resolution_call(self):
        self.assertEqual(self.launcher.count("catalogueIcons.resolve("), 1)

    def test_launcher_has_no_approved_decision_of_its_own(self):
        self.assertNotIn('reason: "approved dock artwork"', self.launcher)
        self.assertNotIn('kind: "bundled"', self.launcher)

    def test_launcher_hands_the_resolver_the_mode_not_a_fork(self):
        self.assertTrue(approved_resolution_is_the_shared_rule(self.launcher))
        self.assertIn("launcher.approvedMode ? approvedArtworkSource : \"\"",
                      self.launcher)
        self.assertIn('"image://canopy-launcher-review/"', self.launcher)
        self.assertIn('"image://canopy-dock/"', self.launcher)

    def test_approved_ids_are_exactly_the_pack_manifest(self):
        self.assertEqual(sorted(declared_names(self.resolver,
                                               "approvedIconNames")),
                         approved_ids())

    def test_alias_target_is_a_shipped_bundled_stem(self):
        aliases = re.search(r"bundledIconAliases: \(\{(.*?)\}\)",
                            self.resolver, re.DOTALL).group(1)
        mapping = dict(re.findall(r'"([^"]+)"\s*:\s*"([^"]+)"', aliases))
        self.assertEqual(mapping, {"system settings": "settings"})
        self.assertIn(mapping["system settings"],
                      declared_names(self.resolver, "bundledIconNames"))

    def test_approved_theme_exception_is_named_and_used(self):
        reason = declared_string(self.resolver, "approvedThemeReason")
        self.assertTrue(reason)
        self.assertIn("reason: approvedThemeReason", self.resolver)
        # The exception is stated, not left implied: an approved frame drawing
        # the host's icon says so, and says the art is not pinned.
        self.assertIn("not digest-pinned", reason)
        self.assertIn("deliberately not digest-pinned", self.resolver)
        # The old blanket refusal is gone from the shipping path.
        self.assertNotIn('"approved mode draws shipped art only"', self.resolver)

    def test_one_key_function_serves_both_modes(self):
        self.assertEqual(self.resolver.count("function artworkKey("), 1)
        self.assertIn("var key = artworkKey(title, iconName)",
                      self.resolver.split("function bundledIconUrl", 1)[1])
        self.assertIn("var key = artworkKey(title, iconName)",
                      self.resolver.split("function resolve(", 1)[1])


def _qml_runtime() -> str | None:
    for candidate in (os.environ.get("CANOPY_QML_RUNTIME"),
                      shutil.which("qml"), shutil.which("qml6"),
                      "C:/msys64/ucrt64/bin/qml.exe"):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def run_probe(qml_source: str, folder_prefix: str) -> tuple[str, int]:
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
        run = subprocess.run([runtime, str(harness)], cwd=folder.name,
                             env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120,
                             check=False)
        return run.stdout.decode("utf-8", "replace"), run.returncode
    finally:
        folder.cleanup()


def resolver_harness() -> str:
    """One offscreen run of the real resolver over every (mode, name) pair."""
    calls = []
    for mode, prefix in (("approved", APPROVED), ("legacy", LEGACY)):
        for index, (_label, title, icon) in enumerate(ROWS):
            calls.append(
                "        var r = resolver.resolve(%s, %s, %s)\n"
                "        console.log(\"PROBE\\t%s\\t%s\\t\" + r.kind + \"\\t\""
                " + r.source + \"\\t\" + r.name + \"\\t\" + r.reason)"
                % (json.dumps(title),
                   "null" if icon is None else json.dumps(icon),
                   json.dumps(prefix), mode, index))
    return """import QtQuick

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
""" % (json.dumps(RESOLVER.as_uri()), "\n".join(calls))


def old_branch_harness() -> str:
    """The pre-fix expression, evaluated by the same runtime."""
    titles = ["Settings", "System Settings", "Dolphin", "Mystery App"]
    prints = "\n".join(
        "        console.log(\"OLD\\t%s\\timage://canopy-dock/\""
        " + %s.toLowerCase())" % (index, json.dumps(title))
        for index, title in enumerate(titles))
    return """import QtQuick

Item {
    Component.onCompleted: {
%s
        Qt.quit()
    }
}
""" % prints


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class QtDecisionTests(unittest.TestCase):
    """Both modes, four names, decided by the real QML component."""

    @classmethod
    def setUpClass(cls) -> None:
        output, returncode = run_probe(resolver_harness(), "canopy-icon-modes-")
        cls.output = output
        cls.returncode = returncode
        cls.results: dict[tuple[str, int], tuple[str, str, str, str]] = {}
        for line in output.splitlines():
            marker = line.find("PROBE\t")
            if marker < 0:
                continue
            parts = line[marker + len("PROBE\t"):].split("\t")
            if len(parts) == 6:
                cls.results[(parts[0], int(parts[1]))] = tuple(parts[2:])

    def decision(self, mode: str, label: str) -> tuple[str, str, str, str]:
        index = [row[0] for row in ROWS].index(label)
        return self.results[(mode, index)]

    def test_every_probe_row_ran(self):
        self.assertEqual(self.returncode, 0, self.output[-4000:])
        self.assertIn("PROBE_DONE", self.output)
        self.assertNotIn("PROBE_ERROR", self.output)
        self.assertEqual(len(self.results), 2 * len(ROWS))

    def test_shipped_stem_resolves_in_both_modes(self):
        approved = self.decision("approved", "stem")
        legacy = self.decision("legacy", "stem")
        self.assertEqual(approved[0], "bundled")
        self.assertEqual(approved[1], APPROVED + "settings")
        self.assertEqual(legacy[0], "bundled")
        self.assertEqual(legacy[1],
                         "qrc:/Canopy/Classic/assets/icons/settings.svg")

    def test_shipped_stem_names_the_same_artwork_in_both_modes(self):
        self.assertEqual(stem_of(self.decision("approved", "stem")[1]),
                         stem_of(self.decision("legacy", "stem")[1]))
        self.assertEqual(stem_of(self.decision("approved", "stem")[1]),
                         "settings")

    def test_alias_resolves_in_approved_mode(self):
        kind, source, name, reason = self.decision("approved", "alias")
        self.assertEqual(kind, "bundled")
        self.assertEqual(source, APPROVED + "settings")
        self.assertEqual(name, "")
        self.assertEqual(reason, "approved icon pack")

    def test_alias_and_its_stem_are_the_same_approved_art(self):
        self.assertEqual(self.decision("approved", "alias"),
                         self.decision("approved", "stem"))

    def test_alias_and_its_stem_are_the_same_legacy_art(self):
        self.assertEqual(self.decision("legacy", "alias"),
                         self.decision("legacy", "stem"))

    def test_alias_source_is_an_id_the_pack_ships(self):
        self.assertIn(stem_of(self.decision("approved", "alias")[1]),
                      approved_ids())

    def test_theme_name_is_drawn_in_approved_mode(self):
        # The shipping mode draws the host's icon for a catalogue row rather
        # than nothing, and says the artwork is not digest-pinned.
        kind, source, name, reason = self.decision("approved", "theme")
        self.assertEqual((kind, source), ("theme", ""))
        self.assertEqual(name, "dolphin")
        self.assertEqual(reason, "host icon theme, not digest-pinned")

    def test_theme_name_is_looked_up_in_legacy_mode(self):
        kind, source, name, reason = self.decision("legacy", "theme")
        self.assertEqual((kind, source), ("theme", ""))
        self.assertEqual(name, "dolphin")
        self.assertEqual(reason, "desktop icon theme")

    def test_absent_name_is_label_only_in_both_modes(self):
        self.assertEqual(self.decision("approved", "absent"),
                         ("label", "", "", "no Icon= value"))
        self.assertEqual(self.decision("legacy", "absent"),
                         ("label", "", "", "no Icon= value"))

    def test_path_shaped_icon_value_is_refused_identically_in_both_modes(self):
        self.assertEqual(self.decision("approved", "path-shaped"),
                         ("label", "", "", "unusable Icon= value"))
        self.assertEqual(self.decision("approved", "path-shaped"),
                         self.decision("legacy", "path-shaped"))

    def test_icon_value_naming_shipped_art_wins_in_both_modes(self):
        # "Web Browser" with Icon=browser: the row's own value names shipped
        # art under a title that does not, and both modes must honour it.
        approved = self.decision("approved", "icon-named")
        legacy = self.decision("legacy", "icon-named")
        self.assertEqual(approved[1], APPROVED + "browser")
        self.assertEqual(legacy[1],
                         "qrc:/Canopy/Classic/assets/icons/browser.svg")
        self.assertEqual(stem_of(approved[1]), stem_of(legacy[1]))

    def test_approved_mode_requests_only_ids_the_pack_ships(self):
        for index, (_label, title, _icon) in enumerate(ROWS):
            kind, source, _name, _reason = self.results[("approved", index)]
            with self.subTest(title=title):
                if kind == "bundled":
                    self.assertIn(stem_of(source), approved_ids())
                else:
                    self.assertEqual(source, "")


@unittest.skipUnless(_qml_runtime(), "Qt qml runtime not available")
class NegativeControlTests(unittest.TestCase):
    """Restore the old branch order; every shared-rule check must fail."""

    def setUp(self) -> None:
        self.launcher = read(LAUNCHER)

    def test_old_branch_builds_the_provider_id_from_the_title(self):
        restored = restore_old_branch(self.launcher)
        self.assertIsNotNone(PROVIDER_ID_FROM_TITLE.search(restored))
        self.assertIn('reason: "approved dock artwork"', restored)

    def test_restoring_the_old_branch_fails_the_shared_rule(self):
        self.assertTrue(approved_resolution_is_the_shared_rule(self.launcher))
        self.assertFalse(
            approved_resolution_is_the_shared_rule(
                restore_old_branch(self.launcher)))

    def test_old_branch_would_ask_for_an_id_the_pack_does_not_ship(self):
        output, returncode = run_probe(old_branch_harness(),
                                       "canopy-icon-old-branch-")
        self.assertEqual(returncode, 0, output[-4000:])
        served = {}
        for line in output.splitlines():
            marker = line.find("OLD\t")
            if marker < 0:
                continue
            parts = line[marker + len("OLD\t"):].split("\t")
            if len(parts) == 2:
                served[int(parts[0])] = parts[1]
        self.assertEqual(len(served), 4, output[-4000:])
        # The alias row asked for "system settings", which no pack contains --
        # this is the blank tile #1095 saw, reproduced from the old expression.
        self.assertEqual(served[1], "image://canopy-dock/system settings")
        self.assertNotIn(stem_of(served[1]), approved_ids())
        # The shipped stem and the theme name were the same request: the title.
        self.assertEqual(served[0], "image://canopy-dock/settings")
        self.assertEqual(served[2], "image://canopy-dock/dolphin")


if __name__ == "__main__":
    unittest.main()
