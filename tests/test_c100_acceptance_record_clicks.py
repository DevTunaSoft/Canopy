"""Contract tests for the ``click`` gate of tools/qa/acceptance_record.py.

The gate exists because a panel can render four plausible rows while the
control that should have opened it was never pressed, and a screenshot cannot
tell that apart from success. These tests pin the properties that make the
gate worth having:

* a click row is only valid when its marker actually appears in the log, at
  the cited line, after the cited click line, with a frame no older than the
  marker and a log hash that matches the file;
* a marker that already appeared before the click (a startup banner) is not
  evidence of the click, and is refused;
* a record written before this gate existed still verifies, and the verifier
  reports it as ``click=not-run`` instead of inventing a pass.

Every fixture is synthetic, under a temporary directory. No guest, VM, Qt
binary, network or real capture is touched.

Run: python -m unittest tests.test_c100_acceptance_record_clicks -v
"""
import hashlib
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
import tempfile
import time
import unittest

from tools.qa import acceptance_record as record

# The record's identity fixture: a commit id, not a recorded digest of
# any file, so the pin inventory has nothing to audit here.
HOST_COMMIT = "0cd706fcef8a936d44538da3b0217d2f2c582b9c"

MARKER = "CLASSIC_OVERLAY_EVENT open overlay=settings"
BANNER = "CANOPY_CLASSIC_WINDOW_READY"

LOG_LINES = [
    "CANOPY_CLASSIC_WINDOW_ACTIVATION_ADAPTER: xcb",
    BANNER,
    "CANOPY_QUICK_CONTROLS_REGISTERED: hidden until requested",
    "CANOPY_SETTINGS_PANEL_REGISTERED: hidden until requested",
    "CLASSIC_OVERLAY_ORDER launcher rank 2 z 103",
    "CLASSIC_OVERLAY_ORDER_OK: one ordering drives z and focus rank",
    "CANOPY_SYSTEM_APP_DOCK_CONNECTED: opt-in, fixed allowlist only",
    "CANOPY_SETTINGS_DOCK_PANEL_CONNECTED",
    "ACCEPTANCE_CLICK settings-dock",
    MARKER,
]
CLICK_LINE = 9
MARKER_LINE = 10


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = record.main(argv)
    return code, out.getvalue(), err.getvalue()


