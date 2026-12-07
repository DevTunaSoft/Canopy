"""Deterministic contract tests for the panel launcher's running state.

SYNTHETIC: these tests read the QML template, the metadata template and the
builder that stages them. No Qt, X11, plasmashell, VM, install or visual
claim is made here.

They exist because the panel item looked identical whether Canopy was up or
not, and a click while it ran did nothing visible. The contract is:

* ``Running`` means only "a launch this panel item started has not reported
  its exit yet". QML cannot inspect the process table, so the applet does not
  pretend to; the running tooltip says plainly that it cannot see processes
  it did not start.
* A second click while running starts nothing.
* The exit callback returns the item to idle inside one readiness tick.
* The only timer is single-shot, never faster than 1 Hz, and cannot run when
  the item is not painted in a panel.
* The idle mark, label, size, tooltip and "not a containment" line stay.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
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

IDLE_TOOLTIP = ("Click to start Canopy Classic. Launcher applet only - "
                "not a desktop containment.")
HONEST_SENTENCE = "it cannot see processes it did not start"


def _qml() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def _body_after(marker: str) -> str:
    """Return the braced body that follows ``marker`` in the template."""
    text = _qml()
    start = text.index(marker)
    open_brace = text.index("{", start)
    return _braced(text, open_brace)


def _braced(text: str, open_brace: int) -> str:
    depth = 0
    for index in range(open_brace, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace + 1:index]
    raise AssertionError("unbalanced braces after offset %d" % open_brace)


def _tooltip() -> str:
    return _body_after("toolTipSubText: {")


def _launch_once() -> str:
    return _body_after("function launchOnce()")


def _reconcile() -> str:
    return _body_after("function reconcileOwnedLaunch()")


def _exit_handler() -> str:
    return _body_after("onNewData: function")


def _timer() -> str:
    return _body_after("Timer {")


def _docstring() -> str:
    text = _qml()
    body = text[:text.index("*/")]
    lines = [line.strip().lstrip("*").strip() for line in body.splitlines()]
    return " ".join(" ".join(lines).split())


def _code() -> str:
    """The QML after the header comment: declarations, bindings and handlers."""
    return _qml().split("*/", 1)[-1]


def _staged_package(temporary: Path) -> Path:
    assets, gates = bb._verify_assets(ROOT)
    assert gates, "asset gates must be produced"
    assets["tree_sha"] = "0" * 40
    binary = temporary / "canopy-classic-spike.stub"
    binary.write_bytes(b"stub-binary-not-executed")
    return bb._stage(ROOT, TOOLS, temporary / "out", binary,
                     bc.sha256_bytes(b"stub-binary-not-executed"), assets, [])


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


class IdleContractTests(unittest.TestCase):
    def test_idle_tooltip_is_the_unchanged_baseline_sentence(self):
        tooltip = _tooltip()
        self.assertIn('return "%s"' % IDLE_TOOLTIP, tooltip)
        # The idle return is the fallback: it is the last branch, after the
        # failure and running branches.
        self.assertGreater(tooltip.index(IDLE_TOOLTIP), tooltip.index("if (appRunning)"))

    def test_idle_tooltip_still_says_launcher_not_a_containment(self):
        self.assertIn("Launcher applet only - not a desktop containment.",
                      _tooltip())

    def test_running_state_defaults_to_false_so_a_fresh_item_is_idle(self):
        self.assertIn("property bool appRunning: false", _qml())

    def test_idle_branch_does_not_claim_the_app_is_running(self):
        tooltip = _tooltip()
        idle = tooltip[tooltip.index(IDLE_TOOLTIP):]
        self.assertNotIn("is running", idle)


class RunningStateTests(unittest.TestCase):
    def test_running_tooltip_says_running_and_the_click_is_inert(self):
        tooltip = _tooltip()
        require_each(self, tooltip, (
            "if (appRunning)",
            "Canopy Classic is running (started from this panel item).",
            "A click does nothing while it runs.",
        ))

    def test_running_tooltip_admits_it_cannot_see_processes_it_did_not_start(self):
        self.assertIn(HONEST_SENTENCE, _tooltip())
        self.assertIn(HONEST_SENTENCE, _qml())

    def test_running_is_set_only_after_path_validation_and_before_the_exec(self):
        body = _launch_once()
        self.assertLess(body.index("if (!safeProgram.test(programPath))"),
                        body.index("appRunning = true"))
        self.assertLess(body.index("appRunning = true"),
                        body.index("launcher.connectSource(programPath)"))

    def test_second_click_while_running_returns_before_the_engine_is_touched(self):
        body = _launch_once()
        guard = body.index("if (appRunning)")
        guard_body = _braced(body, body.index("{", guard))
        self.assertIn("return", guard_body)
        self.assertNotIn("connectSource", guard_body)
        self.assertIn('console.log("canopy-launcher: already running; click ignored")',
                      guard_body)
        self.assertLess(guard, body.index("launcher.connectSource(programPath)"))

    def test_launch_in_flight_guard_still_exists_after_the_running_guard(self):
        body = _launch_once()
        self.assertIn("if (launchInFlight)\n            return", body)
        self.assertLess(body.index("if (appRunning)"),
                        body.index("if (launchInFlight)"))

    def test_exit_callback_clears_running_and_the_in_flight_guard(self):
        exit_body = _exit_handler()
        require_each(self, exit_body, (
            "canopyLauncher.appRunning = false",
            "canopyLauncher.launchInFlight = false",
        ))
        self.assertLess(exit_body.index("canopyLauncher.appRunning = false"),
                        exit_body.index("disconnectSource(sourceName)"))

    def test_exit_callback_still_reports_a_non_zero_exit_in_the_tooltip(self):
        exit_body = _exit_handler()
        self.assertIn('data["exit code"]', exit_body)
        self.assertIn('canopyLauncher.launchFailure = "exit " + code + detail',
                      exit_body)
        tooltip = _tooltip()
        self.assertIn('return "Launch failed: " + launchFailure', tooltip)
        self.assertLess(tooltip.index('return "Launch failed: " + launchFailure'),
                        tooltip.index("if (appRunning)"))

    def test_readiness_tick_returns_to_idle_if_the_launch_never_reached_the_binary(self):
        body = _reconcile()
        require_each(self, body, (
            "if (!launchInFlight)", "if (launcher.connectedSources.length > 0)",
            "appRunning = false", "launchInFlight = false",
            'launchFailure = "launch did not start"',
        ))

    def test_running_state_is_visible_without_changing_mark_label_or_size(self):
        text = _qml()
        require_each(self, text, (
            "id: runningUnderline", "visible: canopyLauncher.appRunning",
            "readonly property string labelText: \"Canopy\"",
            "text: canopyLauncher.labelText", "sourceSize.width: 18",
            "implicitHeight: Math.max(24, faceRow.implicitHeight + 6)",
            "implicitWidth: Math.max(80, faceRow.implicitWidth + 10)",
        ))
        # The idle contract is untouched: 18 px mark, short label, same floors.

    def test_running_state_is_announced_to_accessibility_and_the_cursor(self):
        text = _qml()
        require_each(self, text, (
            '"Canopy Classic launcher, running"',
            "This applet cannot see processes it did not start.",
        ))
        self.assertIn("cursorShape: canopyLauncher.appRunning ? Qt.ArrowCursor : Qt.PointingHandCursor",
                      text)


class TimerContractTests(unittest.TestCase):
    def test_no_qml_timer_interval_is_faster_than_one_second(self):
        intervals = [int(value) for value in
                     re.findall(r"\binterval\s*:\s*(\d+)", _code())]
        self.assertTrue(intervals, "the readiness tick must be explicit")
        self.assertTrue(all(value >= 1000 for value in intervals),
                        "sub-second timer interval(s): %s" % intervals)

    def test_readiness_tick_is_single_shot_not_a_repeating_poll(self):
        timer = _timer()
        require_each(self, timer, (
            "interval: 1000", "repeat: false",
            "onTriggered: canopyLauncher.reconcileOwnedLaunch()",
        ))
        self.assertNotIn("repeat: true", timer)

    def test_readiness_tick_cannot_run_while_the_item_is_not_in_a_panel(self):
        timer = _timer()
        require_each(self, timer, (
            "running: canopyLauncher.launchInFlight", "canopyLauncher.width > 0",
            "canopyLauncher.height > 0",
        ))

    def test_qml_code_does_not_read_the_process_table_or_shell_out_to_ps(self):
        # Drop whole-line comments: the header explains why the table is not
        # read. A '//' inside a URL or regex string is still code.
        code = "\n".join(line for line in _code().splitlines()
                         if not line.strip().startswith("//"))
        for forbidden in ("/proc/", "ps -e", "pgrep", "pidof", "process table"):
            self.assertNotIn(forbidden, code)

    def test_every_string_literal_closes_on_its_own_line(self):
        body = _code()
        offenders = []
        for number, line in enumerate(body.splitlines(), start=1):
            line = line.split("//", 1)[0]
            quotes = 0
            escaped = False
            for char in line:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quotes += 1
            if quotes % 2:
                offenders.append(number)
        self.assertEqual(offenders, [], "unbalanced quotes on lines %s" % offenders)


class MetadataAndBuilderTests(unittest.TestCase):
    def test_metadata_declares_own_child_signal_and_one_hz_cap(self):
        metadata = json.loads(METADATA_TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(metadata["X-Canopy-Running-Signal"],
                         "LAUNCHED_CHILD_EXIT_CALLBACK")
        self.assertEqual(metadata["X-Canopy-Process-Visibility"],
                         "OWN_CHILD_ONLY;SESSION_LOCAL")
        self.assertEqual(metadata["X-Canopy-Running-Poll-Max-Hz"], "1")

    def test_builder_gate_accepts_the_staged_running_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            self.assertEqual(bb.verify_applet_launcher(root),
                             len(bb.APPLET_QML_REQUIRED))
            staged = (root / "contents/ui/main.qml").read_text(encoding="utf-8")
            self.assertEqual(staged, _qml())

    def test_builder_gate_rejects_qml_that_lost_the_running_flag(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            qml = _qml().replace("property bool appRunning: false\n", "")
            (root / "contents/ui/main.qml").write_text(qml, encoding="utf-8")
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_builder_gate_rejects_a_sub_second_timer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            qml = _qml().replace("interval: 1000", "interval: 100")
            (root / "contents/ui/main.qml").write_text(qml, encoding="utf-8")
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_builder_gate_rejects_a_process_table_read_in_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            qml = _qml().replace(
                'engine: "executable"',
                'engine: "executable"\n        // synthetic probe\n'
                '        readonly property string probe: "/proc/self/status"')
            (root / "contents/ui/main.qml").write_text(qml, encoding="utf-8")
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_builder_gate_rejects_metadata_without_the_running_signal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _staged_package(Path(temporary))
            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
            metadata.pop("X-Canopy-Running-Signal")
            (root / "metadata.json").write_text(
                json.dumps(metadata, indent=4, sort_keys=True) + "\n",
                encoding="utf-8")
            with self.assertRaises(bb.BuildError):
                bb.verify_applet_launcher(root)

    def test_docstring_states_the_signal_and_its_limit(self):
        docstring = _docstring()
        require_each(self, docstring, (
            "exit callback of the child it started itself", "does not poll /proc",
            "cannot see a Canopy process it did not start", "never faster than 1 Hz",
        ))


if __name__ == "__main__":
    unittest.main()
