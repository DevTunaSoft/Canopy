"""C100: the quick-controls session row states its three facts separately.

Source contract for ``prototype/classic/QuickControlsOverlay.qml``. The session
row used to render one combined sentence ("Active · tty"), so a fact could be
read as another: an X11 session displayed a guest tty. The row now reports the
session type, the seat and the lock state as three separate statements built by
three separate bindings, and an absent or unrecognised type is the explicit,
honest ``unspecified`` rather than a blank or a ``tty`` guess.

This gate is STATIC / SYNTHETIC. It reads the checked-in QML source, never
compiles Qt, never starts a session and makes no Mint or screen-reader claim.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QML_PATH = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"
QML = QML_PATH.read_text(encoding="utf-8")


def function_body(name: str) -> str:
    """Return the balanced body of one QML JavaScript function."""
    match = re.search(r"function\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), QML)
    if match is None:
        raise AssertionError("missing QML function: " + name)
    depth = 0
    start = match.end() - 1
    for index in range(start, len(QML)):
        char = QML[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return QML[start:index + 1]
    raise AssertionError("unbalanced QML function: " + name)


def balanced_block(marker: str) -> str:
    """Return one brace-balanced QML block that starts at ``marker``."""
    start = QML.index(marker)
    return balanced_from(start, QML.index("{", start))


def balanced_from(start: int, brace: int) -> str:
    depth = 0
    for index in range(brace, len(QML)):
        char = QML[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return QML[start:index + 1]
    raise AssertionError("unbalanced QML block at offset %d" % start)


def enclosing_block(marker: str, opener: str) -> str:
    """Return the block opened by ``opener`` that contains ``marker``."""
    hit = QML.index(marker)
    start = QML.rindex(opener, 0, hit)
    return balanced_from(start, start + opener.index("{"))


# Each accessor is evaluated at test time: a missing function fails that
# assertion with its own message instead of aborting module collection.
def session_row() -> str:
    # Trunk replaced the delegate's numeric id with a stable objectName when
    # the row shape was split; the marker follows the objectName because it is
    # the identifier that survives a rename of the id.
    return enclosing_block('objectName: "canopyQuickControlRow"', "Rectangle {")


def status_label() -> str:
    return enclosing_block('objectName: "canopyQuickStatus"', "Label {")


def observed() -> str:
    return function_body("observedSentence")


def type_for() -> str:
    return function_body("sessionTypeStatementFor")


def type_token() -> str:
    return function_body("sessionTypeToken")


def type_text() -> str:
    return function_body("sessionTypeStatement")


def seat() -> str:
    return function_body("sessionSeatStatement")


def lock() -> str:
    return function_body("sessionLockStatement")


def sentence() -> str:
    return function_body("sessionStatement")


class SessionRowContractTests(unittest.TestCase):
    """One assertion group per published fact and per frozen layout input."""

    def test_type_seat_and_lock_are_three_separate_bindings(self):
        # Each fact has its own function and its own view field. A merged
        # binding is what let one fact stand in for another.
        self.assertIn("view.session_type", type_token())
        self.assertIn("view.seat", seat())
        self.assertIn("view.locked", lock())
        for body in (seat(), lock()):
            self.assertNotIn("session_type", body)
        self.assertNotIn("view.seat", type_token())
        self.assertNotIn("view.locked", type_token())
        self.assertNotIn("view.locked", seat())
        self.assertNotIn("view.seat", lock())

    def test_every_published_type_value_has_its_own_text(self):
        for token, text in (
                ("x11", "X11 session"),
                ("wayland", "Wayland session"),
                ("tty", "tty session"),
                ("mir", "Mir session"),
                ("unspecified", "Session type unspecified"),
        ):
            with self.subTest(token=token):
                self.assertIn('case "%s": return "%s"' % (token, text), type_for())

    def test_unspecified_is_an_explicit_unknown_not_blank_or_tty(self):
        # The token is never invented from a missing value: an unlisted or
        # absent type falls through to an explicit, non-empty statement.
        self.assertIn('? "Session type unknown" : statement', type_text())
        self.assertIn('return ""', type_token())
        unspecified = re.search(
            r'case "unspecified": return "([^"]*)"', type_for())
        self.assertIsNotNone(unspecified)
        text = unspecified.group(1)
        self.assertNotEqual(text.strip(), "")
        self.assertIn("unspecified", text.lower())
        self.assertNotIn("tty", text.lower())

    def test_a_desktop_name_never_becomes_the_session_type(self):
        # The legacy detail is accepted only when it is typed as the session
        # type; `desktop` is a different fact and cannot supply the type.
        self.assertIn('view.detail_kind === "session_type"', type_token())
        self.assertNotIn('view.detail_kind === "desktop"', type_token())

    def test_no_combined_label_value_fallback_for_the_session_facts(self):
        # The old sentence was `label + " · " + value` for the session detail.
        # That merge is gone; the session path returns the three statements.
        self.assertIn(
            'if (kind === "desktop" || kind === "session_type")\n'
            '            return sessionStatement(view)',
            observed())
        self.assertNotIn('"Active · "', QML)
        for merged in (
                'label + " · " + value\n        return label',
                'kind === "session_type" && typeof value === "string"',
                'kind === "desktop" && typeof value === "string"',
        ):
            with self.subTest(merged=merged):
                self.assertNotIn(merged, observed())

    def test_the_three_statements_are_composed_separately(self):
        self.assertIn("sessionTypeStatement(view)", sentence())
        self.assertIn("sessionSeatStatement(view)", sentence())
        self.assertIn("sessionLockStatement(view)", sentence())
        # The seat and the lock are not folded into the type statement.
        self.assertNotIn("Seat ", type_text())
        self.assertNotIn("Locked", type_text())

    def test_locked_and_unlocked_read_differently_in_text(self):
        self.assertIn('return "Locked"', lock())
        self.assertIn('return "Unlocked"', lock())
        self.assertIn('return "Lock state unknown"', lock())
        self.assertNotIn('return "Locked"', seat())
        # Three distinct outcomes: a colour-only difference is not enough.
        locked, unlocked, unknown = "Locked", "Unlocked", "Lock state unknown"
        self.assertEqual(len({locked, unlocked, unknown}), 3)

    def test_the_seat_statement_is_bounded_and_honest(self):
        self.assertIn('return "Seat " + view.seat', seat())
        self.assertIn("[A-Za-z0-9_.:-]{1,64}", seat())
        self.assertIn('return "Seat unknown"', seat())

    def test_the_row_still_renders_the_sentence_from_one_binding(self):
        self.assertIn("text: quickControls.statusFor(modelData)", status_label())
        self.assertIn("horizontalAlignment: Text.AlignRight", status_label())
        self.assertIn("elide: Text.ElideRight", QML)

    def test_layout_literals_are_unchanged(self):
        # Height, typography, spacing and the glyph box are frozen: only text
        # bindings may move. These are the exact literals the row shipped with.
        for literal in (
                "width: rows.width",
                "height: 82",
                "radius: 14",
                "anchors.margins: 10",
                "spacing: 3",
                "spacing: 7",
                "spacing: 8",
                "font.pixelSize: 14",
                "font.pixelSize: 9",
                "font.pixelSize: 12",
                "font.pixelSize: 11",
                "Layout.preferredHeight: 24",
        ):
            with self.subTest(literal=literal):
                self.assertIn(literal, session_row())

    def test_the_session_functions_are_pure_text_with_no_host_io(self):
        for body in (type_for(), type_token(), type_text(), seat(), lock(), sentence()):
            self.assertNotIn("XMLHttpRequest", body)
            self.assertNotIn("Process", body)
            self.assertNotIn("Timer", body)


if __name__ == "__main__":
    unittest.main()
