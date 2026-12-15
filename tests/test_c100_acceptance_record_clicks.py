"""Contract tests for the optional ``click`` gate of acceptance_record.py.

A panel can render four plausible rows while the control that should have
opened it was never pressed; a screenshot cannot tell that apart from success.
These 48 labelled rows pin the properties that make the gate worth having:

* a click row is valid only when its marker appears in the log, at the cited
  line, after the cited click line, with a frame no older than the marker and
  a log hash matching the file;
* a marker that already appeared before the click (a startup banner) is not
  evidence of the click and is refused;
* a record written before this gate existed still verifies, reported as
  ``click=not-run`` rather than an invented pass.

The rows are executed by ``run_cases`` in the counted
``tests/test_c100_acceptance_clicks_support.py`` module: each row gets a fresh
setUp and an individually labelled ``subTest``.  The same assertions each
scenario had as its own method are preserved in its ``check`` callable.

Every fixture is synthetic, under a temporary directory. No guest, VM, Qt
binary, network or real capture is touched.

Run: python -m unittest tests.test_c100_acceptance_record_clicks -v
"""
import hashlib
import io, json, os, shutil, tempfile, time, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.qa import acceptance_record as record
from tests.test_c100_acceptance_clicks_support import run_cases

# A commit id, not a recorded digest of any file, so the pin inventory has
# nothing to audit here.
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


def _gates(t, click=None):
    gs = [{"name": n, "outcome": "passed",
           "evidence": t.write_file("evidence-%s.json" % n, b'{"ok": true}\n').name}
          for n in record.GATE_NAMES]
    if click is not None:
        gs.append(click)
    return gs


def _row(t, **over):
    r = {"control": "settings-dock", "marker": MARKER, "click_line": CLICK_LINE,
         "marker_line": MARKER_LINE, "marker_epoch": t.now,
         "frame": "guest-09.png", "log_sha256": t.sha256(t.path("run.log"))}
    r.update(over)
    return r


def _rec(t, rows=None, outcome="passed", click=True, **over):
    gate = None
    if click:
        gate = {"name": "click", "outcome": outcome, "evidence": "run.log"}
        if outcome != "not-run":
            gate["checks"] = [_row(t)] if rows is None else rows
    p = {"schema": record.SCHEMA, "host_sha": HOST_COMMIT, "built_from": "guest: cmake --build build --target canopy-classic",
         "installed_from": [889, 907],
         "guest": {"name": "Canopy-Test-Plasma6", "resolution": "1920x1080",
                   "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11"},
         "window_seconds": 1800, "gates": _gates(t, gate),
         "not_observed": ["owner visual approval"]}
    p.update(over)
    return p


def _argv(t, path, *extra):
    p = t.path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    l = p.parent / "run.log"
    l.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")
    os.utime(l, (t.now, t.now))
    f = p.parent / "guest-09.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n")
    os.utime(f, (t.now + 60, t.now + 60))
    gs = []
    for n in record.GATE_NAMES:
        (p.parent / ("w-%s.json" % n)).write_bytes(b"{}")
        gs += ["--gate", "%s=passed:w-%s.json" % (n, n)]
    return ["--write", str(p), "--host-sha", HOST_COMMIT,
            "--guest-name", "Canopy-Test-Plasma6", "--guest-resolution", "1920x1080",
            "--guest-os", "Ubuntu 26.04 LTS", "--window-seconds", "1800",
            "--pull", "889", "--built-from", "guest: cmake --build build --target canopy-classic", "--not-observed", "owner visual approval"] + gs + list(extra)


def _clickarg(t, **over):
    v = {"control": "settings-dock", "marker": MARKER, "click-line": str(CLICK_LINE),
         "marker-line": str(MARKER_LINE), "marker-epoch": str(t.now),
         "frame": "guest-09.png"}
    v.update(over)
    return ";".join("%s=%s" % i for i in v.items())


