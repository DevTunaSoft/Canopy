"""Gate: a comment may not claim behaviour the code no longer has.

The gate is deliberately narrow.  It reads comments from the five owned
Classic files and checks only four negative claim forms plus a TODO that
names a defect already recorded as fixed:

* ``X has no events`` / ``no events to report``
* ``X is not wired``
* ``X is unused``
* ``X never reaches Y``
* ``TODO``/``FIXME`` naming an entry in ``FIXED_DEFECT_PHRASES``

A claim is only reported false when the tree can prove it false: the named
overlay declares and emits ``overlayStackEvent``, the named identifier is
present in non-comment code, or the named target of a ``never reaches``
claim is present in non-comment code.  Anything the gate cannot prove stays
silent.  It does not judge prose, intent comments (``// keep this
synchronous``), historical notes, invariants, log strings, docs, tests or
any file outside the five listed below.

Run directly for the tree-wide gate::

    python tests/test_c100_comments_match_code.py
"""

from __future__ import annotations

import re
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

# The five files this task owns.  Anything else is deliberately out of scope.
SCANNED_FILES = (
    "prototype/classic/main.cpp",
    "prototype/classic/LauncherOverlay.qml",
    "prototype/classic/NotificationCenter.qml",
    "prototype/classic/QuickControlsOverlay.qml",
    "prototype/classic/SettingsPanel.qml",
)

# A claim about one of these overlays is resolved against its own QML file.
OVERLAY_FILES = (
    ("notification centre", "NotificationCenter.qml"),
    ("notification center", "NotificationCenter.qml"),
    ("quick controls", "QuickControlsOverlay.qml"),
    ("launcher", "LauncherOverlay.qml"),
    ("settings", "SettingsPanel.qml"),
)

# Defects already fixed in this area.  A TODO/FIXME that names one of these is
# asserting the defect is still live, which is exactly the stale comment this
# gate exists to stop.  Keep this list explicit; do not infer it from prose.
FIXED_DEFECT_PHRASES = (
    "overlay order",
    "second authority",
    "no events to report",
    "not wired",
    "is unused",
    "never reaches",
)

NO_EVENTS = re.compile(
    r"\b(?:has|have|with)\s+no\s+events\b|\bno\s+events\s+to\s+report\b",
    re.IGNORECASE,
)
NOT_WIRED = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s+(?:is|are)\s+not\s+wired\b",
    re.IGNORECASE,
)
UNUSED = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s+(?:is|are)\s+unused\b",
    re.IGNORECASE,
)
NEVER_REACHES = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s+never\s+reaches\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
TODO = re.compile(r"\b(?:TODO|FIXME)\b", re.IGNORECASE)

# Pronouns and determiners are not identifiers; "this is not wired" is prose,
# not a claim about a named thing.
NON_IDENTIFIERS = frozenset(
    {
        "this",
        "that",
        "it",
        "which",
        "nothing",
        "none",
        "everything",
        "anything",
    }
)


@dataclass(frozen=True)
class Comment:
    line: int
    end_line: int
    text: str
    kind: str  # "line" or "block"


@dataclass(frozen=True)
class Claim:
    path: str
    line: int
    rule: str
    text: str
    subject: str
    evidence: str
    false: bool


def iter_comments(text: str) -> list[Comment]:
    """Extract // and /* */ comments, ignoring comment markers in strings.

    Consecutive // lines are merged into one comment so a claim that spans
    lines ("have no" / "events to report") is read as one sentence.
    """
    raw: list[Comment] = []
    i = 0
    line = 1
    n = len(text)
    state = "code"
    quote = ""
    buffer: list[str] = []
    start_line = 0
    kind = ""
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line"
                start_line = line
                kind = "line"
                buffer = []
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block"
                start_line = line
                kind = "block"
                buffer = []
                i += 2
                continue
            if ch in {'"', "'"}:
                state = "string"
                quote = ch
                i += 1
                continue
            if ch == "\n":
                line += 1
            i += 1
            continue
        if state == "string":
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                state = "code"
            elif ch == "\n":
                line += 1
            i += 1
            continue
        if state == "line":
            if ch == "\n":
                raw.append(
                    Comment(start_line, line, "".join(buffer).strip(), kind)
                )
                state = "code"
                line += 1
                i += 1
                continue
            buffer.append(ch)
            i += 1
            continue
        # state == "block"
        if ch == "*" and nxt == "/":
            raw.append(
                Comment(start_line, line, " ".join(
                    "".join(buffer).split()
                ), kind)
            )
            state = "code"
            i += 2
            continue
        if ch == "\n":
            line += 1
            buffer.append(" ")
        else:
            buffer.append(ch)
        i += 1
    if state in {"line", "block"}:
        raw.append(Comment(start_line, line, "".join(buffer).strip(), kind))

    merged: list[Comment] = []
    for comment in raw:
        if (
            merged
            and comment.kind == "line"
            and merged[-1].kind == "line"
            and merged[-1].end_line + 1 == comment.line
        ):
            previous = merged[-1]
            merged[-1] = Comment(
                previous.line,
                comment.end_line,
                (previous.text + " " + comment.text).strip(),
                "line",
            )
        else:
            merged.append(comment)
    return merged


