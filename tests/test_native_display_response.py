'CI-visible mirror of the additive #758 KWin/KScreen successor seam.\n\nSYNTHETIC decision logic only. The merged ``DisplayEvent.changes`` contract is\nimported, never duplicated. No Qt import, no compositor, no monitor, no socket,\nno polling, no timer, no thread, no compiled consumer and no native-runtime\nclaim is made here.\n'; import hashlib; import unittest; from pathlib import Path; from canopy_features.dock import display_geometry_contract, display_change_response; from canopy_features.dock.display_change_response import DisplayChangeResponse, DisplayEvent, MAX_CHANGES; from canopy_features.dock.native_display_geometry_mirror import APPROVED, APPROVED_DOCK_GEOMETRY, GeometryContractError, assert_approved, geometry_status, merged_dock_bounds_ok, parse_theme_geometry; from canopy_features.dock.native_display_response import ALLOWED_SOURCES, NativeDisplayResponse; ROOT = Path(__file__).resolve().parents[1]
MERGED_SHA256 = {
    "canopy_features/dock/display_change_response.py": "99f8dcd2f8ea25cf829dd153fdbce02fe9e611960c42c13ad86d479b4f297856",
    # Pin refreshed by tools/qa/pin_refresh.py: T-RC28 reconciled
    # display_geometry_contract.py from stale 88/12 to approved 96/14; raw
    # sha256 recomputed from carrier head b486312c; integrator must recompute
    # at merge head
    "canopy_features/dock/display_geometry_contract.py": "5fa077cb5b6af270b5fa4e427a488e57399ffe9d921c7e83b9b45a590370cea6",
    "canopy_features/dock/display_scaling_contract.py": "a1b67e2865142b009f760a1243f3d4d1306f10a3d98fa5fa255e0a981ef6010f",
    "canopy_features/quick_controls/native_display_contract.py": "921ab64eaea12920d517948985328ccf8ec39e358b7d70b4e00f11c2b0f81f6e",
    # Pin recomputed from the merged main.cpp bytes after carrying trunk
    # 47582c0c; no display, geometry, QML or approved-art byte changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Line-ending normalization of
    # main.cpp to LF removes inherited CRLF debt; both digests recomputed from
    # the committed bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Authorized #871 pin refresh:
    # the terminal status fixture now asserts the authorized requested
    # semantics; no visual, token or geometry line changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Authorized #871 pin refresh:
    # the present-terminal fixture now keeps its process alive with a shell
    # builtin instead of missing coreutils sleep; no visual, token or geometry
    # line changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Authorized #871 pin refresh:
    # the present-terminal fixture now uses an absolute interpreter for its
    # observation window; no visual, token or geometry line changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Carried the EWMH active-window
    # read-back onto the live integration tip; prototype/classic/main.cpp now
    # carries the observer and the focused-line detail, so its file and
    # git-blob digests moved.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp self-test
    # expectations moved to the canonical saved disclosure and the published
    # argv-resolver settings gate, so the recorded main.cpp digests must
    # follow the source commit.
    # Pin refreshed by tools/qa/pin_refresh.py: Stage 2 source commit moved
    # main.cpp bytes and the LauncherOverlay search branch; digests are
    # recomputed from the committed head, and the projected QML half changed
    # only in the nonvisual search-order branch.
    # Pin refreshed by tools/qa/pin_refresh.py: window-activation fixture bridge
    # changes main.cpp; recompute its byte pin against merged trunk
    "prototype/classic/main.cpp": "57ffadb5b07bb6016d048781831f74eac0be383c9abdde5add7d5cdb5c255cc1",
    "tests/test_native_display_contract.py": "440118874a8c53a8817d2f161101b97d5e717b1eb1a1e9b6c0f4cd3e15e24432",
    "scratch/native_host_wiring/canonical_vectors.json": "0898e5748a54238244561e176300ee52d564ce8baae88dd704683adebc424d97",
    "docs/NATIVE_DISPLAY_RESPONSE.md": "ad44c3db448ded7285eba16e9a38106ca7e3702ad715aa0dfa269a922c343b31",
}
APPROVED_QML = 'import QtQuick\nItem {\n    readonly property int barHeight: 32\n    readonly property int dockSize: 96\n    readonly property int dockPadding: 14\n    readonly property int dockSpacing: 7\n}\n'
def _kscreen(*outputs): return {'source': 'kscreen.configChanged', 'outputs': list(outputs)}
def _out(connector, width=1920, height=1080, scale=1.0, primary=False): return {'connector': connector, 'width': width, 'height': height, 'scale': scale, 'primary': primary}
class NativePayloadTests(unittest.TestCase):
    def _check_test_kscreen_snapshot_is_relayout_resolution_changed(self): adapter = NativeDisplayResponse(); plan = adapter.handle_native_change(_kscreen(_out('eDP-1', primary=True))); self.assertEqual((plan.kind, plan.reason, plan.size), ('relayout', 'resolution_changed', (1200, 750))); self.assertEqual(adapter.last_changes, (('connect', 'eDP-1'),)); self.assertIsInstance(adapter.response, DisplayChangeResponse)
    def _check_test_duplicate_snapshot_is_no_op_unchanged(self): adapter = NativeDisplayResponse(); payload = _kscreen(_out('eDP-1', primary=True)); self.assertEqual(adapter.handle_native_change(payload).kind, 'relayout'); seen = []; adapter.response.subscribe(seen.append); repeat = adapter.handle_native_change(payload); self.assertEqual((repeat.kind, repeat.reason), ('no_op', 'unchanged')); self.assertEqual(seen, []); self.assertEqual(adapter.last_changes, (('connect', 'eDP-1'),))
    def _check_test_secondary_attach_and_detach_use_changes(self): adapter = NativeDisplayResponse(); primary = _out('eDP-1', primary=True); secondary = _out('HDMI-1'); adapter.handle_native_change(_kscreen(primary)); attached = adapter.handle_native_change(_kscreen(primary, secondary)); self.assertEqual((attached.kind, attached.reason), ('relayout', 'connect')); self.assertEqual(adapter.last_changes, (('connect', 'HDMI-1'),)); detached = adapter.handle_native_change(_kscreen(primary)); self.assertEqual((detached.kind, detached.reason), ('relayout', 'disconnect')); self.assertEqual(adapter.last_changes, (('disconnect', 'HDMI-1'),))
    def _check_test_primary_detach_with_survivor_is_relayout_disconnect(self): adapter = NativeDisplayResponse(); adapter.handle_native_change(_kscreen(_out('eDP-1', primary=True), _out('HDMI-1', 2560, 1440))); plan = adapter.handle_native_change(_kscreen(_out('HDMI-1', 2560, 1440, primary=True))); self.assertEqual((plan.kind, plan.reason), ('relayout', 'disconnect')); self.assertEqual(adapter.last_changes, (('disconnect', 'eDP-1'), ('primary_changed', 'HDMI-1'))); self.assertEqual(plan.size, (1200, 750))
    def _check_test_last_monitor_removal_is_suspend_no_display(self): adapter = NativeDisplayResponse(); adapter.handle_native_change(_kscreen(_out('eDP-1', primary=True))); plan = adapter.handle_native_change(_kscreen()); self.assertEqual((plan.kind, plan.reason), ('suspend', 'no_display')); self.assertEqual(adapter.last_changes, (('disconnect', 'eDP-1'),)); self.assertEqual(plan.size, (1200, 750))
    def _check_test_qt_dpi_delegates_to_merged_dpi_handler(self): adapter = NativeDisplayResponse(); payload = {'source': 'qt.logicalDpiChanged', 'connector': 'eDP-1', 'width': 1920, 'height': 1080, 'scale': 1.5}; plan = adapter.handle_native_change(payload); self.assertEqual((plan.kind, plan.reason), ('relayout', 'logical_dpi_changed')); self.assertEqual(plan.size, (1200, 720)); self.assertEqual(adapter.last_changes, ()); repeat = adapter.handle_native_change(payload); self.assertEqual((repeat.kind, repeat.reason), ('no_op', 'unchanged'))
    def _check_test_scale_only_change_stays_logical_size_unchanged(self): adapter = NativeDisplayResponse(); adapter.handle_native_change(_kscreen(_out('eDP-1', primary=True))); plan = adapter.handle_native_change(_kscreen(_out('eDP-1', 3840, 2160, scale=2.0, primary=True))); self.assertEqual((plan.kind, plan.reason), ('no_op', 'logical_size_unchanged')); self.assertEqual(plan.size, (1200, 750)); self.assertEqual(adapter.last_changes, ())
    def _check_test_malformed_payloads_are_hold_invalid_event(self):
        hostile = (None, True, 42, 'kscreen.configChanged', object(), {'source': frozenset({'kscreen.configChanged'})}, {'source': 'xrandr.poll', 'outputs': []}, {'source': 'kscreen.configChanged', 'outputs': 'eDP-1'}, {'source': 'kscreen.configChanged', 'outputs': [{'connector': '../eDP-1', 'width': 1920, 'height': 1080, 'scale': 1.0, 'primary': True}]}, {'source': 'kscreen.configChanged', 'outputs': [_out('eDP-1', primary=True), _out('eDP-1')]}, {'source': 'kscreen.configChanged', 'outputs': [_out('eDP-1', width=True, primary=True)]}, {'source': 'qt.logicalDpiChanged', 'connector': 'eDP-1', 'width': 1920, 'height': 1080, 'scale': 5.0}, {'source': 'kwin.screensChanged', 'screens': ['eDP-1'], 'primary': 'HDMI-1', 'width': 1920, 'height': 1080})
        for payload in hostile:
            with self.subTest(payload=repr(payload)[:70]): adapter = NativeDisplayResponse(); adapter.handle_native_change(_kscreen(_out('eDP-1', primary=True))); remembered = tuple((record.connector for record in adapter._previous or ())); plan = adapter.handle_native_change(payload); self.assertEqual((plan.kind, plan.reason), ('hold', 'invalid_event')); self.assertEqual(plan.size, (1200, 750)); self.assertEqual(adapter.last_changes, ()); self.assertEqual(tuple((record.connector for record in adapter._previous or ())), remembered)
    def _check_test_changes_bounded_to_sixteen_pairs(self): adapter = NativeDisplayResponse(); outputs = [_out('DP-%d' % index, primary=index == 1) for index in range(1, 17)]; plan = adapter.handle_native_change(_kscreen(*outputs)); self.assertEqual(plan.kind, 'relayout'); self.assertEqual(len(adapter.last_changes), MAX_CHANGES); oversized = outputs + [_out('DP-17')]; self.assertEqual(adapter.handle_native_change(_kscreen(*oversized)).reason, 'invalid_event'); merged = DisplayEvent('resolution_changed', changes=(('connect', 'DP-%d' % index) for index in range(17))); self.assertEqual(DisplayChangeResponse().handle(merged).reason, 'invalid_event')
    def _check_test_merged_display_modules_byte_identical_at_tip(self):
        for (relative, digest) in MERGED_SHA256.items():
            with self.subTest(path=relative): actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest(); self.assertEqual(actual, digest)
        self.assertIs(display_change_response.DisplayEvent, DisplayEvent); self.assertIs(display_change_response.DisplayChangeResponse, DisplayChangeResponse); self.assertEqual(ALLOWED_SOURCES, frozenset({'kscreen.configChanged', 'kwin.screensChanged', 'qt.logicalDpiChanged'}))
