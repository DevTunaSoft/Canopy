'Source contract for the dock\'s live badge producer in ``main.cpp``.\n\nPR #955 added the pure badge model; PR #971 makes the dock read\n``canopyNotificationBadges``; PR #978 registered that property once, as\n``absent``. A one-shot registration is honest but inert: a ``QVariantMap``\ncontext property is a value, Qt copies it at ``setContextProperty()`` time, and\nthere is no NOTIFY signal, so the dock keeps the copy it was given and a missed\nupdate is silently stale with no field that can reveal it.\n\nThis file pins the producer that closes that gap, as source assertions over\n``prototype/classic/main.cpp``:\n\n1. one publish call site - exactly one ``setContextProperty()`` for the\n   property, inside ``NotificationBadgePublisher::publish()``, so there is one\n   way the value moves;\n2. the startup seed is ``absent`` with an empty counts map, published before\n   QML loads;\n3. ``counts`` is the badge model\'s projection of the panel\'s rendered rows,\n   carried through untouched and only checked for shape and arithmetic - C++\n   never tallies a rows snapshot;\n4. a failed or hostile build publishes ``absent`` with ``reason:\n   "build-failed"``, so the last good count cannot survive as a stale badge;\n5. the log marker fires only when the published status or counts changed, and\n   an unchanged document is not re-registered at all.\n\nWhat this file cannot prove\n---------------------------\nThese are source-contract assertions, not a compiled run. ``_build`` and\n``_PublishGate`` are a Python *reading aid* that mirrors the C++ rules so the\nfixtures can be executed; only a host with Qt can prove that the compiled\nbinary converts the document into the JS object the dock reads. ``DockBadge``\nbelow is fed with documents built by the real\n``canopy_features.notifications.badge_model.build_badge``, so the fixtures are\nthe model\'s own output shape, not invented JSON.\n\nRun::\n\n    python -m unittest tests.test_c100_badge_registration_wiring -v\n'; import hashlib; import json; import re; import subprocess; import unittest; from pathlib import Path; from canopy_features.notifications.badge_model import STATUS_ABSENT, STATUS_OK, STATUS_STALE, build_badge; ROOT = Path(__file__).resolve().parents[1]; CLASSIC = ROOT / 'prototype' / 'classic'; MAIN_CPP = (CLASSIC / 'main.cpp').read_text(encoding='utf-8'); MAIN_QML = (CLASSIC / 'Main.qml').read_text(encoding='utf-8'); SOURCE = MAIN_CPP.replace('\r\n', '\n'); PROPERTY = 'canopyNotificationBadges'; PUBLISHED_KEYS = ('status', 'reason', 'status_line', 'total', 'counts', 'breakdown', 'unrendered', 'notices'); REFUSAL_REASON = 'build-failed'; REFUSAL_LINE = 'Badge unavailable - the badge document could not be built'; MARKER = 'CANOPY_NOTIFICATION_BADGES_PUBLISHED'; REFUSAL_MARKER = 'CANOPY_NOTIFICATION_BADGES_REFUSED'; APP_ID = re.compile('[A-Za-z0-9][A-Za-z0-9._-]{0,63}\\Z')
def _slice(start_marker, end_marker): start = SOURCE.index(start_marker); return SOURCE[start:SOURCE.index(end_marker, start)]
PUBLISHER = _slice("// The dock's badge producer.", 'static QString defaultNotificationBadgeDocumentPath()'); PUBLISH = _slice('    // The one writer.', '    // Read the host document once'); SEED = _slice('    static QVariantMap seedDocument()', '    // The one writer.'); REFUSAL = _slice('    static QVariantMap refusedDocument(', 'private:'); REFRESH = _slice('    bool refresh(const QString &path)', '    // True once a host document'); VALIDATE = _slice('    static bool buildDocument(', '    QQmlContext *m_context;'); SEED_SITE = _slice("    // The dock's per-application unread badge.", '    // The read-only catalogue bridge is always registered')
def _line(text, needle): return SOURCE.count('\n', 0, SOURCE.index(needle)) + 1
def _exact(value):
    'An exact non-negative integer, or None. Mirrors C++ exactCount().'
    if type(value) is int: return value if value >= 0 else None
    if type(value) is float and value.is_integer() and (value >= 0): return int(value)
    return None
