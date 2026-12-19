"""CDX-IMPL-ART04: shared theme-aware icon role registry contracts.

Pure Python unit coverage for the new registry/lookup/mapping/fallback code.
It uses the committed approved manifest for the eight real roles and a
caller-declared freedesktop catalog; it creates no icon asset, runs no build,
starts no service and makes no visual or native-desktop claim.
"""
import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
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
from canopy_features.apps.redmond_role_reader import (
    GioApp,
    MAX_DESKTOP_BYTES,
    MAX_GIO_APPS,
    NO_NATIVE_CLAIM,
    RedmondRoleReader,
    RoleReaderError,
)
from canopy_features.launcher.icon_theme_resolution import (
    IconCatalog,
    ThemeIndex,
)
from tools.check_icon_set import verify_icon

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "prototype" / "classic" / "assets" / "approved" / "manifest.json"
EXPECTED_MISSING = (
    "Contacts", "Notes", "Videos", "Camera", "Paint", "Documents",
    "Spreadsheets", "Presentations", "PDF Viewer", "App Launcher",
    "Clock", "Weather", "Maps", "Archive Manager", "Downloads", "Trash",
    "Home", "Network", "External Drive", "Documents Folder",
)
IMPORTED_ROLES = ("Calculator", "System Monitor", "App Hub", "Screenshot")
ELEMENTARY_ASSET_ROOT = (
    "prototype/classic/assets/upstream/elementary-icons/MODIFIED-2026-12-18")
ELEMENTARY_ASSETS = {
    "Calculator": ELEMENTARY_ASSET_ROOT + "/accessories-calculator.svg",
    "System Monitor": ELEMENTARY_ASSET_ROOT + "/utilities-system-monitor.svg",
    "App Hub": ELEMENTARY_ASSET_ROOT + "/system-software-install.svg",
    "Screenshot": ELEMENTARY_ASSET_ROOT + "/accessories-screenshot-tool.svg",
}
UPSTREAM_ASSET_ROOT = (
    "prototype/classic/assets/upstream/elementary-icons/809bc781")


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
        self.assertEqual(len(MISSING_ROLES), 20)
        self.assertEqual(len(APPROVED_ROLES) + len(IMPORTED_ROLES)
                         + len(MISSING_ROLES), 32)
        self.assertNotIn(GENERIC_ROLE, REQUIRED_ROLES)

    def test_manifest_feeds_both_themes_with_coverage_warn(self):
        self.assertEqual(set(THEMES), {THEME_CUPERTINO, THEME_REDMOND})
        for theme in THEMES:
            with self.subTest(theme=theme):
                report = self.registry.coverage(theme)
                self.assertEqual((report.approved, report.required),
                                 (12, 32))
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

    def test_verified_elementary_roles_are_mapped_for_both_themes(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                for role, path in ELEMENTARY_ASSETS.items():
                    decision = self.registry.resolve_role(theme, role)
                    self.assertEqual(decision.status, APPROVED)
                    self.assertEqual(decision.path, path)
                    self.assertIsNone(decision.warning)
                for role in EXPECTED_MISSING:
                    decision = self.registry.resolve_role(theme, role)
                    self.assertEqual(decision.status, GENERIC_FALLBACK)
                    self.assertEqual(decision.warning.code, WARN_ASSET_MISSING)
                for role, path in manifest_assets().items():
                    self.assertEqual(self.registry.asset(theme, role), path)

        manifest_path = ROOT / ELEMENTARY_ASSET_ROOT / "ATTRIBUTION_MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = {entry["cdx_role"]: entry for entry in manifest["files"]}
        self.assertEqual(set(entries), set(IMPORTED_ROLES))
        self.assertEqual(manifest["exact_commit"],
                         "809bc78199dfc7a7d73c1d6611d2294276592bf7")
        self.assertEqual(manifest["source_repo_url"],
                         "https://github.com/elementary/icons")
        self.assertEqual(manifest["licence"], "GPL-3.0-or-later")
        upstream = ROOT / UPSTREAM_ASSET_ROOT
        copying = (upstream / "COPYING").read_bytes()
        self.assertIn(b"GNU GENERAL PUBLIC LICENSE", copying)
        self.assertGreater(len(copying), 30000)
        self.assertEqual(hashlib.sha256(copying).hexdigest(),
                         manifest["originals"]["copying_sha256"])
        for role, path in ELEMENTARY_ASSETS.items():
            entry = entries[role]
            target = ROOT / path
            raw = target.read_bytes()
            self.assertLessEqual(len(raw), 20000)
            verify_icon(target)
            svg = ET.fromstring(raw)
            title = svg.find("{http://www.w3.org/2000/svg}title")
            self.assertTrue(title.text.startswith("Canopy "))
            self.assertFalse(any("metadata" in el.tag.lower() or "rdf" in el.tag.lower()
                                 for el in svg.iter()))
            self.assertEqual(entry["destination_path"], path)
            self.assertEqual(entry["unchanged_or_modified"], "modified")
            self.assertEqual(entry["modification_date"], "2026-12-18")
            self.assertEqual(entry["theme"], ["Cupertino", "Redmond"])
            original = upstream / entry["original_path"]
            self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(),
                             entry["source_sha256"])
            self.assertEqual(hashlib.sha256(raw).hexdigest(),
                             entry["adaptation_sha256"])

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




