"""Prove that the Classic notification centre is *open*, not merely declarable.

The claim this module restores was demoted because its cited probe read a child
label: ``canopyNotificationDisclosure.visible``.  That label's text comes from
``emptyMessage()``, which returns the no-source sentence from the moment the
component exists -- before any ``openCenter()`` -- and its ``visible`` is bound
to that text.  A probe that asserts it is asserting that a sentence exists in
the QML, not that the centre is on screen.

The two things are different, and this module names them:

SENTENCE PRESENCE (not the claim)
    ``emptyStateMessage`` / ``noSourceDisclosure`` are constant strings in
    ``NotificationCenter.qml``; ``emptyMessage()`` returns one whenever
    ``reason`` is not ``ok``.  ``reason`` starts at
    ``"no-host-notification-source"``, so a centre that has never opened
    already hands back the sentence.  Measured: ``EMPTY_MESSAGE_PRESENT 1``
    and ``DISCLOSURE_TEXT_PRESENT 1`` with ``OPENED 0``.

THE CENTRE IS ON SCREEN (the claim)
    Four runtime facts, all recorded by the open path and none reachable by
    loading the component:

    * ``opened`` moved ``false`` -> ``true``;
    * the centre's own effective visibility moved ``false`` -> ``true``;
    * the shared focus stack holds ``notifications`` at rank 5 with
      ``open: true`` -- the centre's name and rank;
    * the injected panel model's ``render()`` was called.

    Measured: ``OPENED 1``, ``EFFECTIVE_VISIBLE 1``, ``STACK_OWNER
    notifications``, ``STACK_TOPMOST notifications``, ``MODEL_CALLS 1``.

The distinction is not academic.  A child label's visibility is downstream of
the root's ``visible: opened`` binding and says nothing new; and it is not even
necessary for an open centre, because an open centre with a connected source
that delivered no rows has an empty ``emptyMessage()`` and hides the
disclosure.  The ``open-empty`` run proves both halves: ``OPENED 1`` with
``DISCLOSURE_VISIBLE_PROPERTY 0``.

What the probe drives
---------------------
The real ``NotificationCenter.qml`` is loaded into a live ``QQuickWindow``
(offscreen), parented to the window content item, shown, and driven through the
QML entry point ``openCenter()`` -- the same function the "Ctrl+Alt+N" shortcut
and the compiled-shell fixture call.  No file outside this module is modified.

Negative controls (each a separate process, shown in the test output):

``no-open``
    the component is loaded and never driven: ``OPENED 0``,
    ``EFFECTIVE_VISIBLE 0``, no stack record, no model query.
``open-empty`` / ``no-open-empty``
    a connected controller and a recording panel model are injected; the
    centre's only deliverable is an empty rows list.  Opened, it still opens
    and the model is queried once; not opened, it stays closed and the model
    is never queried.
``forced-closed``
    open, then force ``opened`` back to ``false``: the assertion this module
    makes (``OPENED 1``) fails, so the assertion is load-bearing.
``reload-only``
    call ``reload()`` but not ``openCenter()``: the sentence is produced, yet
    the centre is closed.  ``reload()`` is not the toggle.

Run with:
    python -m unittest tests.test_c100_notification_state_probe -v
"""
from __future__ import annotations

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
from tests.qt_toolchain_support import build_failure_report
from tests.qt_toolchain_support import qt_toolchain as _toolchain
from tests.qt_toolchain_support import undefined_references

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
CENTRE_QML = CLASSIC / "NotificationCenter.qml"
MAIN_CPP = CLASSIC / "main.cpp"
MAIN_QML = CLASSIC / "Main.qml"

# The sentence the demoted probe asserted on.  Its presence is a property of
# the source text; it is deliberately not part of OPEN_EVIDENCE_KEYS.
NO_SOURCE_SENTENCE = "Unavailable \u2014 no host notification source"

# The only keys this module treats as evidence that the centre is on screen.
# A child label's visibility is deliberately absent: it is not the claim.
OPEN_EVIDENCE_KEYS = (
    "OPENED",
    "EFFECTIVE_VISIBLE",
    "STACK_OWNER",
    "STACK_TOPMOST",
    "STACK_OPEN",
    "MODEL_CALLS",
)