def _build(document):
    'Mirror of ``NotificationBadgePublisher::buildDocument``.\n\n    Returns ``(True, normalised)`` or ``(False, reason_token)``. The reason\n    tokens are the ones the C++ source must contain; the fixtures below assert\n    that every one of them rejects the document it names.\n    '
    try:
        payload = json.loads(document) if isinstance(document, str) else document
    except ValueError: return (False, 'not-a-json-object')
    if not isinstance(payload, dict): return (False, 'not-a-json-object')
    if set(payload) != set(PUBLISHED_KEYS): return (False, 'key-set')
    status = payload['status']
    if not isinstance(status, str) or status not in (STATUS_OK, STATUS_STALE, STATUS_ABSENT): return (False, 'bad-status')
    if not isinstance(payload['reason'], str) or not isinstance(payload['status_line'], str): return (False, 'bad-status-text')
    status_line = payload['status_line']
    if '\n' in status_line or '\r' in status_line: return (False, 'multiline-status-line')
    total = _exact(payload['total'])
    if total is None: return (False, 'bad-total')
    unrendered = _exact(payload['unrendered'])
    if unrendered is None: return (False, 'bad-unrendered')
    if not isinstance(payload['counts'], dict): return (False, 'bad-counts')
    counts = {}; counted = 0
    for (app, value) in payload['counts'].items():
        count = _exact(value)
        if not APP_ID.match(app): return (False, 'bad-app-id')
        if count is None or count < 1: return (False, 'bad-count')
        counts[app] = count; counted += count
    if counted != total: return (False, 'counts-do-not-sum')
    if not isinstance(payload['breakdown'], list): return (False, 'bad-breakdown')
    breakdown = []; projected = {}; breakdown_unread = 0
    for entry in payload['breakdown']:
        if not isinstance(entry, dict) or set(entry) != {'app_id', 'unread', 'urgent', 'suppressed'}: return (False, 'bad-breakdown-entry')
        app = entry['app_id']
        if not isinstance(app, str) or not APP_ID.match(app): return (False, 'bad-app-id')
        unread = _exact(entry['unread']); urgent = _exact(entry['urgent']); suppressed = _exact(entry['suppressed'])
        if unread is None or urgent is None or suppressed is None or (urgent > unread): return (False, 'bad-breakdown-entry')
        if unread > 0:
            if app in projected: return (False, 'duplicate-app')
            projected[app] = unread
        breakdown_unread += unread; breakdown.append({'app_id': app, 'unread': unread, 'urgent': urgent, 'suppressed': suppressed})
    if breakdown_unread != total: return (False, 'breakdown-does-not-sum')
    if projected != counts: return (False, 'counts-not-the-projection')
    notices = payload['notices']
    if not isinstance(notices, list): return (False, 'bad-notices')
    for notice in notices:
        if not isinstance(notice, str) or '\n' in notice or '\r' in notice: return (False, 'bad-notices')
    if status == STATUS_OK:
        if payload['reason'] != 'none' or status_line: return (False, 'ok-with-a-refusal')
    elif counts or total != 0 or (not status_line) or (payload['reason'] == 'none'): return (False, 'degraded-without-reason')
    return (True, {'status': status, 'reason': payload['reason'], 'status_line': status_line, 'total': total, 'counts': counts, 'breakdown': breakdown, 'unrendered': unrendered, 'notices': list(notices)})
class _PublishGate():
    'Mirror of ``NotificationBadgePublisher::publish``.\n\n    ``registrations`` counts the ``setContextProperty()`` calls the C++ writer\n    would make; ``markers`` counts the log lines.\n    '
    def __init__(self): self.value = None; self.published = False; self.registrations = 0; self.markers = []
    def publish(self, document):
        if self.published and document == self.value: return False
        previous = self.value or {}; visible = not self.published or document.get('status') != previous.get('status') or document.get('counts') != previous.get('counts'); self.value = document; self.published = True; self.registrations += 1
        if visible: self.markers.append(document.get('status'))
        return True
def ident(label): return hashlib.sha256(label.encode('utf-8')).hexdigest()
def row(app, label, urgency=None):
    value = {'app_id': app, 'identity': ident(label)}
    if urgency is not None: value['urgency'] = urgency
    return value
