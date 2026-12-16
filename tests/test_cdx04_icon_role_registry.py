"""CDX-IMPL-ART04: shared theme-aware icon role registry contracts.

Pure Python unit coverage for the new registry/lookup/mapping/fallback code.
It uses the committed approved manifest for the eight real roles and a
caller-declared freedesktop catalog; it creates no icon asset, runs no build,
starts no service and makes no visual or native-desktop claim.
"""
import json
import unittest
from pathlib import Path

from canopy_features.apps.icon_role_registry import (
    APPROVED,
    APPROVED_ROLES,
    DEFAULT_ROLE_HINTS,
    GENERIC_FALLBACK,
    GENERIC_ROLE,
    MISSING_ROLES,
    REJECTED,
    REQUIRED_ROLES,
    REQUIRED_ROLE_COUNT,
    THEME_CUPERTINO,
    THEME_REDMOND,
    THEMES,
    THEME_ICON,
    WARN_ASSET_MISSING,
    WARN_COVERAGE,
    WARN_NO_ICON,
    WARN_NOT_INSTALLED,
    IconRoleError,
    IconRoleRegistry,
    InstalledApp,
    LazyIconResolver,
    map_apps,
    map_installed_app,
    shared_registry,
)
from canopy_features.launcher.icon_theme_resolution import (
    IconCatalog,
    ThemeIndex,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "prototype" / "classic" / "assets" / "approved" / "manifest.json"
EXPECTED_MISSING = (
    "Contacts", "Notes", "Videos", "Camera", "Paint", "Documents",
    "Spreadsheets", "Presentations", "PDF Viewer", "Calculator",
    "System Monitor", "App Hub", "App Launcher", "Clock", "Weather",
    "Maps", "Screenshot", "Archive Manager", "Downloads", "Trash",
    "Home", "Network", "External Drive", "Documents Folder",
)


def catalog():
    return IconCatalog(
        themes=(ThemeIndex("hicolor", directories=("48x48/apps",)),),
        files=("hicolor/48x48/apps/inkscape.png",
               "hicolor/48x48/apps/gimp.png"),
    )


def manifest_assets():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {icon["name"]: icon["path"] for icon in data["icons"]}


class IconRoleRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = shared_registry(manifest_assets(), catalog())

    def test_role_list_is_exact_32_and_reconciles(self):
        self.assertEqual(len(REQUIRED_ROLES), REQUIRED_ROLE_COUNT)
        self.assertEqual(len(REQUIRED_ROLES), len(set(REQUIRED_ROLES)))
        self.assertEqual(APPROVED_ROLES,
                         frozenset(("Browser", "Mail", "Files", "Calendar",
                                    "Photos", "Music", "Terminal", "Settings")))
        self.assertEqual(MISSING_ROLES, EXPECTED_MISSING)
        self.assertEqual(len(MISSING_ROLES), 24)
        self.assertEqual(len(APPROVED_ROLES) + len(MISSING_ROLES), 32)
        self.assertNotIn(GENERIC_ROLE, REQUIRED_ROLES)

    def test_manifest_feeds_both_themes_with_coverage_warn(self):
        self.assertEqual(set(THEMES), {THEME_CUPERTINO, THEME_REDMOND})
        for theme in THEMES:
            with self.subTest(theme=theme):
                report = self.registry.coverage(theme)
                self.assertEqual((report.approved, report.required),
                                 (8, 32))
                self.assertEqual(report.missing, EXPECTED_MISSING)
                warns = self.registry.warnings(theme)
                self.assertEqual(len(warns), 1)
                self.assertEqual(warns[0].code, WARN_COVERAGE)
                self.assertEqual(warns[0].theme, theme)

    def test_resolve_role_approved_or_warn_fallback(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                approved = self.registry.resolve_role(theme, "Browser")
                self.assertEqual(approved.status, APPROVED)
                self.assertTrue(approved.usable)
                self.assertEqual(approved.path, "icons/Browser_Option_3.png")
                self.assertIsNone(approved.warning)
                missing = self.registry.resolve_role(theme, "Notes")
                self.assertEqual(missing.status, GENERIC_FALLBACK)
                self.assertFalse(missing.usable)
                self.assertIsNone(missing.path)
                self.assertEqual(missing.warning.code, WARN_ASSET_MISSING)
                self.assertEqual(missing.warning.theme, theme)

    def test_installed_app_mapping_uses_declared_roles_only(self):
        self.assertTrue(set(DEFAULT_ROLE_HINTS.values()) <= set(REQUIRED_ROLES))
        firefox = InstalledApp("firefox.desktop", "Firefox", icon="firefox")
        self.assertEqual(map_installed_app(firefox), "Browser")
        hinted = InstalledApp("vendor-tool.desktop", "Tool", role_hint="Mail")
        self.assertEqual(map_installed_app(hinted), "Mail")
        other = InstalledApp("unknown-tool.desktop", "Other", icon="x")
        self.assertIsNone(map_installed_app(other))
        mapped = map_apps((firefox, hinted, other))
        self.assertEqual(mapped["firefox.desktop"], "Browser")
        self.assertEqual(mapped["vendor-tool.desktop"], "Mail")
        self.assertNotIn("unknown-tool.desktop", mapped)

    def test_freedesktop_lookup_resolves_third_party_icon(self):
        app = InstalledApp("inkscape.desktop", "Inkscape", icon="inkscape")
        decision = self.registry.resolve_app(THEME_CUPERTINO, app)
        self.assertEqual(decision.status, THEME_ICON)
        self.assertEqual(decision.role, GENERIC_ROLE)
        self.assertEqual(decision.path, "hicolor/48x48/apps/inkscape.png")
        self.assertTrue(decision.usable)
        self.assertIsNone(decision.warning)

    def test_freedesktop_lookup_rejects_or_falls_back_with_warn(self):
        unsafe = InstalledApp("bad.desktop", "Bad", icon="../../etc/passwd")
        rejected = self.registry.resolve_app(THEME_CUPERTINO, unsafe)
        self.assertEqual(rejected.status, REJECTED)
        self.assertIsNone(rejected.path)
        absent = InstalledApp("absent.desktop", "Absent", icon="no-such-icon")
        fallback = self.registry.resolve_app(THEME_REDMOND, absent)
        self.assertEqual(fallback.status, GENERIC_FALLBACK)
        self.assertEqual(fallback.warning.code, WARN_NO_ICON)
        no_icon = InstalledApp("plain.desktop", "Plain")
        plain = self.registry.resolve_app(THEME_REDMOND, no_icon)
        self.assertEqual(plain.status, GENERIC_FALLBACK)
        self.assertEqual(plain.warning.code, WARN_NO_ICON)

    def test_lazy_resolver_is_lazy_bounded_and_invalidatable(self):
        a = InstalledApp("inkscape.desktop", "Inkscape", icon="inkscape")
        b = InstalledApp("gimp.desktop", "GIMP", icon="gimp")
        c = InstalledApp("no-such.desktop", "None", icon="no-such-icon")
        lazy = LazyIconResolver(self.registry, THEME_CUPERTINO,
                                (a, b, c), capacity=2)
        self.assertEqual(lazy.stats(), (0, 0, 0))
        first = lazy.resolve("inkscape.desktop")
        self.assertEqual(first.status, THEME_ICON)
        self.assertEqual(lazy.resolve("inkscape.desktop").status, THEME_ICON)
        self.assertEqual(lazy.stats(), (1, 1, 1))
        lazy.resolve("gimp.desktop")
        lazy.resolve("no-such.desktop")
        self.assertEqual(lazy.stats()[0], 2)
        self.assertEqual([w.code for w in lazy.warnings()], [WARN_NO_ICON])
        lazy.invalidate()
        self.assertEqual(lazy.stats(), (0, 1, 3))
        self.assertEqual(lazy.warnings(), ())
        self.assertEqual(lazy.roles_for_apps()["gimp.desktop"], "Paint")
        unknown = lazy.resolve("unlisted.desktop")
        self.assertEqual(unknown.warning.code, WARN_NOT_INSTALLED)

    def test_malformed_declarations_fail_closed(self):
        good = catalog()
        cases = (
            lambda: shared_registry({role: "icons/x.png" for role in APPROVED_ROLES},
                                    good, icon_theme="../etc"),
            lambda: LazyIconResolver(self.registry, "UnknownTheme"),
            lambda: LazyIconResolver(self.registry, THEME_CUPERTINO, capacity=0),
            lambda: InstalledApp("../bad", "Bad"),
            lambda: InstalledApp("ok.desktop", "Ok", role_hint="Not A Role"),
            lambda: self.registry.resolve_role(THEME_CUPERTINO, "Not A Role"),
            lambda: IconRoleRegistry({}, {}, good),
            lambda: IconRoleRegistry(manifest_assets(), {}, good),
        )
        for make in cases:
            with self.subTest(case=make):
                with self.assertRaises(IconRoleError):
                    make()


if __name__ == "__main__":
    unittest.main()