PROBE = r"""#include <QGuiApplication>
#include <QJSValue>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlError>
#include <QQmlExpression>
#include <QQmlProperty>
#include <QQuickItem>
#include <QQuickWindow>
#include <QStringList>
#include <QUrl>
#include <QVariant>
#include <cstdio>

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

static QQuickItem *findNamed(QQuickItem *root, const QString &name)
{
    if (!root)
        return nullptr;
    if (root->objectName() == name)
        return root;
    const auto children = root->childItems();
    for (QQuickItem *child : children) {
        if (QQuickItem *found = findNamed(child, name))
            return found;
    }
    return nullptr;
}

static QVariant evalOn(QObject *scope, const QString &expression)
{
    QQmlExpression expr(qmlContext(scope), scope, expression);
    QVariant value = expr.evaluate();
    if (expr.hasError()) {
        out(QStringLiteral("EXPR_ERROR ") + expr.error().toString());
        return QVariant();
    }
    return value;
}

static void report(QObject *centre, QQuickItem *item, const QString &prefix)
{
    auto *disclosure = findNamed(item, QStringLiteral("canopyNotificationDisclosure"));
    const QString disclosureText = disclosure
        ? disclosure->property("text").toString() : QString();
    out(prefix + QStringLiteral("OPENED ")
        + QString(QQmlProperty(centre, QStringLiteral("opened")).read().toBool() ? "1" : "0"));
    out(prefix + QStringLiteral("EXPLICIT_VISIBLE ")
        + QString(item->property("visible").toBool() ? "1" : "0"));
    out(prefix + QStringLiteral("EFFECTIVE_VISIBLE ")
        + QString(item->isVisible() ? "1" : "0"));
    out(prefix + QStringLiteral("DISCLOSURE_VISIBLE_PROPERTY ")
        + QString(disclosure && disclosure->property("visible").toBool() ? "1" : "0"));
    out(prefix + QStringLiteral("DISCLOSURE_EFFECTIVE_VISIBLE ")
        + QString(disclosure && disclosure->isVisible() ? "1" : "0"));
    out(prefix + QStringLiteral("DISCLOSURE_TEXT_PRESENT ")
        + QString(disclosureText.isEmpty() ? "0" : "1"));
    out(prefix + QStringLiteral("DISCLOSURE_TEXT ") + disclosureText);
    out(prefix + QStringLiteral("EMPTY_MESSAGE_PRESENT ")
        + QString(evalOn(centre, QStringLiteral("emptyMessage() !== ''")).toBool()
                      ? "1" : "0"));
    out(prefix + QStringLiteral("STATE ")
        + evalOn(centre, QStringLiteral("String(notificationState)")).toString());
    out(prefix + QStringLiteral("ITEM_COUNT ")
        + evalOn(centre, QStringLiteral("String(itemCount)")).toString());
    out(prefix + QStringLiteral("STACK_OWNER ")
        + evalOn(centre, QStringLiteral("String(focusStackCarrier.owner)")).toString());
    out(prefix + QStringLiteral("STACK_TOPMOST ")
        + evalOn(centre, QStringLiteral("String(topmostOverlay())")).toString());
    out(prefix + QStringLiteral("STACK_OPEN ")
        + evalOn(centre, QStringLiteral(
            "focusStackCarrier.meta && focusStackCarrier.meta['notifications']"
            " && focusStackCarrier.meta['notifications'].open === true ? '1' : '0'")).toString());
    out(prefix + QStringLiteral("STACK_KEYS ")
        + evalOn(centre, QStringLiteral(
            "Object.keys(focusStackCarrier.meta || {}).join(',')")).toString());
    out(prefix + QStringLiteral("MODEL_CALLS ")
        + evalOn(centre, QStringLiteral(
            "panelModel && typeof panelModel.calls === 'number'"
            " ? String(panelModel.calls) : '-1'")).toString());
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3)
        return 2;
    const QString qmlPath = QString::fromLocal8Bit(argv[1]);
    const QString mode = QString::fromLocal8Bit(argv[2]);

    QQmlEngine engine;
    QJSValue announcer = engine.evaluate(QStringLiteral(
        "({ nativeAnnounceAvailable: true, announce: function() {} })"));
    engine.rootContext()->setContextProperty(QStringLiteral("canopyStatusAnnouncer"),
                                             QVariant::fromValue(announcer));

    QQuickWindow window;
    window.resize(1200, 750);
    window.show();

    QQmlComponent component(&engine, QUrl::fromLocalFile(qmlPath));
    if (component.status() != QQmlComponent::Ready) {
        for (const QQmlError &error : component.errors())
            out(QStringLiteral("QML_ERROR ") + error.toString());
        return 2;
    }
    QObject *centre = component.create(engine.rootContext());
    if (!centre) {
        for (const QQmlError &error : component.errors())
            out(QStringLiteral("QML_ERROR ") + error.toString());
        return 2;
    }
    auto *item = qobject_cast<QQuickItem *>(centre);
    if (!item) {
        out(QStringLiteral("NO_ITEM"));
        return 2;
    }
    item->setParentItem(window.contentItem());
    item->setPosition(QPointF(0, 0));
    item->setWidth(window.width());
    item->setHeight(window.height());
    QCoreApplication::processEvents();

    QJSValue model;
    QJSValue controller;
    if (mode.contains(QStringLiteral("empty"))) {
        model = engine.evaluate(QStringLiteral(
            "(function(){"
            "var m = { calls: 0, rows: [] };"
            "m.render = function(input) { m.calls = m.calls + 1;"
            "  return { rows: m.rows, status: 'ok', status_line: '',"
            "           degraded: false, truncated: false }; };"
            "m.dismiss = function(identity) { return true; };"
            "return m; })()"));
        controller = engine.evaluate(QStringLiteral(
            "(function(){ var c = {};"
            "c.connected = function(){ return true; };"
            "c.source = function(){ return 'host-events'; };"
            "c.allowedTopics = function(){ return ['app.catalog.changed',"
            "'window.state.changed','session.state.changed','capabilities.report']; };"
            "c.snapshot = function(){ return []; };"
            "return c; })()"));
        const bool modelOk = QQmlProperty(centre, QStringLiteral("panelModel"))
                                 .write(QVariant::fromValue(model));
        const bool controllerOk = QQmlProperty(centre, QStringLiteral("controller"))
                                      .write(QVariant::fromValue(controller));
        out(QStringLiteral("INJECT_MODEL ") + QString(modelOk ? "1" : "0"));
        out(QStringLiteral("INJECT_CONTROLLER ") + QString(controllerOk ? "1" : "0"));
        QCoreApplication::processEvents();
    }

    report(centre, item, QStringLiteral("BEFORE_"));

    const bool drive = mode.startsWith(QStringLiteral("open"))
                       || mode == QStringLiteral("forced-closed");
    bool invoked = false;
    if (drive)
        invoked = QMetaObject::invokeMethod(centre, "openCenter",
                                            Qt::DirectConnection);
    if (mode == QStringLiteral("reload-only"))
        QMetaObject::invokeMethod(centre, "reload", Qt::DirectConnection);
    QCoreApplication::processEvents();
    out(QStringLiteral("OPEN_CALLED ") + QString(invoked ? "1" : "0"));

    report(centre, item, QStringLiteral("AFTER_"));

    if (mode == QStringLiteral("open")) {
        const bool closed = QMetaObject::invokeMethod(centre, "closeCenter",
                                                      Qt::DirectConnection);
        QCoreApplication::processEvents();
        out(QStringLiteral("CLOSE_CALLED ") + QString(closed ? "1" : "0"));
        report(centre, item, QStringLiteral("CLOSED_"));
    }

    if (mode == QStringLiteral("forced-closed")) {
        QQmlProperty(centre, QStringLiteral("opened")).write(false);
        QCoreApplication::processEvents();
        out(QStringLiteral("FORCED_OPENED ")
            + QString(QQmlProperty(centre, QStringLiteral("opened")).read().toBool()
                          ? "1" : "0"));
        out(QStringLiteral("FORCED_EFFECTIVE_VISIBLE ")
            + QString(item->isVisible() ? "1" : "0"));
    }
    return 0;
}
"""


