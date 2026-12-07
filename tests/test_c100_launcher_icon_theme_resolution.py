"""Offline unit tests for declared-catalog icon resolution.

No theme directory is installed or read: each case declares the themes and the
icon files that exist and asserts the single resolution decision.
"""
import unittest

from canopy_features.launcher import icon_theme_resolution as icons

ASSETS = "/opt/canopy/assets"


def catalog(themes=None, files=(), locked=(), root=ASSETS):
    return icons.IconCatalog(
        themes=tuple(themes or (icons.ThemeIndex("hicolor", (), ("48x48/apps",)),)),
        files=tuple(files),
        locked=tuple(locked),
        approved_root=root if locked else None,
    )


class ResolveTests(unittest.TestCase):
    def test_declared_theme_file_resolves(self):
        decision = icons.resolve_icon(
            catalog(files=("hicolor/48x48/apps/Files.png",)), "Files")
        self.assertEqual(decision.status, icons.RESOLVED)
        self.assertEqual(decision.path, "hicolor/48x48/apps/Files.png")
        self.assertEqual(decision.theme, "hicolor")
        self.assertTrue(decision.usable)

    def test_png_is_preferred_over_svg_regardless_of_declaration_order(self):
        decision = icons.resolve_icon(
            catalog(files=("hicolor/Files.svg", "hicolor/Files.png")), "Files")
        self.assertEqual(decision.path, "hicolor/Files.png")

    def test_inherited_theme_is_searched_after_the_requested_one(self):
        decision = icons.resolve_icon(
            catalog(
                themes=(icons.ThemeIndex("Adwaita", ("hicolor",), ("48x48/apps",)),
                        icons.ThemeIndex("hicolor", (), ("48x48/apps",))),
                files=("hicolor/48x48/apps/Mail.png",)),
            "Mail",
            theme="Adwaita",
        )
        self.assertEqual(decision.status, icons.RESOLVED)
        self.assertEqual(decision.theme, "hicolor")
        self.assertEqual(decision.searched, ("Adwaita", "hicolor"))

    def test_undeclared_icon_is_missing_with_the_search_trail(self):
        decision = icons.resolve_icon(
            catalog(files=("hicolor/Other.png",)), "Files")
        self.assertEqual(decision.status, icons.MISSING)
        self.assertIsNone(decision.path)
        self.assertEqual(decision.searched, ("hicolor",))

    def test_locked_name_never_consults_a_theme(self):
        decision = icons.resolve_icon(
            catalog(
                files=("hicolor/Files.png",),
                locked=(icons.LockedAsset("Files", ASSETS + "/Files.png"),)),
            "Files",
        )
        self.assertEqual(decision.status, icons.LOCKED)
        self.assertEqual(decision.path, ASSETS + "/Files.png")
        self.assertEqual(decision.searched, ())

    def test_unsafe_values_are_rejected_not_resolved(self):
        for value in ("../Files", "icons/Files", "C:\\icons\\Files", "/usr/share/Files", ""):
            decision = icons.resolve_icon(catalog(files=("hicolor/Files.png",)), value)
            self.assertEqual(decision.status, icons.REJECTED, value)
            self.assertIsNone(decision.path)


class RefusalTests(unittest.TestCase):
    def test_cyclic_inheritance_is_refused(self):
        decision = icons.resolve_icon(
            catalog(themes=(icons.ThemeIndex("a", ("b",)),
                            icons.ThemeIndex("b", ("a",)))),
            "Files",
            theme="a",
        )
        self.assertEqual(decision.status, icons.REJECTED)
        self.assertIn("cyclic", decision.reason)

    def test_locked_asset_outside_the_approved_root_is_refused(self):
        decision = icons.resolve_icon(
            catalog(locked=(icons.LockedAsset("Files", "/etc/Files.png"),)),
            "Files",
        )
        self.assertEqual(decision.status, icons.REJECTED)

    def test_catalog_construction_refuses_unsafe_declarations(self):
        with self.assertRaises(icons.IconThemeError):
            icons.IconCatalog(themes=(icons.ThemeIndex(".."),), files=())
        with self.assertRaises(icons.IconThemeError):
            icons.IconCatalog(
                themes=(icons.ThemeIndex("a"), icons.ThemeIndex("a")), files=())
        with self.assertRaises(icons.IconThemeError):
            icons.IconCatalog(
                themes=(icons.ThemeIndex("hicolor"),), files=("hicolor/Files.gif",))
        with self.assertRaises(icons.IconThemeError):
            icons.IconCatalog(
                themes=(icons.ThemeIndex("hicolor"),),
                files=("hicolor/Files.png", "hicolor/Files.png"))

    def test_locked_assets_require_an_approved_root(self):
        with self.assertRaises(icons.IconThemeError):
            icons.IconCatalog(
                themes=(icons.ThemeIndex("hicolor"),),
                files=(),
                locked=(icons.LockedAsset("Files", ASSETS + "/Files.png"),),
            )

    def test_resolver_refuses_a_foreign_catalog_and_bad_theme_name(self):
        with self.assertRaises(icons.IconThemeError):
            icons.resolve_icon({"themes": ()}, "Files")
        with self.assertRaises(icons.IconThemeError):
            icons.resolve_icon(catalog(), "Files", theme="../hicolor")


if __name__ == "__main__":
    unittest.main()