def strip_comments(text: str) -> str:
    """Blank comments while preserving line numbers for evidence."""
    out: list[str] = []
    i = 0
    n = len(text)
    state = "code"
    quote = ""
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line"
                out.append("  ")
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block"
                out.append("  ")
                i += 2
                continue
            if ch in {'"', "'"}:
                state = "string"
                quote = ch
            out.append(ch)
            i += 1
            continue
        if state == "string":
            if ch == "\\" and i + 1 < n:
                out.append(ch)
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                state = "code"
            out.append(ch)
            i += 1
            continue
        if state == "line":
            if ch == "\n":
                state = "code"
                out.append(ch)
            else:
                out.append(" ")
            i += 1
            continue
        # block
        if ch == "*" and nxt == "/":
            state = "code"
            out.append("  ")
            i += 2
            continue
        out.append("\n" if ch == "\n" else " ")
        i += 1
    return "".join(out)


def read_tree(root: Path = ROOT) -> dict[str, str]:
    return {
        relative: (root / relative).read_text(encoding="utf-8")
        for relative in SCANNED_FILES
    }


def _declares_and_emits(qml_text: str) -> bool:
    code = strip_comments(qml_text)
    declares = re.search(r"\bsignal\s+overlayStackEvent\s*\(", code)
    emissions = len(re.findall(r"\boverlayStackEvent\s*\(", code))
    return bool(declares) and emissions >= 2


def _identifier_site(tree: Mapping[str, str], identifier: str) -> str | None:
    pattern = re.compile(r"\b" + re.escape(identifier) + r"\b")
    for relative in sorted(tree):
        if pattern.search(strip_comments(tree[relative])):
            return relative
    return None


def _claims_in_comment(
    relative: str, comment: Comment, tree: Mapping[str, str]
) -> list[Claim]:
    claims: list[Claim] = []
    text = comment.text
    lower = text.lower()

    if NO_EVENTS.search(text):
        subjects = [
            (name, filename)
            for name, filename in OVERLAY_FILES
            if name in lower
        ]
        if not subjects:
            subjects = [
                (Path(item).stem, Path(item).name)
                for item in SCANNED_FILES
                if item.endswith(".qml")
            ]
        evidence: list[str] = []
        for _, filename in subjects:
            path = (Path(relative).parent / filename).as_posix()
            content = tree.get(path)
            if content is not None and _declares_and_emits(content):
                evidence.append(
                    f"{filename} declares and emits overlayStackEvent"
                )
        claims.append(
            Claim(
                path=relative,
                line=comment.line,
                rule="NO_EVENTS",
                text=text,
                subject=", ".join(name for name, _ in subjects) or "overlays",
                evidence="; ".join(evidence)
                or "no scanned overlay declares the signal",
                false=bool(evidence),
            )
        )

    for match in NOT_WIRED.finditer(text):
        identifier = match.group(1)
        if identifier.lower() in NON_IDENTIFIERS:
            continue
        site = _identifier_site(tree, identifier)
        claims.append(
            Claim(
                path=relative,
                line=comment.line,
                rule="NOT_WIRED",
                text=text,
                subject=identifier,
                evidence=(
                    f"{identifier!r} appears in code in {site}"
                    if site
                    else f"{identifier!r} appears only in the comment"
                ),
                false=bool(site),
            )
        )

    for match in UNUSED.finditer(text):
        identifier = match.group(1)
        if identifier.lower() in NON_IDENTIFIERS:
            continue
        site = _identifier_site(tree, identifier)
        claims.append(
            Claim(
                path=relative,
                line=comment.line,
                rule="UNUSED",
                text=text,
                subject=identifier,
                evidence=(
                    f"{identifier!r} appears in code in {site}"
                    if site
                    else f"{identifier!r} appears only in the comment"
                ),
                false=bool(site),
            )
        )

    for match in NEVER_REACHES.finditer(text):
        target = match.group(2)
        if target.lower() in NON_IDENTIFIERS:
            continue
        site = _identifier_site(tree, target)
        claims.append(
            Claim(
                path=relative,
                line=comment.line,
                rule="NEVER_REACHES",
                text=text,
                subject=target,
                evidence=(
                    f"{target!r} appears in code in {site}"
                    if site
                    else f"{target!r} appears only in the comment"
                ),
                false=bool(site),
            )
        )

    if TODO.search(text):
        for phrase in FIXED_DEFECT_PHRASES:
            if phrase in lower:
                claims.append(
                    Claim(
                        path=relative,
                        line=comment.line,
                        rule="TODO_FIXED",
                        text=text,
                        subject=phrase,
                        evidence=(
                            "TODO names a defect recorded as fixed: "
                            f"{phrase!r}"
                        ),
                        false=True,
                    )
                )
                break

    return claims