class NativeGeometryMirrorTests(unittest.TestCase):
    def _check_test_approved_fingerprint_is_stable(self): self.assertEqual(APPROVED_DOCK_GEOMETRY, (32, 96, 14, 7)); self.assertEqual(APPROVED.fingerprint(), hashlib.sha256(b'32/96/14/7').hexdigest()); self.assertIs(assert_approved(APPROVED), APPROVED)
    def _check_test_strict_caller_qml_parsing_is_read_only(self):
        status = geometry_status(APPROVED_QML); self.assertTrue(status.matches_approved); self.assertEqual(status.observed, (32, 96, 14, 7)); self.assertEqual(status.source_chars, len(APPROVED_QML)); divergent = APPROVED_QML.replace('dockSize: 96', 'dockSize: 88'); self.assertFalse(geometry_status(divergent).matches_approved); self.assertEqual(APPROVED_QML.count('dockSize: 96'), 1)
        for text in (None, True, 42, APPROVED_QML + '\nreadonly property int dockSize: 96\n', APPROVED_QML.replace('dockSpacing: 7', 'dockSpacing: -1'), 'x' * 2000001):
            with self.subTest(text=repr(text)[:45]):
                with self.assertRaises(GeometryContractError): parse_theme_geometry(text)
    def _check_test_merged_dock_bounds_delegation(self): self.assertTrue(merged_dock_bounds_ok(1200, 750)); self.assertFalse(merged_dock_bounds_ok(0, 0)); self.assertIs(__import__('canopy_features.dock.native_display_geometry_mirror', fromlist=['validate_dock_bounds']).validate_dock_bounds, display_geometry_contract.validate_dock_bounds)