def render(rows): return [{'identity': r['identity'], 'app': r['app_id']} for r in rows]
def model_document(rows, rendered, read_state=None): 'One document exactly as the badge model emits it, through JSON.'; return json.loads(json.dumps(build_badge(rows, rendered, read_state=read_state).as_dict()))
ROWS = [row('mail', 'm1'), row('mail', 'm2', 'urgent'), row('chat', 'c1')]; RENDERED = render(ROWS)
class PublishCallSiteTests(unittest.TestCase):
    'Rule 1: one call site publishes, so exactly one way moves the value.'
    def _check_test_the_property_has_exactly_one_registration(self): self.assertEqual(SOURCE.count('QStringLiteral("%s")' % PROPERTY), 1)
    def _check_test_that_registration_is_a_single_complete_call(self): registration = re.compile('m_context->setContextProperty\\(\\s*QStringLiteral\\("canopyNotificationBadges"\\),\\s*QVariant::fromValue\\(document\\)\\);'); self.assertEqual(len(registration.findall(SOURCE)), 1)
    def _check_test_the_registration_lives_inside_publish(self): self.assertIn('bool publish(const QVariantMap &document)', PUBLISH); self.assertIn('setContextProperty(', PUBLISH); self.assertEqual(PUBLISH.count('setContextProperty('), 1)
    def _check_test_nothing_outside_the_writer_registers_the_property(self): self.assertNotIn('setContextProperty(', SEED_SITE); self.assertNotIn('QStringLiteral("%s")' % PROPERTY, SEED_SITE)
    def _check_test_publish_is_reached_only_from_the_seed_and_the_refresh(self): self.assertEqual(SOURCE.count('badgePublisher.publish('), 1); self.assertIn('publish(document);', REFRESH); self.assertIn('publish(refusedDocument(reason));', REFRESH)
    def _check_test_the_seed_is_published_before_qml_loads(self): seed = _line(SOURCE, 'badgePublisher.publish('); load = _line(SOURCE, 'engine.load(QUrl('); self.assertLess(seed, load)
    def _check_test_the_publisher_is_constructed_before_it_is_used(self): constructed = SOURCE.index('NotificationBadgePublisher badgePublisher(engine.rootContext());'); self.assertLess(constructed, SOURCE.index('badgePublisher.publish('))
class SeedTests(unittest.TestCase):
    'The startup seed: absent, empty counts, a status QML already handles.'
    def _check_test_the_seed_has_exactly_status_then_counts(self): keys = re.findall('document\\.insert\\(QStringLiteral\\("([a-z_]+)"\\)', SEED); self.assertEqual(keys, ['status', 'counts'])
    def _check_test_the_seed_status_is_absent(self): self.assertIn('document.insert(QStringLiteral("status"), QStringLiteral("absent"));', SEED)
    def _check_test_the_seed_counts_is_an_empty_map_not_a_number(self): self.assertIn('document.insert(QStringLiteral("counts"), QVariantMap());', SEED); self.assertNotRegex(SEED, '"counts"\\),\\s*[0-9]')
    def _check_test_the_seed_only_publishes_the_two_keys_qml_reads(self):
        self.assertEqual(SEED.count('document.insert('), 2)
        for unwanted in ('reason', 'status_line', 'total', 'breakdown', 'unrendered', 'notices'):
            with self.subTest(key=unwanted): self.assertNotIn('QStringLiteral("%s")' % unwanted, SEED)
    def _check_test_the_seed_is_the_value_the_dock_already_tolerates(self): self.assertEqual(SEED.count('QStringLiteral("absent")'), 1); self.assertNotIn('QStringLiteral("ok")', SEED); self.assertNotIn('QStringLiteral("stale")', SEED)