def _function_source(qml: str, name: str) -> str:
    """Return one top-level QML function body, indented by four spaces."""
    start = qml.index("    function %s(" % name)
    end = qml.index("\n    }\n", start) + len("\n    }\n")
    return qml[start:end]


def _section(qml: str, start_marker: str, end_marker: str) -> str:
    """Return the text between two unique markers in the QML file."""
    start = qml.index(start_marker)
    end = qml.index(end_marker, start + len(start_marker))
    return qml[start:end]


def _tool_env(gpp):
    env = os.environ.copy()
    env["PATH"] = str(Path(gpp).parent) + os.pathsep + env.get("PATH", "")
    return env


def compile_probe(folder: Path) -> Path:
    """Compile the probe once; return its path or fail with the diagnostics."""
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    source = folder / "notification_state_probe.cpp"
    binary = folder / "notification_state_probe.exe"
    source.write_text(PROBE, encoding="utf-8")
    include_args = ["-I" + includes]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQmlIntegration"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    command = [
        gpp, "-std=c++17", "-fPIC", *include_args, str(source),
        "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Gui", "-lQt6Core",
        "-o", str(binary),
    ]
    built = run_required(command, 300, cwd=str(folder), env=_tool_env(gpp),
                         text=False, label="g++ notification state probe")
    output = ((built.stdout or b"") + (built.stderr or b"")).decode(
        "utf-8", "replace")
    if built.returncode != 0:
        # A link failure here means the gate cannot run on this host at all, so
        # the message has to name the symbol and the line: the toolchain is
        # present (it edited a source and invoked the driver), which is a FAIL
        # and not a skip -- and the undefined symbol is what says which of the
        # two it is.
        raise AssertionError(build_failure_report(
            command, output, compiler=gpp, libs=libs,
            context="the notification state probe did not build"))
    return binary


