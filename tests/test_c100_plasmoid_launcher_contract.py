"""Deterministic contract tests for the Canopy Classic panel launcher applet.

SYNTHETIC: these tests read the builder, the QML template it stages and the
bytes it would copy into a temporary package. No Qt, X11, plasmashell, VM,
install, release or visual claim is made here.

They exist because the shipped package was a placeholder: a 668-byte
``PlasmoidItem`` with an empty 16x16 compact item, a 1x1 full item and no
reference to ``contents/bin/canopy-classic-spike`` - installed, loaded, and
invisible. These gates fail if the package returns to that state, or if the
applet starts claiming to be a shell or a desktop containment.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "native"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import baseline_common as bc  # noqa: E402
import build_baseline as bb  # noqa: E402

TEMPLATE = TOOLS / "templates" / "main.qml"
METADATA_TEMPLATE = TOOLS / "templates" / "metadata.json.template"


def _qml() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def _docstring() -> str:
    """The header comment as one whitespace-normalised line of prose."""
    text = _qml()
    body = text[:text.index("*/")]
    lines = [line.strip().lstrip("*").strip() for line in body.splitlines()]
    return " ".join(" ".join(lines).split())


def _staged_package(temporary: Path) -> Path:
    """Stage the real package into a temp dir, binary contents stubbed."""
    assets, gates = bb._verify_assets(ROOT)
    assert gates, "asset gates must be produced"
    assets["tree_sha"] = "0" * 40
    binary = temporary / "canopy-classic-spike.stub"
    binary.write_bytes(b"stub-binary-not-executed")
    return bb._stage(ROOT, TOOLS, temporary / "out", binary,
                     bc.sha256_bytes(b"stub-binary-not-executed"), assets, [])


def _unbalanced_quote_lines(text: str) -> list[int]:
    """Line numbers whose double-quote count is odd (a string spanning lines).

    QML tolerates a line break inside a quoted string, so a literal that is
    accidentally split compiles and still ships. It is never intended here, so
    the contract treats it as a failure.
    """
    body = text.split("*/", 1)[-1]
    offenders = []
    for index, line in enumerate(body.splitlines(), start=1):
        code = line.split("//", 1)[0]
        quotes = 0
        escaped = False
        for char in code:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quotes += 1
        if quotes % 2:
            offenders.append(index)
    return offenders


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def forbid_each(case, container, needles):
    """Assert no needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertNotIn(needle, container)


class AppletIdentityTests(unittest.TestCase):
    def test_root_item_is_plasmoiditem_not_containmentitem(self):
        text = _qml()
        self.assertIn("PlasmoidItem {", text)
        # No containment root type is instantiated anywhere in the document.
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("*"):
                continue
            self.assertNotIn("ContainmentItem {", stripped)

    def test_docstring_cites_the_containmentitem_requirement(self):
        docstring = _docstring()
        require_each(self, docstring, ("must be of type ContainmentItem", "contents/ui/main.qml"))

    def test_docstring_states_what_the_applet_is_not(self):
        docstring = _docstring().lower()
        require_each(self, docstring, (
            "not a shell", "not a desktop containment", "does not replace plasmashell",
        ))

    def test_docstring_discloses_the_shell_limitation_instead_of_hiding_it(self):
        docstring = _docstring().lower()
        self.assertIn("setShellCommand".lower(), docstring)
        self.assertIn("not claim \"no shell\"".lower(), docstring)


class PanelItemTests(unittest.TestCase):
    def test_no_string_literal_spans_a_line_break(self):
        offenders = _unbalanced_quote_lines(_qml())
        self.assertEqual(offenders, [], "unbalanced quotes on lines %s" % offenders)

    def test_both_representations_are_the_visible_item(self):
        text = _qml()
        require_each(self, text, (
            "compactRepresentation: CanopyPanelItem {}",
            "fullRepresentation: CanopyPanelItem {}",
        ))
        forbid_each(self, text, ("implicitWidth: 16", "implicitHeight: 1"))

    def test_item_is_at_least_24px_tall_and_fits_the_label(self):
        text = _qml()
        require_each(self, text, (
            "implicitHeight: Math.max(24, faceRow.implicitHeight + 6)",
            "implicitWidth: Math.max(80, faceRow.implicitWidth + 10)",
        ))
        # Width floor = 18px mark + 5px spacing + 47px label + 10px padding.

    def test_panel_sizing_uses_the_layout_contract(self):
        # Without Layout.minimumWidth/preferredWidth plasmashell gives the
        # applet a square slot of the panel's inner height and the label is
        # clipped at the right screen edge (measured in the guest).
        text = _qml()
        require_each(self, text, (
            "import QtQuick.Layouts", "Layout.minimumWidth: 80",
            "Layout.preferredWidth: Math.max(80, faceRow.implicitWidth + 10)",
            "Layout.minimumHeight: 24", "Layout.fillHeight: true",
        ))

    def test_item_paints_the_packaged_canopy_mark_and_a_short_label(self):
        text = _qml()
        require_each(self, text, (
            'Qt.resolvedUrl("../approved/brand/penguin-launcher.svg")',
            'readonly property string labelText: "Canopy"',
            "text: canopyLauncher.labelText",
        ))

    def test_panel_item_is_clickable_and_accessible(self):
        text = _qml()
        require_each(self, text, (
            "MouseArea {", "onClicked: canopyLauncher.launchOnce()",
            "Accessible.role: Accessible.Button",
            "Accessible.onPressAction: canopyLauncher.launchOnce()",
        ))