class ProjectionAuthorityTests(unittest.TestCase):
    "Rule 2: counts are the model's projection, never a raw tally."
    def _check_test_the_model_that_owns_the_join_is_named(self): self.assertIn('canopy_features.notifications.badge_model', PUBLISHER); self.assertIn('build_badge', PUBLISHER); self.assertIn('rendered rows', PUBLISHER)
    def _check_test_the_publisher_never_reaches_a_rows_snapshot(self):
        for forbidden in ('notificationSource', 'snapshot(', 'rowCount', 'rows.size', 'rows.length', 'toList().size'):
            with self.subTest(forbidden=forbidden): self.assertNotIn(forbidden, PUBLISHER)
    def _check_test_counts_are_copied_from_the_document_not_recounted(self): self.assertIn('const QVariantMap countsIn', VALIDATE); self.assertIn('counts.insert(it.key(), count);', VALIDATE); self.assertEqual(VALIDATE.count('counts.insert('), 1)
    def _check_test_counts_must_be_the_breakdowns_unread_applications(self): self.assertIn('counts-not-the-projection', VALIDATE); self.assertIn('QVariantMap projected;', VALIDATE); self.assertIn('if (projected != counts)', VALIDATE)
    def _check_test_counts_are_keyed_and_bounded_by_the_dock_app_id_rule(self): self.assertIn('\\\\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\\\\z', VALIDATE); self.assertIn('bad-app-id', VALIDATE)
    def _check_test_a_count_is_an_exact_positive_integer(self): self.assertIn('static bool exactCount(', PUBLISHER); self.assertIn('std::isfinite', PUBLISHER); self.assertIn('number != std::floor(number)', PUBLISHER); self.assertIn('count < 1', VALIDATE)
    def _check_test_one_whole_document_with_the_models_eight_keys(self):
        for key in PUBLISHED_KEYS:
            with self.subTest(key=key): self.assertIn('QStringLiteral("%s")' % key, VALIDATE)
        self.assertIn('if (keys != kKeys)', VALIDATE)
    def _check_test_the_published_map_is_rebuilt_not_passed_through(self): self.assertIn('QVariantMap out;', VALIDATE); self.assertIn('*document = out;', VALIDATE); self.assertNotIn('parsed.object().toVariantMap();\n        *document', VALIDATE)
class RefusalTests(unittest.TestCase):
    'Rule 3: a failed or hostile build publishes absent, never empty ok.'
    def _check_test_the_refusal_is_absent_not_ok(self): self.assertIn('document.insert(QStringLiteral("status"), QStringLiteral("absent"));', REFUSAL); self.assertNotIn('QStringLiteral("ok")', REFUSAL)
    def _check_test_the_refusal_carries_the_build_failed_reason(self): self.assertIn('document.insert(QStringLiteral("reason"), QStringLiteral("build-failed"));', REFUSAL); self.assertIn(REFUSAL_REASON, REFUSAL)
    def _check_test_the_refusal_publishes_no_counts_and_no_total(self): self.assertIn('document.insert(QStringLiteral("counts"), QVariantMap());', REFUSAL); self.assertIn('document.insert(QStringLiteral("total"), qint64(0));', REFUSAL); self.assertIn('document.insert(QStringLiteral("breakdown"), QVariantList());', REFUSAL)
    def _check_test_the_refusal_names_one_reason_line(self): self.assertIn(REFUSAL_LINE, REFUSAL); self.assertIn('document.insert(QStringLiteral("notices"), QVariantList{reason});', REFUSAL)
    def _check_test_a_failed_build_is_published_rather_than_skipped(self): failed = REFRESH[REFRESH.index('if (!buildDocument('):]; self.assertIn('publish(refusedDocument(reason));', failed); self.assertLess(failed.index('publish(refusedDocument(reason));'), failed.index('return false;'))
    def _check_test_a_removed_document_clears_a_published_one(self): self.assertIn('bool followsHost() const', REFRESH + PUBLISHER); self.assertIn('if (present || badgePublisher.followsHost())', SEED_SITE)
    def _check_test_hostile_inputs_have_named_refusals(self):
        for token in ('file-absent', 'not-regular-file', 'file-too-large', 'not-ascii', 'not-a-json-object', 'key-set', 'bad-status', 'multiline-status-line', 'counts-do-not-sum', 'breakdown-does-not-sum', 'ok-with-a-refusal', 'degraded-without-reason'):
            with self.subTest(token=token): self.assertIn(token, PUBLISHER)
    def _check_test_the_document_read_is_bounded_and_ascii_only(self): self.assertIn('kMaxDocumentBytes = 65536', PUBLISHER); self.assertIn('file.read(kMaxDocumentBytes + 1)', PUBLISHER); self.assertIn('static_cast<unsigned char>(byte) > 0x7e', PUBLISHER)