def parse_scalars(output: str) -> dict:
    """Parse ``KEY value`` lines, keeping empty values (a closed stack owner)."""
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition(" ")
        if sep and key.isupper() and key.replace("_", "").isalnum():
            values[key] = value
    return values


class BuildFailureMessageTests(unittest.TestCase):
    """A link failure must read as a diagnosis: symbol, line, cause.

    The defect this pins is legibility, and it is the one that costs the most
    time: a probe that will not link leaves the gate unrun, and the report a
    reader gets must say which symbol was missing and which line asked for it.
    A bare ``CalledProcessError`` or a truncated ``ld`` dump does not.
    """

    def test_a_link_failure_names_the_undefined_symbol_and_the_link_line(self):
        with tempfile.TemporaryDirectory() as folder:
            libs = Path(folder)
            (libs / "libmingw32.a").write_bytes(b"")
            command = [r"C:\msys64\ucrt64\bin\g++.exe", "-std=c++17",
                       "-L" + str(libs), "-lQt6Core", "-o", "probe.exe"]
            output = (
                "ld.exe: crt2.o:crtexe.c:(.xdata+0x54): undefined reference to"
                " `_gnu_exception_handler'\n"
                "collect2.exe: error: ld returned 1 exit status\n")
            message = build_failure_report(
                command, output, compiler=command[0], libs=str(libs),
                context="the notification state probe did not build")
        self.assertIn("_gnu_exception_handler", message)
        self.assertIn("link line:", message)
        self.assertIn("-lQt6Core", message)
        self.assertIn("g++.exe", message)
        # The cause, not only the symptom: the archive ld actually picked is
        # named, and it is the one that does not define the symbol.
        self.assertIn("libmingw32.a", message)
        self.assertIn("not define", message)
        self.assertIn("different prefixes", message)

    def test_every_undefined_symbol_is_named_once(self):
        output = ("undefined reference to `b'\n"
                  "undefined reference to `a'\n"
                  "undefined reference to `a'\n")
        self.assertEqual(undefined_references(output), ["b", "a"])
        message = build_failure_report(["g++"], output, context="x")
        self.assertIn("undefined symbols (2): b, a", message)

    def test_a_failure_before_the_link_stage_says_so(self):
        message = build_failure_report(
            ["g++", "probe.cpp"], "probe.cpp:3:1: error: expected ';'",
            context="the probe did not build")
        self.assertIn("undefined symbol: none", message)
        self.assertIn("expected ';'", message)
        self.assertNotIn("libmingw32", message)


