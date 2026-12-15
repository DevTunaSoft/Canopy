"""Self-tests for tests/cmake_target_membership.py and the real Classic tree."""
import unittest

from tests.cmake_target_membership import (
    CLASSIC_DIR,
    REQUIRED_CLASSIC_SOURCES,
    classic_target_membership,
    cmake_target_forms,
)


class CMakeParserTests(unittest.TestCase):
    def test_one_line_executable_lists_its_sources(self):
        text = "qt_add_executable(app main.cpp SafeUriOpen.cpp SafeUriOpen.h)\n"
        self.assertEqual(cmake_target_forms(text, "app"), [
            ("qt_add_executable", ["main.cpp", "SafeUriOpen.cpp", "SafeUriOpen.h"]),
        ])

    def test_multiline_forms_skip_comments_and_scope_keywords(self):
        text = (
            "# qt_add_executable(app commented-out.cpp)\n"
            "qt_add_executable(app\n"
            "    main.cpp   # entry point, kept\n"
            '    "Quoted Name.cpp"\n'
            "    WIN32\n"
            ")\n"
            "target_sources(app PRIVATE\n"
            "    NativeHostEventSource.cpp\n"
            "    #[[ NativeHostEventContract.h is not listed here ]]\n"
            "    NativeHostEventSource.h\n"
            ")\n"
            "target_sources(app PUBLIC Extra.h)\n"
            "target_sources(other PRIVATE SingleInstanceGuard.cpp)\n"
        )
        self.assertEqual(cmake_target_forms(text, "app"), [
            ("qt_add_executable", ["main.cpp", "Quoted Name.cpp"]),
            ("target_sources", ["NativeHostEventSource.cpp", "NativeHostEventSource.h"]),
            ("target_sources", ["Extra.h"]),
        ])

    def test_qml_module_counts_only_the_sources_group(self):
        text = (
            "qt_add_qml_module(app\n"
            "    URI Canopy.Classic\n"
            "    VERSION 1.0\n"
            "    QML_FILES Main.qml Theme.qml\n"
            "    SOURCES FileModel.cpp FileModel.h\n"
            ")\n"
        )
        self.assertEqual(cmake_target_forms(text, "app"),
                         [("qt_add_qml_module", ["FileModel.cpp", "FileModel.h"])])

    def test_other_targets_and_non_compiled_forms_are_not_members(self):
        text = (
            "add_executable(other main.cpp)\n"
            "add_executable(app ALIAS other)\n"
            'qt_add_resources(app "res" FILES Icon.svg)\n'
        )
        self.assertEqual(cmake_target_forms(text, "app"), [])

    def test_unterminated_and_file_set_forms_fail_closed(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_unterminated_command_fails_closed"):
            with self.assertRaises(ValueError):
                cmake_target_forms("qt_add_executable(app main.cpp", "app")
        with self.subTest(case="test_file_set_form_fails_closed"):
            with self.assertRaises(ValueError):
                cmake_target_forms("target_sources(app FILE_SET HEADERS FILES a.h)\n", "app")

class ClassicTargetTreeTests(unittest.TestCase):
    def test_real_classic_target_is_defined_by_parsed_forms(self):
        members, commands = classic_target_membership()
        self.assertIn("qt_add_executable", commands)
        self.assertIn("target_sources", commands)
        self.assertEqual(sorted(set(REQUIRED_CLASSIC_SOURCES) - members), [])

    def test_every_parsed_member_exists_on_disk(self):
        members, _ = classic_target_membership()
        self.assertGreater(len(members), 0)
        self.assertEqual(
            sorted(name for name in members if not (CLASSIC_DIR / name).is_file()), [])


if __name__ == "__main__":
    unittest.main()