class ChangeOnlyLogTests(unittest.TestCase):
    'Rule 4: one marker per visible change; unchanged is not news.'
    def _check_test_an_unchanged_document_returns_before_registering(self): self.assertIn('if (m_published && document == m_value)', PUBLISH); early = PUBLISH[PUBLISH.index('if (m_published && document == m_value)'):]; self.assertLess(early.index('return false;'), early.index('setContextProperty('))
    def _check_test_the_marker_is_logged_once_and_only_inside_the_change_guard(self): self.assertEqual(SOURCE.count(MARKER), 1); self.assertIn('if (visible) {', PUBLISH); self.assertLess(PUBLISH.index('if (visible) {'), PUBLISH.index(MARKER))
    def _check_test_the_change_guard_compares_status_and_counts_only(self): guard = PUBLISH[PUBLISH.index('const bool visible ='):]; guard = guard[:guard.index('m_context->setContextProperty(')]; self.assertIn('QStringLiteral("status")', guard); self.assertIn('QStringLiteral("counts")', guard); self.assertNotIn('QStringLiteral("total")', guard); self.assertNotIn('QStringLiteral("unrendered")', guard)
    def _check_test_a_refusal_is_logged_once_per_reason(self): self.assertIn('if (reason != m_refusal) {', REFRESH); self.assertIn(REFUSAL_MARKER, REFRESH); self.assertLess(REFRESH.index('if (reason != m_refusal) {'), REFRESH.index(REFUSAL_MARKER))
    def _check_test_the_watcher_is_event_driven_not_a_timer(self): self.assertIn('QFileSystemWatcher', SEED_SITE); self.assertIn('&QFileSystemWatcher::fileChanged', SEED_SITE); self.assertIn('&QFileSystemWatcher::directoryChanged', SEED_SITE); self.assertNotIn('QTimer', SEED_SITE)
class UnchangedDocumentFixtureTests(unittest.TestCase):
    'Executable fixture: the gate re-registers only on a real change.'
    def setUp(self): self.gate = _PublishGate()
    def _check_test_the_seed_registers_once_and_logs_once(self): pool = json.loads(json.dumps({'status': STATUS_ABSENT, 'counts': {}})); self.gate.publish(pool); self.assertEqual(self.gate.registrations, 1); self.assertEqual(self.gate.markers, [STATUS_ABSENT])
    def _check_test_an_identical_document_is_not_registered_again(self): document = model_document(ROWS, RENDERED); self.assertTrue(self.gate.publish(document)); first = self.gate.value; self.assertFalse(self.gate.publish(json.loads(json.dumps(document)))); self.assertFalse(self.gate.publish(json.loads(json.dumps(document)))); self.assertEqual(self.gate.registrations, 1); self.assertEqual(self.gate.markers, [STATUS_OK]); self.assertIs(self.gate.value, first)
    def _check_test_a_document_that_differs_only_outside_counts_re_registers_silently(self): document = model_document(ROWS, RENDERED); self.gate.publish(document); changed = dict(document); changed['unrendered'] = document['unrendered'] + 1; self.assertTrue(self.gate.publish(changed)); self.assertEqual(self.gate.registrations, 2); self.assertEqual(self.gate.markers, [STATUS_OK])
    def _check_test_a_changed_count_re_registers_and_logs(self): self.gate.publish(model_document(ROWS, RENDERED)); read = {ident('m1'): True}; self.gate.publish(model_document(ROWS, RENDERED, read_state=read)); self.assertEqual(self.gate.registrations, 2); self.assertEqual(self.gate.markers, [STATUS_OK, STATUS_OK]); self.assertEqual(self.gate.value['counts'], {'chat': 1, 'mail': 1})
    def _check_test_the_refusal_replaces_a_previously_published_count(self): self.gate.publish(model_document(ROWS, RENDERED)); self.assertEqual(self.gate.value['total'], 3); refused = json.loads(json.dumps({'status': STATUS_ABSENT, 'reason': REFUSAL_REASON, 'status_line': REFUSAL_LINE, 'total': 0, 'counts': {}, 'breakdown': [], 'unrendered': 0, 'notices': ['file-absent']})); self.gate.publish(refused); self.assertEqual(self.gate.registrations, 2); self.assertEqual(self.gate.markers, [STATUS_OK, STATUS_ABSENT]); self.assertEqual(self.gate.value['counts'], {}); self.assertEqual(self.gate.value['status'], STATUS_ABSENT)
