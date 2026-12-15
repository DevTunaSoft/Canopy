"""The Rust launch boundary is ON by default, and OFF still changes nothing.

``prototype/classic/CMakeLists.txt`` carries a ``CANOPY_RUST_LAUNCH`` option. With
it ON the shipped launcher's allowlist IS ``rust/canopy-launch``: the option
builds the staticlib, defines ``CANOPY_RUST_LAUNCH`` for the classic target and
links the archive, and ``SystemAppLauncher::candidatesFor()`` reads it. This
module holds the facts that make that safe to leave in the tree:

1. the option defaults to ``ON``, so the build CI configures is the build that
   exercises the Rust table, its two probes and both crates' own tests;
2. every cargo/imported-target/link/define statement is inside its ``if(...)``
   block, so an explicit ``-DCANOPY_RUST_LAUNCH=OFF`` configure still invokes no
   cargo, adds no link line, changes no compile definition and registers no
   ctest entry;
3. the classic target links the staticlib only inside that block - with the
   option OFF there is no link and the C++ literal is the only table;
4. both crates' ``cargo test`` runs are registered as CTest tests inside that
   block. The crates are their own workspace roots, so the Rust workflow's
   ``cargo test --workspace`` cannot reach them; the Qt gate is what runs them.

It reads the source; it never runs CMake. The byte-level proof that an OFF build
is unchanged is a build artefact, not something a unit test can assert.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CMAKE = ROOT / "prototype" / "classic" / "CMakeLists.txt"
OPTION = "CANOPY_RUST_LAUNCH"


def cmake_text() -> str:
    return CMAKE.read_text(encoding="utf-8")


def option_default(text: str) -> str:
    match = re.search(
        rf"option\(\s*{OPTION}\s+\"[^\"]*\"\s+(ON|OFF)\s*\)", text)
    if match is None:
        raise AssertionError(f"CMakeLists.txt has no option({OPTION} ... ON|OFF)")
    return match.group(1)


def block_body(text: str) -> str:
    """The body of the one ``if(CANOPY_RUST_LAUNCH)`` block, nested ifs included."""
    start = text.index(f"if({OPTION})")
    depth = 0
    for match in re.finditer(r"\b(if|endif)\s*\(", text[start:]):
        depth += 1 if match.group(1) == "if" else -1
        if depth == 0:
            return text[start:start + match.end()]
    raise AssertionError(f"if({OPTION}) has no matching endif()")


class RustLaunchOptionTests(unittest.TestCase):
    def test_the_option_defaults_on_and_nothing_cargo_runs_outside_it(self):
        """Default ON, and OFF means nothing is even declared.

        Two facts, one method: an option that defaults ON but leaks a cargo
        command outside its block would run cargo on a configure that asked for
        the C++-only tree, and a gate nobody configures is a gate nobody runs.
        """
        text = cmake_text()
        self.assertEqual(option_default(text), "ON")

        body = block_body(text)
        for token in ("add_custom_command", "canopy_rust_launch",
                      "CANOPY_CARGO_EXECUTABLE", "canopy-rust-launch-probe",
                      "add_test(NAME canopy-rust-launch-crate-tests",
                      "add_test(NAME canopy-rust-launch-capi-crate-tests"):
            self.assertIn(token, body)
        # The crates are their own workspace roots, so the Rust workflow cannot
        # reach them: if these two ctest entries are absent, 31 tests run never.
        outside = text.replace(body, "")
        for token in ("add_custom_command", "CANOPY_CARGO_EXECUTABLE",
                      "canopy_rust_launch", "canopy-rust-launch-probe",
                      "canopy-rust-launch-crate-tests"):
            self.assertNotIn(token, outside,
                             f"{token} is reachable with {OPTION}=OFF")

    def test_the_classic_target_links_the_staticlib_only_under_the_option(self):
        text = cmake_text()
        body = block_body(text)
        self.assertIn(
            "target_link_libraries(canopy-classic-spike PRIVATE canopy_rust_launch)",
            body, "the ON build must have the launcher read the Rust table")
        self.assertIn(
            "target_compile_definitions(canopy-classic-spike PRIVATE CANOPY_RUST_LAUNCH=1)",
            body, "the ON build must select SystemAppLauncher.cpp's Rust branch")
        # No second link line escaped the block.
        outside = text.replace(body, "")
        for match in re.finditer(r"target_link_libraries\(\s*canopy-classic-spike\b",
                                 outside):
            statement = outside[match.start():outside.index(")", match.start())]
            self.assertNotIn("canopy_rust_launch", statement,
                             "canopy-classic-spike links Rust with the option OFF")
        # The probe is its own executable, not a source of the app.
        self.assertIn("add_executable(canopy-rust-launch-probe", text)
        self.assertIn("add_executable(canopy-rust-launch-table-probe", text)

        # And registered with CTest, not merely built: a witness nobody runs
        # proves nothing. This is the target whose output carries the
        # `rust table reads: 9 (wanted 9)` line.
        for name in ("canopy-rust-launch-probe", "canopy-rust-launch-table-probe"):
            self.assertIn(f"add_test(NAME {name} COMMAND {name})", text,
                          f"{name} builds but no test runs it")


if __name__ == "__main__":
    unittest.main()