if __name__ == '__main__': unittest.main()
class _ReclaimedChecks(unittest.TestCase):
    def test_all_reclaimed_checks(self):
        for (_cls, _name) in (('NativePayloadTests', '_check_test_kscreen_snapshot_is_relayout_resolution_changed'), ('NativePayloadTests', '_check_test_duplicate_snapshot_is_no_op_unchanged'), ('NativePayloadTests', '_check_test_secondary_attach_and_detach_use_changes'), ('NativePayloadTests', '_check_test_primary_detach_with_survivor_is_relayout_disconnect'), ('NativePayloadTests', '_check_test_last_monitor_removal_is_suspend_no_display'), ('NativePayloadTests', '_check_test_qt_dpi_delegates_to_merged_dpi_handler'), ('NativePayloadTests', '_check_test_scale_only_change_stays_logical_size_unchanged'), ('NativePayloadTests', '_check_test_malformed_payloads_are_hold_invalid_event'), ('NativePayloadTests', '_check_test_changes_bounded_to_sixteen_pairs'), ('NativePayloadTests', '_check_test_merged_display_modules_byte_identical_at_tip'), ('NativeGeometryMirrorTests', '_check_test_approved_fingerprint_is_stable'), ('NativeGeometryMirrorTests', '_check_test_strict_caller_qml_parsing_is_read_only'), ('NativeGeometryMirrorTests', '_check_test_merged_dock_bounds_delegation')):
            with self.subTest(cls=_cls, check=_name):
                _case = globals()[_cls](_name); _case.setUp()
                try:
                    getattr(_case, _name)()
                finally: _case.tearDown()