class CentreSourceContractTests(unittest.TestCase):
    """The source facts the probe depends on, pinned in the real QML."""

    @classmethod
    def setUpClass(cls):
        cls.qml = CENTRE_QML.read_text(encoding="utf-8")
        cls.main_qml = MAIN_QML.read_text(encoding="utf-8")
        cls.main_cpp = MAIN_CPP.read_text(encoding="utf-8")

    def test_centre_owns_an_opened_property_and_effective_visibility(self):
        self.assertIn("property bool opened: false", self.qml)
        # Exactly one item binds its visibility to the centre's own state, and
        # it is the root property (four-space indent), not a child label.
        self.assertEqual(self.qml.count("\n    visible: opened\n"), 1)
        self.assertEqual(self.qml.count("\n    focus: opened\n"), 1)

    def test_open_is_the_only_path_that_sets_opened_true(self):
        self.assertEqual(self.qml.count("opened = true"), 1)
        claim = _function_source(self.qml, "claimOverlayFocus")
        self.assertIn("opened = true", claim)
        opened = _function_source(self.qml, "openCenter")
        self.assertIn("claimOverlayFocus()", opened)
        self.assertIn("reload()", opened)
        toggle = _function_source(self.qml, "toggleCenter")
        self.assertIn("openCenter()", toggle)
        self.assertIn("closeCenter()", toggle)

    def test_disclosure_visibility_is_a_text_predicate_not_an_open_predicate(self):
        block = _section(self.qml, "id: disclosure", "id: emptyState")
        self.assertIn('visible: text !== ""', block)
        self.assertNotIn("opened", block)
        message = _function_source(self.qml, "emptyMessage")
        self.assertIn("reason === \"no-host-notification-source\"", message)
        self.assertIn("return noSourceDisclosure", message)

    def test_default_reason_makes_the_sentence_present_before_any_open(self):
        self.assertIn('property string reason: "no-host-notification-source"',
                      self.qml)
        # The sentence itself is a constant declared before the functions.
        self.assertIn("readonly property string noSourceDisclosure:",
                      self.qml)
        self.assertIn(NO_SOURCE_SENTENCE, self.qml)
        empty_state = _section(self.qml, "id: emptyState", "id: allDismissedState")
        self.assertIn('visible: notificationCenter.notificationState === "empty"',
                      empty_state)

    def test_the_empty_state_sentence_is_declared_unconditionally(self):
        block = self.qml[self.qml.index("readonly property string emptyStateMessage:"):]
        block = block[:block.index("\n\n")]
        self.assertIn("No notifications", block)
        self.assertNotIn("opened", block)

    def test_open_records_the_centre_name_and_rank_on_the_focus_stack(self):
        self.assertIn('readonly property string overlayId: "notifications"',
                      self.qml)
        self.assertIn("readonly property int escapePrecedence: 5", self.qml)
        claim = _function_source(self.qml, "claimOverlayFocus")
        self.assertIn("stack.meta[overlayId] = { open: true }", claim)
        self.assertIn("stack.owner = overlayId", claim)

    def test_close_removes_the_name_and_rank_again(self):
        release = _function_source(self.qml, "releaseOverlayFocus")
        self.assertIn("delete stack.handlers[overlayId]", release)
        self.assertIn("delete stack.meta[overlayId]", release)
        self.assertIn('stack.owner = ""', release)

    def test_the_panel_model_is_queried_only_from_reload(self):
        load = _function_source(self.qml, "reload")
        self.assertIn("panelModel.render(accepted)", load)
        self.assertIn("if (!panelModelPresent)", load)
        self.assertIn("panelModel.render", load)
        # reload() is reachable from the open path and from dismissal only.
        self.assertIn("notificationCenter.reload()",
                      _function_source(self.qml, "dismissNotification"))
        self.assertIn("notificationCenter.reload()",
                      _function_source(self.qml, "dismissAllNotifications"))

    def test_no_child_label_visibility_is_offered_as_open_evidence(self):
        for start, end in (("id: disclosure", "id: emptyState"),
                           ("id: emptyState", "id: allDismissedState"),
                           ("id: subheading", "id: disclosure")):
            with self.subTest(start=start):
                self.assertNotIn("opened", _section(self.qml, start, end))
        self.assertNotIn("DISCLOSURE", " ".join(OPEN_EVIDENCE_KEYS))

    def test_shortcut_and_compiled_fixture_use_the_same_entry_point(self):
        shortcut = self.main_qml[
            self.main_qml.index('objectName: "canopyNotificationCenterShortcut"'):]
        shortcut = shortcut[:shortcut.index("\n    }\n")]
        self.assertIn("onActivated: notificationCenter.toggleCenter()", shortcut)
        self.assertIn('invokeMethod(center, "openCenter"', self.main_cpp)
        self.assertIn('opened\").toBool() || !center->isVisible()', self.main_cpp)


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class NotificationCentreCompiledTests(unittest.TestCase):
    """The real QML, loaded in a live window and driven through openCenter()."""

    @classmethod
    def setUpClass(cls):
        toolchain = _toolchain()
        assert toolchain is not None
        cls.gpp = toolchain[0]
        cls._tmp = tempfile.TemporaryDirectory(prefix="canopy-nc-probe-")
        cls.binary = compile_probe(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_probe(self, mode="open"):
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_FORCE_STDERR_LOGGING"] = "1"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env.pop("DISPLAY", None)
        env["PATH"] = (str(Path(self.gpp).parent) + os.pathsep
                       + env.get("PATH", ""))
        # bounds: leaf probe - this child is the compiled probe whose C++ source is a constant in
        # this module; that source has no QProcess, std::system or popen, and the
        # test drives one pure computation, so it cannot spawn.
        result = subprocess.run(
            [str(self.binary), str(CENTRE_QML), mode],
            env=env, cwd=str(Path(self.binary).parent),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120, check=False,
        )
        output = result.stdout.decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, output[-4000:])
        self.assertNotIn("QML_ERROR", output, output[-4000:])
        self.assertNotIn("EXPR_ERROR", output, output[-4000:])
        return output, parse_scalars(output)

    # -- the claim -------------------------------------------------------
    def test_open_moves_opened_and_effective_visibility_false_to_true(self):
        _, scalars = self.run_probe("open")
        # drives=openCenter(); the claim cites assert=AFTER_OPENED 1 and
        # assert=AFTER_EFFECTIVE_VISIBLE 1, both read after the drive.
        self.assertEqual(scalars["BEFORE_OPENED"], "0")
        self.assertEqual(scalars["BEFORE_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(scalars["OPEN_CALLED"], "1")
        self.assertEqual(scalars["AFTER_OPENED"], "1")
        self.assertEqual(scalars["AFTER_EFFECTIVE_VISIBLE"], "1")
        # The centre's own state, not a descendant's.
        self.assertEqual(scalars["AFTER_EXPLICIT_VISIBLE"], "1")

    def test_open_records_the_event_with_the_centre_name_and_rank(self):
        _, scalars = self.run_probe("open")
        self.assertEqual(scalars.get("BEFORE_STACK_OWNER", ""), "")
        self.assertEqual(scalars["BEFORE_STACK_TOPMOST"], "")
        self.assertEqual(scalars["AFTER_STACK_OWNER"], "notifications")
        # #1067: the stack's own top answer is the owner it recorded.
        self.assertEqual(scalars["AFTER_STACK_TOPMOST"], "notifications")
        self.assertEqual(scalars["AFTER_STACK_OPEN"], "1")
        self.assertEqual(scalars["AFTER_STACK_KEYS"], "notifications")

    def test_open_queries_the_panel_model_exactly_once(self):
        _, scalars = self.run_probe("open-empty")
        self.assertEqual(scalars["BEFORE_MODEL_CALLS"], "0")
        self.assertEqual(scalars["AFTER_MODEL_CALLS"], "1")
        self.assertEqual(scalars["OPEN_CALLED"], "1")

    # -- negative controls ----------------------------------------------
    def test_toggle_removed_never_opens(self):
        _, scalars = self.run_probe("no-open")
        self.assertEqual(scalars["OPEN_CALLED"], "0")
        self.assertEqual(scalars["AFTER_OPENED"], "0")
        self.assertEqual(scalars["AFTER_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(scalars.get("AFTER_STACK_OWNER", ""), "")
        self.assertEqual(scalars["AFTER_STACK_OPEN"], "0")
        self.assertEqual(scalars["AFTER_MODEL_CALLS"], "-1")

    def test_empty_rows_open_still_opens_and_queries_the_model(self):
        _, scalars = self.run_probe("open-empty")
        self.assertEqual(scalars["OPEN_CALLED"], "1")
        self.assertEqual(scalars["AFTER_OPENED"], "1")
        self.assertEqual(scalars["AFTER_EFFECTIVE_VISIBLE"], "1")
        self.assertEqual(scalars["AFTER_STACK_OWNER"], "notifications")
        self.assertEqual(scalars["AFTER_MODEL_CALLS"], "1")
        self.assertEqual(scalars["AFTER_ITEM_COUNT"], "0")
        self.assertEqual(scalars["AFTER_STATE"], "empty")

    def test_empty_rows_without_the_toggle_never_opens(self):
        _, scalars = self.run_probe("no-open-empty")
        self.assertEqual(scalars["OPEN_CALLED"], "0")
        self.assertEqual(scalars["AFTER_OPENED"], "0")
        self.assertEqual(scalars["AFTER_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(scalars.get("AFTER_STACK_OWNER", ""), "")
        self.assertEqual(scalars["AFTER_MODEL_CALLS"], "0")

    def test_reload_without_the_toggle_produces_the_sentence_but_not_open(self):
        _, scalars = self.run_probe("reload-only")
        self.assertEqual(scalars["OPEN_CALLED"], "0")
        self.assertEqual(scalars["AFTER_OPENED"], "0")
        self.assertEqual(scalars["AFTER_DISCLOSURE_TEXT"], NO_SOURCE_SENTENCE)
        self.assertEqual(scalars["AFTER_EMPTY_MESSAGE_PRESENT"], "1")

    # -- the demotion case, as an explicit regression control ------------
    def test_regression_control_disclosure_visible_while_closed(self):
        """A closed centre already carries the sentence the old probe read.

        This is the case PR #1009 demoted: ``emptyMessage()`` returns the
        no-source sentence before any open, so asserting the sentence's
        presence cannot prove ``openCenter()`` ran.  The closed run below has
        the sentence and is provably not open.
        """
        _, closed = self.run_probe("no-open")
        self.assertEqual(closed["AFTER_OPENED"], "0")
        self.assertEqual(closed["AFTER_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(closed["AFTER_EMPTY_MESSAGE_PRESENT"], "1")
        self.assertEqual(closed["AFTER_DISCLOSURE_TEXT_PRESENT"], "1")
        self.assertEqual(closed["AFTER_DISCLOSURE_TEXT"], NO_SOURCE_SENTENCE)

        _, opened = self.run_probe("open")
        # The sentence is byte-identical in both runs: it distinguishes
        # nothing.  Only the open evidence keys differ.
        self.assertEqual(opened["AFTER_DISCLOSURE_TEXT"],
                         closed["AFTER_DISCLOSURE_TEXT"])
        self.assertEqual(opened["AFTER_OPENED"], "1")
        self.assertNotEqual(opened["AFTER_STACK_OWNER"],
                            closed.get("AFTER_STACK_OWNER", ""))

    def test_child_visibility_is_not_even_necessary_for_an_open_centre(self):
        # An open centre with a connected source that delivered nothing hides
        # the disclosure, exactly like a closed centre does.  The child label
        # is therefore neither necessary nor sufficient for "on screen".
        _, scalars = self.run_probe("open-empty")
        self.assertEqual(scalars["AFTER_OPENED"], "1")
        self.assertEqual(scalars["AFTER_EFFECTIVE_VISIBLE"], "1")
        self.assertEqual(scalars["AFTER_DISCLOSURE_VISIBLE_PROPERTY"], "0")
        self.assertEqual(scalars["AFTER_DISCLOSURE_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(scalars["AFTER_EMPTY_MESSAGE_PRESENT"], "0")

    def test_close_returns_the_centre_to_closed_and_clears_the_stack(self):
        _, scalars = self.run_probe("open")
        self.assertEqual(scalars["CLOSE_CALLED"], "1")
        self.assertEqual(scalars["CLOSED_OPENED"], "0")
        self.assertEqual(scalars["CLOSED_EFFECTIVE_VISIBLE"], "0")
        self.assertEqual(scalars.get("CLOSED_STACK_OWNER", ""), "")
        self.assertEqual(scalars["CLOSED_STACK_TOPMOST"], "")
        self.assertEqual(scalars["CLOSED_STACK_OPEN"], "0")

    def test_forcing_opened_back_to_false_fails_the_open_assertion(self):
        _, scalars = self.run_probe("forced-closed")
        self.assertEqual(scalars["AFTER_OPENED"], "1")
        self.assertEqual(scalars["FORCED_OPENED"], "0")
        self.assertEqual(scalars["FORCED_EFFECTIVE_VISIBLE"], "0")
        # The assertion used above (AFTER_OPENED == "1") is load-bearing:
        # the same key reads 0 once the open is undone.
        self.assertNotEqual(scalars["FORCED_OPENED"],
                            scalars["AFTER_OPENED"])

    def test_every_open_evidence_key_is_reported_by_the_probe(self):
        _, scalars = self.run_probe("open")
        for key in OPEN_EVIDENCE_KEYS:
            with self.subTest(key=key):
                self.assertIn("AFTER_" + key, scalars)
        self.assertNotIn("DISCLOSURE", " ".join(OPEN_EVIDENCE_KEYS))
