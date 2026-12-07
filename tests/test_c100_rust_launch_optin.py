"""The Rust launch boundary is opt-in, and the default build never sees it.

``prototype/classic/CMakeLists.txt`` gained a ``CANOPY_RUST_LAUNCH`` option that
builds ``rust/canopy-launch`` as a staticlib and links it into a probe binary.
This module holds the three facts that make that safe to leave in the tree:

1. the option defaults to ``OFF``, so the default configure is unchanged;
2. every cargo/imported-target statement is inside its ``if(...)`` block, so an
   OFF configure does not invoke cargo or add a link line;
3. the classic target does not link the staticlib - the click path is untouched
   and ``canopy-rust-launch-probe`` is the only consumer.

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
    def test_option_exists_and_defaults_off(self):
        self.assertEqual(option_default(cmake_text()), "OFF")

    def test_every_cargo_and_import_is_inside_the_opt_in_block(self):
        body = block_body(cmake_text())
        for token in ("add_custom_command", "canopy_rust_launch",
                      "CANOPY_CARGO_EXECUTABLE", "canopy-rust-launch-probe"):
            self.assertIn(token, body)
        outside = cmake_text().replace(body, "")
        for token in ("add_custom_command", "CANOPY_CARGO_EXECUTABLE",
                      "canopy_rust_launch", "canopy-rust-launch-probe"):
            self.assertNotIn(token, outside,
                             f"{token} is reachable with {OPTION}=OFF")

    def test_the_classic_target_does_not_link_the_staticlib(self):
        text = cmake_text()
        for match in re.finditer(r"target_link_libraries\(\s*canopy-classic-spike\b", text):
            statement = text[match.start():text.index(")", match.start())]
            self.assertNotIn("canopy_rust_launch", statement,
                             "canopy-classic-spike must not link the Rust staticlib")
        # The probe is its own executable, not a source of the app.
        self.assertIn("add_executable(canopy-rust-launch-probe", text)


if __name__ == "__main__":
    unittest.main()