def write_xdg_fixture(root, *, desktop_id, name, icon, theme, directory="48x48/apps"):
    """Build a deterministic freedesktop tree with real files, no host data."""
    base = Path(root)
    entries = base / "applications"
    entries.mkdir(parents=True, exist_ok=True)
    (entries / desktop_id).write_bytes(
        ("[Desktop Entry]\nType=Application\nName=" + name
         + "\nIcon=" + icon + "\nExec=/usr/bin/fixture-app\nNoDisplay=false\nHidden=false\n").encode("utf-8"))
    theme_dir = base / "icons" / theme
    icon_dir = theme_dir / directory
    icon_dir.mkdir(parents=True, exist_ok=True)
    (theme_dir / "index.theme").write_bytes(
        ("[Icon Theme]\nName=" + theme + "\nDirectories=" + directory
         + "\nInherits=hicolor\n").encode("utf-8"))
    (icon_dir / (icon + ".png")).write_bytes(b"\x89PNG fixture")
    return base.as_posix()


def write_theme(base, theme, *, directories, inherits=""):
    """Add one deterministic extra theme index and its icon files."""
    root = Path(base)
    theme_dir = root / "icons" / theme
    theme_dir.mkdir(parents=True, exist_ok=True)
    (theme_dir / "index.theme").write_bytes(
        ("[Icon Theme]\nName=" + theme + "\nDirectories="
         + ",".join(directories) + "\nInherits=" + inherits + "\n")
        .encode("utf-8"))
    for directory in directories:
        icon_dir = theme_dir / directory
        icon_dir.mkdir(parents=True, exist_ok=True)
        (icon_dir / "inherited-icon.png").write_bytes(b"\x89PNG inherited")
    return theme_dir.as_posix()