def scan_texts(tree: Mapping[str, str]) -> list[Claim]:
    claims: list[Claim] = []
    for relative in sorted(tree):
        for comment in iter_comments(tree[relative]):
            claims.extend(_claims_in_comment(relative, comment, tree))
    return claims


def validate(tree: Mapping[str, str]) -> tuple[list[Claim], list[str]]:
    claims = scan_texts(tree)
    errors = [describe(claim) for claim in claims if claim.false]
    return claims, errors


def describe(claim: Claim) -> str:
    return (
        f"{claim.path}:{claim.line}: {claim.rule}: {claim.text!r}: "
        f"{claim.evidence}"
    )


class CommentClaimTests(unittest.TestCase):
    def tree(self) -> dict[str, str]:
        return read_tree()

    # -- the five comments fixed tonight ---------------------------------

    def test_main_cpp_no_events_claim_is_gone(self):
        text = self.tree()["prototype/classic/main.cpp"]
        self.assertNotIn("no events to report", text)
        self.assertNotIn("Only the owned overlays declare", text)
        self.assertIn(
            "Every overlay declares the same handoff signal", text
        )
        self.assertIn(
            "including the\n        // launcher and the notification centre",
            text,
        )

    def test_main_cpp_menu_stacking_comment_matches_the_code(self):
        text = self.tree()["prototype/classic/main.cpp"]
        self.assertNotIn("never receives a stacking value", text)
        self.assertIn(
            "its stacking value is only the baseline", text
        )

    def test_main_cpp_qml_z_comment_matches_the_code(self):
        text = self.tree()["prototype/classic/main.cpp"]
        self.assertNotIn("QML z values are", text)
        self.assertIn("declare no z of their", text)

    def test_launcher_quick_controls_comment_matches_the_code(self):
        text = self.tree()["prototype/classic/LauncherOverlay.qml"]
        self.assertNotIn("not one of the files", text)
        self.assertNotIn("walks this stack on its own", text)
        self.assertIn("Quick controls shares the same stack", text)

    def test_notification_quick_controls_comment_matches_the_code(self):
        text = self.tree()["prototype/classic/NotificationCenter.qml"]
        self.assertNotIn("not one of the files", text)
        self.assertNotIn("walks this stack on its own", text)
        self.assertIn("Quick controls shares the same stack", text)

    def test_every_named_overlay_declares_and_emits_the_signal(self):
        tree = self.tree()
        for relative in SCANNED_FILES:
            if not relative.endswith(".qml"):
                continue
            with self.subTest(file=relative):
                self.assertTrue(
                    _declares_and_emits(tree[relative]),
                    f"{relative} no longer declares and emits overlayStackEvent",
                )

    # -- the gate itself -------------------------------------------------

    def test_gate_passes_on_the_fixed_tree(self):
        claims, errors = validate(self.tree())
        self.assertEqual(errors, [])
        self.assertEqual([claim for claim in claims if claim.false], [])
        # Tonight's fixes removed every matched negative claim from the tree.
        self.assertEqual(claims, [])

    def test_gate_fails_on_synthetic_no_events_claim(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// The launcher has no events to report.\n"
                "int main() { return 0; }\n"
            ),
            "prototype/classic/LauncherOverlay.qml": (
                "Item {\n"
                "    signal overlayStackEvent(string action, string overlay,"
                " string target)\n"
                "    function open() { overlayStackEvent(\"open\","
                " \"launcher\", \"\") }\n"
                "}\n"
            ),
        }
        claims, errors = validate(tree)
        self.assertEqual(len(claims), 1)
        self.assertTrue(claims[0].false)
        self.assertEqual(len(errors), 1)
        self.assertIn("NO_EVENTS", errors[0])

    def test_gate_fails_on_synthetic_not_wired_claim(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// canopySystemLauncher is not wired here.\n"
                "canopySystemLauncher->start();\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual([claim.rule for claim in claims], ["NOT_WIRED"])
        self.assertTrue(claims[0].false)
        self.assertEqual(len(errors), 1)

    def test_gate_fails_on_synthetic_unused_claim(self):
        tree = {
            "prototype/classic/SettingsPanel.qml": (
                "// The retryHint property is unused.\n"
                "readonly property string retryHint: \"try again\"\n"
                "function hint() { return retryHint }\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual([claim.rule for claim in claims], ["UNUSED"])
        self.assertTrue(claims[0].false)

    def test_gate_fails_on_synthetic_never_reaches_claim(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// applicationSelected never reaches onOverlayEvent.\n"
                "void onOverlayEvent(const QString &action);\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual([claim.rule for claim in claims], ["NEVER_REACHES"])
        self.assertTrue(claims[0].false)

    def test_intent_comment_passes(self):
        tree = {
            "prototype/classic/QuickControlsOverlay.qml": (
                "// keep this synchronous\nfunction refresh() {}\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual(claims, [])
        self.assertEqual(errors, [])

    def test_true_negative_claim_passes(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// canopyGhostProbe is not wired in this fixture.\n"
                "int value = 1;\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual(len(claims), 1)
        self.assertFalse(claims[0].false)
        self.assertEqual(errors, [])

    def test_todo_naming_a_fixed_defect_fails(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// TODO: restore the second overlay order authority.\n"
                "int value = 1;\n"
            )
        }
        claims, errors = validate(tree)
        self.assertTrue(any(claim.rule == "TODO_FIXED" for claim in claims))
        self.assertEqual(len(errors), 1)

    def test_unrelated_todo_passes(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// TODO: add a dark theme option.\nint value = 1;\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual(claims, [])
        self.assertEqual(errors, [])

    def test_failure_message_shape(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// The launcher has no events to report.\n"
                "int main() { return 0; }\n"
            ),
            "prototype/classic/LauncherOverlay.qml": (
                "Item {\n"
                "    signal overlayStackEvent(string a, string b, string c)\n"
                "    function open() { overlayStackEvent(\"open\","
                " \"launcher\", \"\") }\n"
                "}\n"
            ),
        }
        claims, errors = validate(tree)
        self.assertEqual(
            errors[0],
            "prototype/classic/main.cpp:1: NO_EVENTS: "
            "'The launcher has no events to report.': "
            "LauncherOverlay.qml declares and emits overlayStackEvent",
        )

    def test_comment_marker_in_a_string_is_not_a_comment(self):
        tree = {
            "prototype/classic/main.cpp": (
                "QString url = \"https://example.invalid/no events\";\n"
                "// keep this synchronous\n"
            )
        }
        claims, errors = validate(tree)
        self.assertEqual(claims, [])
        self.assertEqual(errors, [])

    def test_block_comment_is_scanned(self):
        tree = {
            "prototype/classic/main.cpp": (
                "/* The launcher has no events to report. */\n"
                "int main() { return 0; }\n"
            ),
            "prototype/classic/LauncherOverlay.qml": (
                "Item {\n"
                "    signal overlayStackEvent(string a, string b, string c)\n"
                "    function open() { overlayStackEvent(\"open\","
                " \"launcher\", \"\") }\n"
                "}\n"
            ),
        }
        claims, errors = validate(tree)
        self.assertEqual(len(errors), 1)
        self.assertIn("NO_EVENTS", errors[0])

    def test_multiline_line_comment_is_read_as_one_claim(self):
        tree = {
            "prototype/classic/main.cpp": (
                "// The launcher and the notification centre keep their own\n"
                "// files and simply have no\n"
                "// events to report.\n"
                "int main() { return 0; }\n"
            ),
            "prototype/classic/NotificationCenter.qml": (
                "Item {\n"
                "    signal overlayStackEvent(string a, string b, string c)\n"
                "    function open() { overlayStackEvent(\"open\","
                " \"notifications\", \"\") }\n"
                "}\n"
            ),
        }
        claims, errors = validate(tree)
        self.assertEqual(len(claims), 1)
        self.assertTrue(claims[0].false)
        self.assertEqual(claims[0].line, 1)


def main() -> int:
    claims, errors = validate(read_tree())
    for error in errors:
        print("FAIL:", error, file=sys.stderr)
    print(
        "COMMENT_CLAIMS: "
        f"{len(claims)} checked, {len(errors)} false, "
        f"{len(SCANNED_FILES)} files"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--unittest":
        unittest.main(argv=[sys.argv[0]])
    else:
        sys.exit(main())