class LaunchContractTests(unittest.TestCase):
    def test_program_is_the_packaged_binary_resolved_from_the_applet(self):
        text = _qml()
        self.assertIn(
            'readonly property string programPath: '
            'Qt.resolvedUrl("../bin/canopy-classic-spike")',
            text,
        )

    def test_argv_is_one_fixed_token_with_no_arguments(self):
        text = _qml()
        self.assertIn("launcher.connectSource(programPath)", text)
        # No argument list and no command string is ever assembled.
        forbid_each(self, text, ("args.join", "launchArgv", "command.split"))

    def test_resolved_path_is_validated_against_a_metacharacter_allowlist(self):
        text = _qml()
        require_each(self, text, (
            r"readonly property var safeProgram: /^\/[A-Za-z0-9._\/-]+$/",
            "if (!safeProgram.test(programPath))",
        ))

    def test_only_one_launch_while_one_is_in_flight(self):
        text = _qml()
        require_each(self, text, (
            "property bool launchInFlight: false",
            "if (launchInFlight)\n            return", "launchInFlight = true",
        ))

    def test_failure_is_reported_in_the_tooltip_not_swallowed(self):
        text = _qml()
        require_each(self, text, (
            'data["exit code"]', 'data["stderr"]',
            'return "Launch failed: " + launchFailure', "toolTipSubText",
            'console.log("canopy-launcher: start " + programPath)',
            'console.log("canopy-launcher: exit " + code',
        ))
        # The exit status is also written to plasmashell's journal, so a launch
        # failure leaves a trace outside a tooltip that needs a hover.

    def test_tooltip_states_launcher_only_not_a_containment(self):
        text = _qml()
        self.assertIn("Launcher applet only - not a desktop containment.", text)


class StagedPackageTests(unittest.TestCase):
    def test_staging_copies_the_mark_byte_identically(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            mark = root / bb.CANOPY_MARK["staged"]
            self.assertTrue(mark.is_file())
            self.assertEqual(bc.sha256_file(mark), bb.CANOPY_MARK["sha256"])
            self.assertEqual(
                bc.sha256_file(ROOT / bb.CANOPY_MARK["source"]),
                bb.CANOPY_MARK["sha256"],
            )

    def test_staged_qml_and_metadata_declare_the_launcher_role(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            self.assertEqual(bb.verify_applet_launcher(root), len(bb.APPLET_QML_REQUIRED))
            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["KPackageStructure"], "Plasma/Applet")
            self.assertEqual(metadata["X-Canopy-Role"], "PANEL_LAUNCHER_APPLET")
            self.assertEqual(metadata["X-Canopy-Not"], "DESKTOP_CONTAINMENT;NOT_A_SHELL")
            self.assertIn("ContainmentItem", metadata["X-Canopy-Containment-Note"])
            self.assertNotIn("X-Plasma-ContainmentType", metadata)
            staged_qml = (root / "contents/ui/main.qml").read_text(encoding="utf-8")
            self.assertEqual(staged_qml, _qml())
            self.assertIn("canopy-classic-spike", staged_qml)

    def test_placeholder_qml_is_rejected_by_the_builder_gate(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            (root / "contents/ui/main.qml").write_text(
                "import QtQuick\nimport org.kde.plasma.plasmoid\n"
                "PlasmoidItem { compactRepresentation: Item { implicitWidth: 16; "
                "implicitHeight: 16 } }\n",
                encoding="utf-8",
            )
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_containment_claim_in_metadata_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
            metadata["X-Plasma-ContainmentType"] = "Desktop"
            (root / "metadata.json").write_text(
                json.dumps(metadata, indent=4, sort_keys=True) + "\n", encoding="utf-8")
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_mark_drift_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            mark = source / bb.CANOPY_MARK["source"]
            mark.parent.mkdir(parents=True)
            mark.write_bytes(b"<svg/>")
            with self.assertRaises(bb.BuildError):
                bb.stage_canopy_mark(source, Path(temporary) / "root")


if __name__ == "__main__":
    unittest.main()