class RedmondRuntimeRoleReaderTests(unittest.TestCase):
    def test_reads_xdg_desktop_entry_and_theme_index_for_a_missing_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="gnome-contacts.desktop", name="Fixture Contacts",
                icon="fixture-contacts", theme="fixture-theme")
            reader = RedmondRoleReader(
                data_roots=(root,), approved_assets=manifest_assets(),
                theme=THEME_REDMOND, icon_theme="fixture-theme")
            snapshot = reader.read()
            contacts = snapshot.roles["Contacts"]
            self.assertEqual(contacts.status, THEME_ICON)
            self.assertEqual(contacts.path,
                             "fixture-theme/48x48/apps/fixture-contacts.png")
            self.assertIn("xdg", contacts.sources)
            self.assertEqual(contacts.role, "Contacts")
            self.assertEqual(snapshot.roles["Notes"].status, GENERIC_FALLBACK)
            self.assertEqual(len(snapshot.roles), REQUIRED_ROLE_COUNT)

    def test_gio_observation_resolves_a_role_absent_from_the_desktop_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="unrelated.desktop", name="Unrelated",
                icon="fixture-weather", theme="fixture-theme")
            calls = []

            def observer():
                calls.append(1)
                return (GioApp("gnome-weather.desktop", "Fixture Weather",
                               "fixture-weather"),)

            reader = RedmondRoleReader(
                data_roots=(root,), approved_assets=manifest_assets(),
                icon_theme="fixture-theme", gio_observer=observer)
            snapshot = reader.read()
            weather = snapshot.roles["Weather"]
            self.assertEqual(weather.status, THEME_ICON)
            self.assertEqual(weather.app_id, "gnome-weather.desktop")
            self.assertIn("gio", weather.sources)
            self.assertEqual(weather.path,
                             "fixture-theme/48x48/apps/fixture-weather.png")
            self.assertEqual(len(calls), 1)

    def test_unsafe_and_unbounded_declarations_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="unrelated.desktop", name="Unrelated",
                icon="fixture-weather", theme="fixture-theme")
            def probe(**kwargs):
                RedmondRoleReader((root,), manifest_assets(), **kwargs).read()

            cases = (
                lambda: RedmondRoleReader(("../etc",), manifest_assets()),
                lambda: RedmondRoleReader(("relative/path",), manifest_assets()),
                lambda: RedmondRoleReader((), manifest_assets()),
                lambda: probe(gio_observer=lambda: object()),
                lambda: probe(gio_observer=lambda: (GioApp("../bad", "Bad"),)),
                lambda: probe(gio_observer=lambda: tuple(
                    GioApp("app%d.desktop" % index, "App")
                    for index in range(MAX_GIO_APPS + 1))),
                lambda: GioApp("ok.desktop", "Bad\x01"),
            )
            for make in cases:
                with self.subTest(case=make), self.assertRaises(RoleReaderError):
                    make()

    def test_snapshot_is_deterministic_and_never_echoes_a_host_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="gnome-contacts.desktop", name="Fixture",
                icon="fixture-contacts", theme="fixture-theme")
            reader = RedmondRoleReader(
                (root,), manifest_assets(), icon_theme="fixture-theme")
            first = reader.read()
            self.assertEqual(tuple(first.roles), REQUIRED_ROLES)
            self.assertEqual(first.theme, THEME_REDMOND)
            self.assertEqual(first.counts()[APPROVED], 12)
            self.assertEqual(first.observed_apps, 1)
            self.assertEqual(reader.read(), first)
            diagnostic = str(first.to_dict())
            self.assertNotIn(root, diagnostic)
            self.assertIn(NO_NATIVE_CLAIM, diagnostic)

    def test_from_environ_uses_xdg_data_home_before_data_dirs(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as data:
            home_root = write_xdg_fixture(
                home, desktop_id="gnome-contacts.desktop", name="First",
                icon="first-icon", theme="fixture-theme")
            data_root = write_xdg_fixture(
                data, desktop_id="gnome-todo.desktop", name="Second",
                icon="second-icon", theme="fixture-theme")
            (Path(home_root) / "applications" / "gnome-todo.desktop").unlink(missing_ok=True)
            (Path(data_root) / "applications" / "gnome-contacts.desktop").unlink(missing_ok=True)
            env = {"XDG_DATA_HOME": home_root, "XDG_DATA_DIRS": data_root}
            reader = RedmondRoleReader.from_environ(
                env, approved_assets=manifest_assets(),
                icon_theme="fixture-theme")
            snapshot = reader.read()
            self.assertEqual(snapshot.roles["Contacts"].app_id,
                             "gnome-contacts.desktop")
            self.assertEqual(snapshot.observed_apps, 2)

    def test_freedesktop_theme_inheritance_is_read_at_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="gnome-contacts.desktop",
                name="Inherited", icon="inherited-icon", theme="fixture-theme")
            write_theme(root, "hicolor", directories=("48x48/apps",))
            (Path(root) / "icons" / "fixture-theme" / "48x48" / "apps"
             / "inherited-icon.png").unlink(missing_ok=True)
            reader = RedmondRoleReader(
                (root,), manifest_assets(), icon_theme="fixture-theme")
            decision = reader.read().roles["Contacts"]
            self.assertEqual(decision.status, THEME_ICON)
            self.assertEqual(decision.path,
                             "hicolor/48x48/apps/inherited-icon.png")

    def test_malformed_theme_index_rejects_and_oversize_entry_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_xdg_fixture(
                tmp, desktop_id="gnome-contacts.desktop", name="Fixture",
                icon="fixture-contacts", theme="fixture-theme")
            index = Path(root) / "icons" / "fixture-theme" / "index.theme"
            index.write_bytes(b"\xff\xfe not utf-8")
            with self.assertRaises(RoleReaderError):
                RedmondRoleReader(
                    (root,), manifest_assets(),
                    icon_theme="fixture-theme").read()
            index.write_bytes(b"[Icon Theme]\nName=fixture-theme\n")
            (Path(root) / "applications" / "oversize.desktop").write_bytes(
                b"[Desktop Entry]\n" + b"X" * (MAX_DESKTOP_BYTES + 1))
            snapshot = RedmondRoleReader(
                (root,), manifest_assets(), icon_theme="fixture-theme").read()
            self.assertEqual(snapshot.skipped_entries, 1)
            self.assertEqual(snapshot.observed_apps, 1)


if __name__ == "__main__":
    unittest.main()