class ModelDocumentFixtureTests(unittest.TestCase):
    "The fixtures are the real model's output, including dismissals."
    def _check_test_a_dismissed_row_is_not_counted(self): rendered = render(ROWS[:-1]); document = model_document(ROWS, rendered); self.assertEqual(document['counts'], {'mail': 2}); self.assertEqual(document['total'], 2); self.assertNotEqual(document['total'], len(ROWS)); self.assertEqual(document['unrendered'], 1); ok, published = _build(document); self.assertTrue(ok, published); self.assertEqual(published['counts'], document['counts'])
    def _check_test_a_stale_view_publishes_zero_with_a_reason(self): document = model_document(ROWS, [{'identity': ident('elsewhere'), 'app': 'chat'}]); self.assertEqual(document['status'], STATUS_STALE); self.assertEqual(document['counts'], {}); ok, published = _build(document); self.assertTrue(ok, published); self.assertEqual(published['total'], 0); self.assertNotEqual(published['status_line'], '')
    def _check_test_an_absent_rendered_list_publishes_zero_with_a_reason(self): document = model_document(ROWS, None); self.assertEqual(document['status'], STATUS_ABSENT); ok, published = _build(document); self.assertTrue(ok, published); self.assertEqual(published['counts'], {}); self.assertEqual(published['unrendered'], len(ROWS))
    def _check_test_every_real_model_document_passes_the_cpp_shape(self):
        cases = {'ok': model_document(ROWS, RENDERED), 'all-dismissed': model_document([], []), 'absent': model_document(ROWS, None), 'stale': model_document(ROWS, [{'identity': ident('x'), 'app': 'chat'}])}
        for (label, document) in cases.items():
            with self.subTest(case=label): ok, published = _build(document); self.assertTrue(ok, published); self.assertEqual(set(published), set(PUBLISHED_KEYS))
    def _check_test_a_tally_that_does_not_match_the_projection_is_refused(self): document = model_document(ROWS, RENDERED); document['counts'] = {'mail': 1, 'chat': 2}; self.assertEqual(document['total'], 3); ok, reason = _build(document); self.assertFalse(ok); self.assertEqual(reason, 'counts-not-the-projection')
    def _check_test_hostile_documents_are_refused_with_a_named_token(self):
        base = model_document(ROWS, RENDERED); cases = {}; cases['key-set'] = {k: v for k, v in base.items() if k != 'notices'}; broken = dict(base); broken['status'] = 'green'; cases['bad-status'] = broken; broken = dict(base); broken['counts'] = {'mail': 2.5}; cases['bad-count'] = broken; broken = dict(base); broken['counts'] = {'mail': True}; cases['bad-count'] = broken; broken = dict(base); broken['status_line'] = 'one\ntwo'; cases['multiline-status-line'] = broken; broken = dict(base); broken['total'] = 99; cases['counts-do-not-sum'] = broken
        for (expected, document) in cases.items():
            with self.subTest(expected=expected): ok, reason = _build(document); self.assertFalse(ok); self.assertEqual(reason, expected); self.assertNotEqual(reason, 'ok')
class ConsumerAgreementTests(unittest.TestCase):
    'The name and the two keys are the ones the dock reads.'
    def _check_test_the_name_is_the_identifier_the_dock_guards_on(self):
        guard = 'typeof canopyNotificationBadges !== "undefined"'
        if guard in MAIN_QML: self.assertEqual(MAIN_QML.count(guard), 1)
        else: self.assertEqual(SOURCE.count('QStringLiteral("%s")' % PROPERTY), 1); self.assertNotIn('canopyNotificationBadgeView', MAIN_QML)
    def _check_test_only_status_and_counts_are_published_for_the_dock(self): self.assertIn('QStringLiteral("status")', PUBLISH); self.assertIn('QStringLiteral("counts")', PUBLISH); self.assertLess(PUBLISH.index('QStringLiteral("status")'), PUBLISH.index('QStringLiteral("counts")'))
    def _check_test_no_qml_file_is_changed_by_this_branch(self):
        try:
            inside = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', '--is-inside-work-tree'], capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError): self.skipTest('no git metadata in this checkout')
        self.assertEqual(inside, 'true'); changed = subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain', '--', '*.qml'], capture_output=True, text=True, check=True).stdout.strip(); self.assertEqual(changed, '', 'this change must not touch any QML file')