class ClickFixture(unittest.TestCase):
    """Temporary log, frame and record builders shared by the cases."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="canopy-click-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # Frames and the log live at a stable, whole-second timestamp so the
        # ordering checks are exact on every filesystem.
        self.now = int(time.time())

    # -- fixture files ----------------------------------------------------
    def path(self, name):
        return Path(self.tmp) / name

    def write_file(self, name, content, *, mtime=None):
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        path.write_bytes(content)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def log(self, name="run.log", lines=None, mtime=None):
        if lines is None:
            lines = LOG_LINES
        text = "\n".join(lines) + "\n"
        path = self.write_file(name, text, mtime=mtime)
        return path

    def frame(self, name="guest-09.png", mtime=None):
        if mtime is None:
            mtime = self.now
        return self.write_file(name, b"\x89PNG\r\n\x1a\n", mtime=mtime)

    def sha256(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    # -- rows and records -------------------------------------------------
    def click_row(self, **overrides):
        row = {
            "control": "settings-dock",
            "marker": MARKER,
            "click_line": CLICK_LINE,
            "marker_line": MARKER_LINE,
            "marker_epoch": self.now,
            "frame": "guest-09.png",
            "log_sha256": self.sha256(self.path("run.log")),
        }
        row.update(overrides)
        return row

    def evidence_gates(self, click_gate=None):
        gates = []
        for name in record.GATE_NAMES:
            evidence = self.write_file("evidence-%s.json" % name, b'{"ok": true}\n')
            gates.append(
                {"name": name, "outcome": "passed", "evidence": evidence.name}
            )
        if click_gate is not None:
            gates.append(click_gate)
        return gates

    def make_record(self, *, rows=None, click_outcome="passed", click=True, **overrides):
        click_gate = None
        if click:
            if rows is None and click_outcome != "not-run":
                rows = [self.click_row()]
            gate: dict = {
                "name": "click",
                "outcome": click_outcome,
                "evidence": "run.log",
            }
            if click_outcome != "not-run":
                gate["checks"] = rows
            click_gate = gate
        payload = {
            "schema": record.SCHEMA,
            "host_sha": HOST_COMMIT,
            "installed_from": [889, 907],
            "guest": {
                "name": "Canopy-Test-Plasma6",
                "resolution": "1920x1080",
                "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11",
            },
            "window_seconds": 1800,
            "gates": self.evidence_gates(click_gate),
            "not_observed": ["owner visual approval"],
        }
        payload.update(overrides)
        return payload

    def legacy_record(self):
        """A valid five-gate record, exactly as written before this gate."""
        return self.make_record(click=False)

    def verify(self, payload_or_path):
        if isinstance(payload_or_path, dict):
            path = self.path("record.json")
            path.write_text(json.dumps(payload_or_path), encoding="utf-8")
        else:
            path = Path(payload_or_path)
        return run_cli(["--verify", str(path)])

    def assert_refused(self, payload, fragment):
        code, out, err = self.verify(payload)
        self.assertEqual(code, 1, "record verified but should be refused")
        self.assertIn(fragment, err)
        self.assertNotIn("OK record=", out)
        return err


class ValidClickGate(ClickFixture):
    def test_valid_click_row_verifies(self):
        self.log()
        self.frame()
        code, out, err = self.verify(self.make_record())
        self.assertEqual(code, 0, err)
        self.assertIn("click=passed", out)
        self.assertIn("controls=1", out)
        self.assertIn("gates=6", out)
        self.assertNotIn("NOTE no click gate", out)

    def test_two_controls_in_one_log_verify(self):
        lines = [
            "CANOPY_SETTINGS_DOCK_PANEL_CONNECTED",
            "ACCEPTANCE_CLICK settings-dock",
            MARKER,
            "ACCEPTANCE_CLICK quick-controls-dock",
            "CLASSIC_OVERLAY_EVENT open overlay=quick_controls",
        ]
        self.log(lines=lines)
        self.frame()
        rows = [
            self.click_row(click_line=2, marker_line=3),
            self.click_row(
                control="quick-controls-dock",
                marker="CLASSIC_OVERLAY_EVENT open overlay=quick_controls",
                click_line=4,
                marker_line=5,
            ),
        ]
        code, out, err = self.verify(self.make_record(rows=rows))
        self.assertEqual(code, 0, err)
        self.assertIn("controls=2", out)

    def test_crlf_log_is_read_line_for_line(self):
        self.write_file("run.log", "\r\n".join(LOG_LINES) + "\r\n", mtime=self.now)
        self.frame()
        code, _, err = self.verify(self.make_record())
        self.assertEqual(code, 0, err)

    def test_marker_may_contain_equals_signs(self):
        lines = list(LOG_LINES) + ["overlay=settings rank= 4"]
        self.log(lines=lines)
        self.frame()
        row = self.click_row(marker="overlay=settings rank= 4", marker_line=len(lines))
        code, _, err = self.verify(self.make_record(rows=[row]))
        self.assertEqual(code, 0, err)


class ClickRowRefusals(ClickFixture):
    def test_missing_marker_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(marker="CLASSIC_OVERLAY_EVENT open overlay=facts")
        err = self.assert_refused(self.make_record(rows=[row]), "does not contain the marker")
        self.assertIn("marker_line 10", err)

    def test_marker_before_the_click_line_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(marker=BANNER, marker_line=2)
        err = self.assert_refused(
            self.make_record(rows=[row]),
            "before the click at line 9",
        )
        self.assertIn("is not evidence of that action", err)

    def test_marker_repeated_before_the_click_is_refused(self):
        # The marker is present after the click too, but the banner earlier in
        # the log is what a startup line would look like: still not evidence.
        lines = [BANNER] + list(LOG_LINES) + [BANNER]
        self.log(lines=lines)
        self.frame()
        row = self.click_row(marker=BANNER, marker_line=len(lines))
        self.assert_refused(
            self.make_record(rows=[row]), "already appears at line 1"
        )

    def test_marker_line_before_click_line_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(marker_line=5)
        self.assert_refused(
            self.make_record(rows=[row]), "does not follow click_line 9"
        )

    def test_marker_line_equal_to_click_line_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(click_line=MARKER_LINE, marker_line=MARKER_LINE)
        self.assert_refused(
            self.make_record(rows=[row]), "does not follow click_line 10"
        )

    def test_click_line_that_does_not_name_the_control_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(control="photos-dock")
        self.assert_refused(
            self.make_record(rows=[row]),
            "click_line 9 does not name the control",
        )

    def test_click_line_beyond_the_log_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(click_line=40, marker_line=41)
        self.assert_refused(
            self.make_record(rows=[row]), "click_line 40 is beyond the 10-line log"
        )

    def test_marker_line_beyond_the_log_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(marker_line=40)
        self.assert_refused(
            self.make_record(rows=[row]), "marker_line 40 is beyond the 10-line log"
        )

    def test_duplicate_control_rows_are_refused(self):
        self.log()
        self.frame()
        rows = [self.click_row(), self.click_row(marker_line=10)]
        self.assert_refused(
            self.make_record(rows=rows), "one row per verified control"
        )

    def test_row_without_a_frame_is_refused(self):
        self.log()
        row = self.click_row()
        row.pop("frame")
        self.assert_refused(self.make_record(rows=[row]), "has no frame path")

    def test_row_without_a_control_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row()
        row.pop("control")
        self.assert_refused(self.make_record(rows=[row]), "has no control name")

    def test_row_with_an_empty_marker_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(marker="  ")]), "has no marker"
        )

    def test_row_with_a_multiline_marker_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(marker=MARKER + "\n" + BANNER)]),
            "single line of log text",
        )

    def test_row_with_a_string_marker_line_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(marker_line="10")]),
            "is not a 1-based line number",
        )

    def test_row_with_a_boolean_click_line_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(click_line=True)]),
            "is not a 1-based line number",
        )

    def test_row_with_a_negative_marker_epoch_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(marker_epoch=-1)]),
            "is not a non-negative integer",
        )

    def test_row_that_is_not_an_object_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=["settings-dock"]), "click row 1 is not an object"
        )


class ClickEvidenceRefusals(ClickFixture):
    def test_sha256_mismatch_is_refused(self):
        self.log()
        self.frame()
        row = self.click_row(log_sha256="0" * 64)
        err = self.assert_refused(
            self.make_record(rows=[row]), "log_sha256"
        )
        self.assertIn("does not match", err)

    def test_sha256_must_be_64_hex_characters(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[self.click_row(log_sha256="deadbeef")]),
            "is not 64 hex characters",
        )

    def test_sha256_of_a_different_log_is_refused(self):
        self.log()
        self.log(name="other.log", lines=["nothing here"])
        self.frame()
        row = self.click_row(log_sha256=self.sha256(self.path("other.log")))
        self.assert_refused(self.make_record(rows=[row]), "does not match")

    def test_frame_older_than_the_marker_is_refused(self):
        self.log(mtime=self.now)
        self.frame(mtime=self.now - 60)
        err = self.assert_refused(
            self.make_record(), "frame 'guest-09.png' predates the marker"
        )
        self.assertIn("marker at %d" % self.now, err)

    def test_frame_written_after_the_marker_verifies(self):
        self.log(mtime=self.now)
        self.frame(mtime=self.now + 60)
        code, _, err = self.verify(self.make_record())
        self.assertEqual(code, 0, err)

    def test_missing_frame_is_refused(self):
        self.log()
        self.assert_refused(
            self.make_record(rows=[self.click_row()]), "frame 'guest-09.png' does not exist"
        )

    def test_frame_that_is_a_directory_is_refused(self):
        self.log()
        self.path("guest-09.png").mkdir()
        self.assert_refused(self.make_record(), "is not a regular file")

    def test_marker_epoch_after_the_log_last_write_is_refused(self):
        self.log(mtime=self.now - 120)
        self.frame(mtime=self.now + 60)
        self.assert_refused(
            self.make_record(), "is after the log's last write"
        )

    def test_marker_epoch_outside_the_observation_window_is_refused(self):
        self.log(mtime=self.now)
        self.frame(mtime=self.now + 60)
        payload = self.make_record(window_seconds=30)
        payload["gates"][-1]["checks"][0]["marker_epoch"] = self.now - 300
        self.assert_refused(payload, "observation window")

    def test_missing_click_log_is_refused(self):
        self.log()
        self.frame()
        payload = self.make_record()
        payload["gates"][-1]["evidence"] = "never-written.log"
        err = self.assert_refused(payload, "does not exist")
        self.assertIn("gate 'click' evidence 'never-written.log'", err)

    def test_passed_click_gate_without_rows_is_refused(self):
        self.log()
        self.frame()
        self.assert_refused(
            self.make_record(rows=[]), "claims passed but has no verified control row"
        )


class GateShapeAndCompatibility(ClickFixture):
    def test_record_without_the_click_gate_still_verifies(self):
        code, out, err = self.verify(self.legacy_record())
        self.assertEqual(code, 0, err)
        self.assertIn("gates=5", out)
        self.assertIn("click=not-run", out)
        self.assertIn("controls=0", out)
        self.assertIn("NOTE no click gate", out)
        self.assertIn("no control is evidenced as clicked", out)

    def test_not_run_click_gate_verifies_and_is_not_a_pass(self):
        code, out, err = self.verify(self.make_record(click_outcome="not-run"))
        self.assertEqual(code, 0, err)
        self.assertIn("click=not-run", out)
        self.assertNotIn("click=passed", out)

    def test_not_run_click_gate_carrying_rows_is_refused(self):
        self.log()
        self.frame()
        payload = self.make_record(click_outcome="not-run")
        payload["gates"][-1]["checks"] = [self.click_row()]
        self.assert_refused(payload, "claims not-run but carries 1 control row")

    def test_failed_click_gate_with_no_rows_verifies(self):
        self.log()
        self.frame()
        payload = self.make_record(click_outcome="failed", rows=[])
        code, out, err = self.verify(payload)
        self.assertEqual(code, 0, err)
        self.assertIn("click=failed", out)

    def test_all_not_run_record_without_click_still_notes_the_run(self):
        payload = self.legacy_record()
        payload["gates"] = [
            {"name": name, "outcome": "not-run", "evidence": None}
            for name in record.GATE_NAMES
        ]
        code, out, err = self.verify(payload)
        self.assertEqual(code, 0, err)
        self.assertIn("did not happen", out)
        self.assertIn("click=not-run", out)

    def test_duplicate_click_gate_is_refused(self):
        self.log()
        self.frame()
        payload = self.make_record()
        duplicate = {
            "name": "click",
            "outcome": "not-run",
            "evidence": None,
        }
        payload["gates"].append(duplicate)
        self.assert_refused(payload, "gate 'click' appears 2 times")

    def test_click_gate_also_in_not_observed_is_refused(self):
        self.log()
        self.frame()
        payload = self.make_record(not_observed=["click"])
        self.assert_refused(payload, "claims passed but is also listed in not_observed")

    def test_unknown_gate_is_still_refused(self):
        self.log()
        self.frame()
        payload = self.make_record()
        payload["gates"].append({"name": "visual_gate", "outcome": "not-run"})
        self.assert_refused(payload, "is not one of the five gates")


class WriterCli(ClickFixture):
    def base_argv(self, path):
        parent = Path(path).parent
        parent.mkdir(parents=True, exist_ok=True)
        log = parent / "run.log"
        log.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")
        os.utime(log, (self.now, self.now))
        frame = parent / "guest-09.png"
        frame.write_bytes(b"\x89PNG\r\n\x1a\n")
        os.utime(frame, (self.now + 60, self.now + 60))
        gates = []
        for name in record.GATE_NAMES:
            evidence = parent / ("w-%s.json" % name)
            evidence.write_bytes(b"{}")
            gates.extend(["--gate", "%s=passed:%s" % (name, evidence.name)])
        return [
            "--write", str(path),
            "--host-sha", HOST_COMMIT,
            "--guest-name", "Canopy-Test-Plasma6",
            "--guest-resolution", "1920x1080",
            "--guest-os", "Ubuntu 26.04 LTS",
            "--window-seconds", "1800",
            "--pull", "889",
        ] + gates

    def click_arg(self, **overrides):
        values = {
            "control": "settings-dock",
            "marker": MARKER,
            "click-line": str(CLICK_LINE),
            "marker-line": str(MARKER_LINE),
            "marker-epoch": str(self.now),
            "frame": "guest-09.png",
        }
        values.update(overrides)
        return ";".join("%s=%s" % item for item in values.items())

    def test_write_click_gate_fills_the_log_hash_and_verifies(self):
        self.log()
        self.frame()
        path = self.path("out/record.json")
        argv = self.base_argv(path) + [
            "--gate", "click=passed:run.log",
            "--click", self.click_arg(),
        ]
        code, out, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        payload = json.loads(path.read_text(encoding="utf-8"))
        click_gate = payload["gates"][-1]
        self.assertEqual(click_gate["name"], "click")
        self.assertEqual(click_gate["outcome"], "passed")
        self.assertEqual(
            click_gate["checks"][0]["log_sha256"],
            self.sha256(self.path("out/run.log")),
        )
        self.assertIn("click=passed", out)

        code, out, err = run_cli(["--verify", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("controls=1", out)

    def test_write_refuses_a_click_row_whose_marker_is_absent(self):
        self.log()
        self.frame()
        path = self.path("refused.json")
        argv = self.base_argv(path) + [
            "--gate", "click=passed:run.log",
            "--click", self.click_arg(marker="CLASSIC_OVERLAY_EVENT open overlay=facts"),
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 1)
        self.assertFalse(path.exists())
        self.assertIn("does not contain the marker", err)
        self.assertIn("record not written", err)

    def test_write_requires_a_click_gate_for_click_rows(self):
        self.log()
        self.frame()
        path = self.path("no-gate.json")
        argv = self.base_argv(path) + ["--click", self.click_arg()]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertFalse(path.exists())
        self.assertIn("--click rows need --gate click=passed:LOGFILE", err)

    def test_write_refuses_click_rows_on_a_not_run_click_gate(self):
        self.log()
        self.frame()
        path = self.path("not-run.json")
        argv = self.base_argv(path) + [
            "--gate", "click=not-run",
            "--click", self.click_arg(),
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertIn("need the click gate to be passed", err)

    def test_write_refuses_a_click_row_missing_a_field(self):
        self.log()
        self.frame()
        path = self.path("missing-field.json")
        argv = self.base_argv(path) + [
            "--gate", "click=passed:run.log",
            "--click", "control=settings-dock;marker=%s" % MARKER,
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertIn("missing click-line", err)

    def test_write_refuses_an_unknown_click_field(self):
        self.log()
        self.frame()
        path = self.path("unknown-field.json")
        argv = self.base_argv(path) + [
            "--gate", "click=passed:run.log",
            "--click", self.click_arg() + ";screenshot=guest-09.png",
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertIn("unknown field 'screenshot'", err)

    def test_write_refuses_a_non_integer_line_number(self):
        self.log()
        self.frame()
        path = self.path("bad-line.json")
        argv = self.base_argv(path) + [
            "--gate", "click=passed:run.log",
            "--click", self.click_arg(**{"click-line": "nine"}),
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertIn("is not a non-negative integer", err)

    def test_write_without_click_rows_writes_a_legacy_shaped_record(self):
        self.log()
        self.frame()
        path = self.path("legacy.json")
        code, _, err = run_cli(self.base_argv(path))
        self.assertEqual(code, 0, err)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([gate["name"] for gate in payload["gates"]], list(record.GATE_NAMES))
        code, out, err = run_cli(["--verify", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("click=not-run", out)


if __name__ == "__main__":
    unittest.main()