class ClickFixture(unittest.TestCase):
    """Temporary log, frame and record primitives shared by every row."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="canopy-click-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.now = int(time.time())

    def path(self, name):
        return Path(self.tmp) / name

    def write_file(self, name, content, *, mtime=None):
        p = self.path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def log(self, name="run.log", lines=None, mtime=None):
        return self.write_file(name, "\n".join(LOG_LINES if lines is None else lines) + "\n", mtime=mtime)

    def frame(self, name="guest-09.png", mtime=None):
        return self.write_file(name, b"\x89PNG\r\n\x1a\n", mtime=self.now if mtime is None else mtime)

    def sha256(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def verify(self, payload):
        p = self.path("record.json")
        p.write_text(json.dumps(payload), encoding="utf-8")
        return run_cli(["--verify", str(p)])

    def assert_refused(self, payload, fragment):
        code, out, err = self.verify(payload)
        self.assertEqual(code, 1, "record verified but should be refused")
        self.assertIn(fragment, err)
        self.assertNotIn("OK record=", out)
        return err


VALID_CASES = [
    ("test_valid_click_row_verifies",
     lambda t: (t.log(), t.frame(), t.verify(_rec(t)))[2],
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("click=passed", p[1]),
                   t.assertIn("controls=1", p[1]), t.assertIn("gates=6", p[1]),
                   t.assertNotIn("NOTE no click gate", p[1]))),
    ("test_two_controls_in_one_log_verify",
     lambda t: (t.log(lines=["CANOPY_SETTINGS_DOCK_PANEL_CONNECTED",
                             "ACCEPTANCE_CLICK settings-dock", MARKER,
                             "ACCEPTANCE_CLICK quick-controls-dock",
                             "CLASSIC_OVERLAY_EVENT open overlay=quick_controls"]),
                t.frame(),
                t.verify(_rec(t, rows=[_row(t, click_line=2, marker_line=3),
                                       _row(t, control="quick-controls-dock",
                                            marker="CLASSIC_OVERLAY_EVENT open overlay=quick_controls",
                                            click_line=4, marker_line=5)])))[2],
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("controls=2", p[1]))),
    ("test_crlf_log_is_read_line_for_line",
     lambda t: (t.write_file("run.log", "\r\n".join(LOG_LINES) + "\r\n", mtime=t.now),
                t.frame(), t.verify(_rec(t)))[2],
     lambda t, p: t.assertEqual(p[0], 0, p[2])),
    ("test_marker_may_contain_equals_signs",
     lambda t: (t.log(lines=LOG_LINES + ["overlay=settings rank= 4"]), t.frame(),
                t.verify(_rec(t, rows=[_row(t, marker="overlay=settings rank= 4",
                                            marker_line=len(LOG_LINES) + 1)])))[2],
     lambda t, p: t.assertEqual(p[0], 0, p[2])),
]

ROW_REFUSAL_CASES = [
    ("test_missing_marker_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker="CLASSIC_OVERLAY_EVENT open overlay=facts")]))[2],
     lambda t, p: t.assertIn("marker_line 10", t.assert_refused(p, "does not contain the marker"))),
    ("test_marker_before_the_click_line_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker=BANNER, marker_line=2)]))[2],
     lambda t, p: t.assertIn("is not evidence of that action", t.assert_refused(p, "before the click at line 9"))),
    ("test_marker_repeated_before_the_click_is_refused",
     lambda t: (t.log(lines=[BANNER] + list(LOG_LINES) + [BANNER]), t.frame(),
                _rec(t, rows=[_row(t, marker=BANNER, marker_line=len(LOG_LINES) + 2)]))[2],
     lambda t, p: t.assert_refused(p, "already appears at line 1")),
    ("test_marker_line_before_click_line_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker_line=5)]))[2],
     lambda t, p: t.assert_refused(p, "does not follow click_line 9")),
    ("test_marker_line_equal_to_click_line_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, click_line=MARKER_LINE, marker_line=MARKER_LINE)]))[2],
     lambda t, p: t.assert_refused(p, "does not follow click_line 10")),
    ("test_click_line_that_does_not_name_the_control_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, control="photos-dock")]))[2],
     lambda t, p: t.assert_refused(p, "click_line 9 does not name the control")),
    ("test_click_line_beyond_the_log_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, click_line=40, marker_line=41)]))[2],
     lambda t, p: t.assert_refused(p, "click_line 40 is beyond the 10-line log")),
    ("test_marker_line_beyond_the_log_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker_line=40)]))[2],
     lambda t, p: t.assert_refused(p, "marker_line 40 is beyond the 10-line log")),
    ("test_duplicate_control_rows_are_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t), _row(t, marker_line=10)]))[2],
     lambda t, p: t.assert_refused(p, "one row per verified control")),
    ("test_row_without_a_frame_is_refused",
     lambda t: (t.log(), _rec(t, rows=[{k: v for k, v in _row(t).items() if k != "frame"}]))[1],
     lambda t, p: t.assert_refused(p, "has no frame path")),
    ("test_row_without_a_control_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[{k: v for k, v in _row(t).items() if k != "control"}]))[2],
     lambda t, p: t.assert_refused(p, "has no control name")),
    ("test_row_with_an_empty_marker_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker="  ")]))[2],
     lambda t, p: t.assert_refused(p, "has no marker")),
    ("test_row_with_a_multiline_marker_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker=MARKER + "\n" + BANNER)]))[2],
     lambda t, p: t.assert_refused(p, "single line of log text")),
    ("test_row_with_a_string_marker_line_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker_line="10")]))[2],
     lambda t, p: t.assert_refused(p, "is not a 1-based line number")),
    ("test_row_with_a_boolean_click_line_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, click_line=True)]))[2],
     lambda t, p: t.assert_refused(p, "is not a 1-based line number")),
    ("test_row_with_a_negative_marker_epoch_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, marker_epoch=-1)]))[2],
     lambda t, p: t.assert_refused(p, "is not a non-negative integer")),
    ("test_row_that_is_not_an_object_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=["settings-dock"]))[2],
     lambda t, p: t.assert_refused(p, "click row 1 is not an object")),
]

EVIDENCE_CASES = [
    ("test_sha256_mismatch_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, log_sha256="0" * 64)]))[2],
     lambda t, p: t.assertIn("does not match", t.assert_refused(p, "log_sha256"))),
    ("test_sha256_must_be_64_hex_characters",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[_row(t, log_sha256="deadbeef")]))[2],
     lambda t, p: t.assert_refused(p, "is not 64 hex characters")),
    ("test_sha256_of_a_different_log_is_refused",
     lambda t: (t.log(), t.log(name="other.log", lines=["nothing here"]), t.frame(),
                _rec(t, rows=[_row(t, log_sha256=t.sha256(t.path("other.log")))]))[3],
     lambda t, p: t.assert_refused(p, "does not match")),
    ("test_frame_older_than_the_marker_is_refused",
     lambda t: (t.log(mtime=t.now), t.frame(mtime=t.now - 60), _rec(t))[2],
     lambda t, p: t.assertIn("marker at %d" % t.now,
                            t.assert_refused(p, "frame 'guest-09.png' predates the marker"))),
    ("test_frame_written_after_the_marker_verifies",
     lambda t: (t.log(mtime=t.now), t.frame(mtime=t.now + 60), t.verify(_rec(t)))[2],
     lambda t, p: t.assertEqual(p[0], 0, p[2])),
    ("test_missing_frame_is_refused",
     lambda t: (t.log(), _rec(t))[1],
     lambda t, p: t.assert_refused(p, "frame 'guest-09.png' does not exist")),
    ("test_frame_that_is_a_directory_is_refused",
     lambda t: (t.log(), t.path("guest-09.png").mkdir(), _rec(t))[2],
     lambda t, p: t.assert_refused(p, "is not a regular file")),
    ("test_marker_epoch_after_the_log_last_write_is_refused",
     lambda t: (t.log(mtime=t.now - 120), t.frame(mtime=t.now + 60), _rec(t))[2],
     lambda t, p: t.assert_refused(p, "is after the log's last write")),
    ("test_marker_epoch_outside_the_observation_window_is_refused",
     lambda t: (t.log(mtime=t.now), t.frame(mtime=t.now + 60),
                (p := _rec(t, window_seconds=30), p["gates"][-1]["checks"][0].update(marker_epoch=t.now - 300), p)[2])[2],
     lambda t, p: t.assert_refused(p, "observation window")),
    ("test_missing_click_log_is_refused",
     lambda t: (t.log(), t.frame(), (p := _rec(t), p["gates"][-1].update(evidence="never-written.log"), p)[2])[2],
     lambda t, p: t.assertIn("gate 'click' evidence 'never-written.log'",
                            t.assert_refused(p, "does not exist"))),
    ("test_passed_click_gate_without_rows_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, rows=[]))[2],
     lambda t, p: t.assert_refused(p, "claims passed but has no verified control row")),
]

SHAPE_CASES = [
    ("test_record_without_the_click_gate_still_verifies",
     lambda t: t.verify(_rec(t, click=False)),
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("gates=5", p[1]),
                   t.assertIn("click=not-run", p[1]), t.assertIn("controls=0", p[1]),
                   t.assertIn("NOTE no click gate", p[1]),
                   t.assertIn("no control is evidenced as clicked", p[1]))),
    ("test_not_run_click_gate_verifies_and_is_not_a_pass",
     lambda t: t.verify(_rec(t, outcome="not-run")),
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("click=not-run", p[1]),
                   t.assertNotIn("click=passed", p[1]))),
    ("test_not_run_click_gate_carrying_rows_is_refused",
     lambda t: (t.log(), t.frame(), (p := _rec(t, outcome="not-run"), p["gates"][-1].update(checks=[_row(t)]), p)[2])[2],
     lambda t, p: t.assert_refused(p, "claims not-run but carries 1 control row")),
    ("test_failed_click_gate_with_no_rows_verifies",
     lambda t: t.verify(_rec(t, outcome="failed", rows=[])),
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("click=failed", p[1]))),
    ("test_all_not_run_record_without_click_still_notes_the_run",
     lambda t: t.verify({**_rec(t, click=False),
                         "gates": [{"name": n, "outcome": "not-run", "evidence": None}
                                   for n in record.GATE_NAMES]}),
     lambda t, p: (t.assertEqual(p[0], 0, p[2]), t.assertIn("did not happen", p[1]),
                   t.assertIn("click=not-run", p[1]))),
    ("test_duplicate_click_gate_is_refused",
     lambda t: (t.log(), t.frame(), (p := _rec(t), p["gates"].append({"name": "click", "outcome": "not-run", "evidence": None}), p)[2])[2],
     lambda t, p: t.assert_refused(p, "gate 'click' appears 2 times")),
    ("test_click_gate_also_in_not_observed_is_refused",
     lambda t: (t.log(), t.frame(), _rec(t, not_observed=["click"]))[2],
     lambda t, p: t.assert_refused(p, "claims passed but is also listed in not_observed")),
    ("test_unknown_gate_is_still_refused",
     lambda t: (t.log(), t.frame(), (p := _rec(t), p["gates"].append({"name": "visual_gate", "outcome": "not-run"}), p)[2])[2],
     lambda t, p: t.assert_refused(p, "is not one of the five gates")),
]

WRITER_CASES = [
    ("test_write_click_gate_fills_the_log_hash_and_verifies",
     lambda t: _argv(t, "out/record.json", "--gate", "click=passed:run.log",
                     "--click", _clickarg(t)),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 0, c[2]),
                   t.assertEqual((g := json.loads(t.path("out/record.json").read_text(encoding="utf-8"))["gates"][-1])["name"], "click"),
                   t.assertEqual(g["outcome"], "passed"),
                   t.assertEqual(g["checks"][0]["log_sha256"], t.sha256(t.path("out/run.log"))),
                   t.assertIn("click=passed", c[1]),
                   t.assertEqual((v := run_cli(["--verify", str(t.path("out/record.json"))]))[0], 0, v[2]),
                   t.assertIn("controls=1", v[1]))),
    ("test_write_refuses_a_click_row_whose_marker_is_absent",
     lambda t: _argv(t, "refused.json", "--gate", "click=passed:run.log",
                     "--click", _clickarg(t, marker="CLASSIC_OVERLAY_EVENT open overlay=facts")),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 1),
                   t.assertFalse(t.path("refused.json").exists()),
                   t.assertIn("does not contain the marker", c[2]),
                   t.assertIn("record not written", c[2]))),
    ("test_write_requires_a_click_gate_for_click_rows",
     lambda t: _argv(t, "no-gate.json", "--click", _clickarg(t)),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 2),
                   t.assertFalse(t.path("no-gate.json").exists()),
                   t.assertIn("--click rows need --gate click=passed:LOGFILE", c[2]))),
    ("test_write_refuses_click_rows_on_a_not_run_click_gate",
     lambda t: _argv(t, "not-run.json", "--gate", "click=not-run", "--click", _clickarg(t)),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 2),
                   t.assertIn("need the click gate to be passed", c[2]))),
    ("test_write_refuses_a_click_row_missing_a_field",
     lambda t: _argv(t, "missing-field.json", "--gate", "click=passed:run.log",
                     "--click", "control=settings-dock;marker=%s" % MARKER),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 2),
                   t.assertIn("missing click-line", c[2]))),
    ("test_write_refuses_an_unknown_click_field",
     lambda t: _argv(t, "unknown-field.json", "--gate", "click=passed:run.log",
                     "--click", _clickarg(t) + ";screenshot=guest-09.png"),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 2),
                   t.assertIn("unknown field 'screenshot'", c[2]))),
    ("test_write_refuses_a_non_integer_line_number",
     lambda t: _argv(t, "bad-line.json", "--gate", "click=passed:run.log",
                     "--click", _clickarg(t, **{"click-line": "nine"})),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 2),
                   t.assertIn("is not a non-negative integer", c[2]))),
    ("test_write_without_click_rows_writes_a_legacy_shaped_record",
     lambda t: _argv(t, "legacy.json"),
     lambda t, a: (t.assertEqual((c := run_cli(a))[0], 0, c[2]),
                   t.assertEqual([g["name"] for g in json.loads(t.path("legacy.json").read_text(encoding="utf-8"))["gates"]], list(record.GATE_NAMES)),
                   t.assertEqual((v := run_cli(["--verify", str(t.path("legacy.json"))]))[0], 0, v[2]),
                   t.assertIn("click=not-run", v[1]))),
]


class ValidClickGate(ClickFixture):
    def test_valid_gate_rows(self):
        run_cases(self, VALID_CASES)


class ClickRowRefusals(ClickFixture):
    def test_click_row_refusals(self):
        run_cases(self, ROW_REFUSAL_CASES)


class ClickEvidenceRefusals(ClickFixture):
    def test_click_evidence_refusals(self):
        run_cases(self, EVIDENCE_CASES)


class GateShapeAndCompatibility(ClickFixture):
    def test_gate_shape_and_compatibility(self):
        run_cases(self, SHAPE_CASES)


class WriterCli(ClickFixture):
    def test_writer_cli_rows(self):
        run_cases(self, WRITER_CASES)


if __name__ == "__main__":
    unittest.main()