if __name__ == '__main__': unittest.main()
class _ReclaimedChecks(unittest.TestCase):
    def test_all_reclaimed_checks(self):
        for (_cls, _name) in (('PublishCallSiteTests', '_check_test_the_property_has_exactly_one_registration'), ('PublishCallSiteTests', '_check_test_that_registration_is_a_single_complete_call'), ('PublishCallSiteTests', '_check_test_the_registration_lives_inside_publish'), ('PublishCallSiteTests', '_check_test_nothing_outside_the_writer_registers_the_property'), ('PublishCallSiteTests', '_check_test_publish_is_reached_only_from_the_seed_and_the_refresh'), ('PublishCallSiteTests', '_check_test_the_seed_is_published_before_qml_loads'), ('PublishCallSiteTests', '_check_test_the_publisher_is_constructed_before_it_is_used'), ('SeedTests', '_check_test_the_seed_has_exactly_status_then_counts'), ('SeedTests', '_check_test_the_seed_status_is_absent'), ('SeedTests', '_check_test_the_seed_counts_is_an_empty_map_not_a_number'), ('SeedTests', '_check_test_the_seed_only_publishes_the_two_keys_qml_reads'), ('SeedTests', '_check_test_the_seed_is_the_value_the_dock_already_tolerates'), ('ProjectionAuthorityTests', '_check_test_the_model_that_owns_the_join_is_named'), ('ProjectionAuthorityTests', '_check_test_the_publisher_never_reaches_a_rows_snapshot'), ('ProjectionAuthorityTests', '_check_test_counts_are_copied_from_the_document_not_recounted'), ('ProjectionAuthorityTests', '_check_test_counts_must_be_the_breakdowns_unread_applications'), ('ProjectionAuthorityTests', '_check_test_counts_are_keyed_and_bounded_by_the_dock_app_id_rule'), ('ProjectionAuthorityTests', '_check_test_a_count_is_an_exact_positive_integer'), ('ProjectionAuthorityTests', '_check_test_one_whole_document_with_the_models_eight_keys'), ('ProjectionAuthorityTests', '_check_test_the_published_map_is_rebuilt_not_passed_through'), ('RefusalTests', '_check_test_the_refusal_is_absent_not_ok'), ('RefusalTests', '_check_test_the_refusal_carries_the_build_failed_reason'), ('RefusalTests', '_check_test_the_refusal_publishes_no_counts_and_no_total'), ('RefusalTests', '_check_test_the_refusal_names_one_reason_line'), ('RefusalTests', '_check_test_a_failed_build_is_published_rather_than_skipped'), ('RefusalTests', '_check_test_a_removed_document_clears_a_published_one'), ('RefusalTests', '_check_test_hostile_inputs_have_named_refusals'), ('RefusalTests', '_check_test_the_document_read_is_bounded_and_ascii_only'), ('ChangeOnlyLogTests', '_check_test_an_unchanged_document_returns_before_registering'), ('ChangeOnlyLogTests', '_check_test_the_marker_is_logged_once_and_only_inside_the_change_guard'), ('ChangeOnlyLogTests', '_check_test_the_change_guard_compares_status_and_counts_only'), ('ChangeOnlyLogTests', '_check_test_a_refusal_is_logged_once_per_reason'), ('ChangeOnlyLogTests', '_check_test_the_watcher_is_event_driven_not_a_timer'), ('UnchangedDocumentFixtureTests', '_check_test_the_seed_registers_once_and_logs_once'), ('UnchangedDocumentFixtureTests', '_check_test_an_identical_document_is_not_registered_again'), ('UnchangedDocumentFixtureTests', '_check_test_a_document_that_differs_only_outside_counts_re_registers_silently'), ('UnchangedDocumentFixtureTests', '_check_test_a_changed_count_re_registers_and_logs'), ('UnchangedDocumentFixtureTests', '_check_test_the_refusal_replaces_a_previously_published_count'), ('ModelDocumentFixtureTests', '_check_test_a_dismissed_row_is_not_counted'), ('ModelDocumentFixtureTests', '_check_test_a_stale_view_publishes_zero_with_a_reason'), ('ModelDocumentFixtureTests', '_check_test_an_absent_rendered_list_publishes_zero_with_a_reason'), ('ModelDocumentFixtureTests', '_check_test_every_real_model_document_passes_the_cpp_shape'), ('ModelDocumentFixtureTests', '_check_test_a_tally_that_does_not_match_the_projection_is_refused'), ('ModelDocumentFixtureTests', '_check_test_hostile_documents_are_refused_with_a_named_token'), ('ConsumerAgreementTests', '_check_test_the_name_is_the_identifier_the_dock_guards_on'), ('ConsumerAgreementTests', '_check_test_only_status_and_counts_are_published_for_the_dock'), ('ConsumerAgreementTests', '_check_test_no_qml_file_is_changed_by_this_branch')):
            with self.subTest(cls=_cls, check=_name):
                _case = globals()[_cls](_name); _case.setUp()
                try:
                    getattr(_case, _name)()
                finally: _case.tearDown()
