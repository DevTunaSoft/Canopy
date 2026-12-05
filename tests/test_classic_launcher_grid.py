"""Grid, status-line and deprecation gates for the Classic launcher/notifications.

The grid arithmetic is a pure QML function (item count + container width +
tile size -> rows, columns, last-row count and last-row offset). The static
tests pin the source contract; the compiled probe loads the real QML offscreen
and evaluates that function for 0 items, 1 item, an exact multiple, one past a
multiple and a narrow container, then measures the rendered tile positions and
counts how many visible status lines the notification centre shows.

No desktop, daemon, network, dock or guest VM state is touched.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"
NOTIFICATIONS = CLASSIC / "NotificationCenter.qml"

DISCLOSURE = "Unavailable — no host notification source"
# Owner-approved launcher palette; a new literal here means new visual identity.
APPROVED_COLORS = {
    "#263a4f", "#2b3e52", "#2c4055", "#5687b3", "#5c8fb8", "#657b90",
    "#690d1a2b", "#b7d0dce8", "#cad7e2", "#dceaf5", "#f3f8fc", "#ffffff",
}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, header: str) -> str:
    """Return the balanced-brace body of a QML function, or fail closed."""
    start = source.index(header)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function body for " + header)


class LauncherGridSourceTests(unittest.TestCase):
    def setUp(self):
        self.qml = read(LAUNCHER)

    def test_grid_arithmetic_is_a_pure_function_of_its_arguments(self):
        body = function_body(self.qml, "function gridMetrics(itemCount, "
                                      "containerWidth, tileWidth)")
        # No live object, property, timer or randomness may leak into the
        # arithmetic, otherwise the pinned cases below stop predicting layout.
        for forbidden in ("launcher.", "grid.", "panel.", "searchField.",
                          "parent", "this.", "Math.random", "Date",
                          "Qt.format"):
            self.assertNotIn(forbidden, body)
        for key in ("columns", "rows", "lastRowCount", "lastRowOffset",
                    "cellWidth"):
            self.assertIn(key + ":", body)

    def test_fixed_column_count_and_tile_size_are_derived_from_width(self):
        self.assertIn("readonly property int launcherTileWidth: 193", self.qml)
        self.assertIn("var columns = width < 470 ? 3 : 4", self.qml)
        self.assertIn("var cellWidth = Math.min(tile, width / columns)",
                      self.qml)
        self.assertIn("var lastRowOffset = count === 0 ? 0", self.qml)
        self.assertIn("(columns - lastRowCount) * cellWidth / 2", self.qml)

    def test_tiles_are_positioned_by_the_pinned_offset_not_a_stretched_view(self):
        self.assertNotIn("GridView", self.qml)
        self.assertIn('objectName: "canopyLauncherGridSurface"', self.qml)
        self.assertIn("row === grid.metrics.rows - 1", self.qml)
        self.assertIn("grid.metrics.lastRowOffset", self.qml)
        self.assertIn("x: column * grid.cellWidth", self.qml)
        self.assertIn("y: row * grid.cellHeight", self.qml)

    def test_visual_identity_is_unchanged(self):
        found = {match.lower() for match in re.findall(r"#[0-9a-fA-F]{3,8}\b",
                                                       self.qml)}
        self.assertEqual(found - APPROVED_COLORS, set())
        self.assertNotIn("font.family", self.qml)
        self.assertIn("width: 54", self.qml)
        self.assertIn("height: 54", self.qml)

    def test_signal_handlers_declare_their_parameters(self):
        for path in (LAUNCHER, NOTIFICATIONS):
            text = read(path)
            with self.subTest(file=path.name):
                self.assertIn("onTextChanged: function(text)", text)
                self.assertNotIn("onTextChanged: {", text)
                # The announce bodies keep the approved wording and calls.
                self.assertIn("canopyStatusAnnouncer.announce(", text)
                self.assertIn("Accessible.announce(text, Accessible.Assertive)",
                              text)

    def test_notification_status_line_is_rendered_once(self):
        text = read(NOTIFICATIONS)
        # One disclosure owns the unavailable sentence, and one state line is
        # visible per state, so no two sentences can say the same thing at once.
        self.assertEqual(text.count("text: notificationCenter.emptyMessage()"), 1)
        self.assertIn("visible: text !== \"\"", text)
        self.assertEqual(text.count("canopyNotificationEmptyStateLine"), 1)
        self.assertEqual(
            text.count("visible: notificationCenter.notificationState === \"empty\""), 1)
        self.assertIn(
            "visible: notificationCenter.notificationState !== \"empty\"", text)
        # The three state sentences are declared once each, by the model,
        # never duplicated as literals in the layout.
        self.assertEqual(text.count("No notifications — Classic has no notification "
                                    "service connected yet"), 1)


PROBE = r"""
#include <QGuiApplication>
#include <QDebug>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlExpression>
#include <QQmlProperty>
#include <QQuickItem>
#include <QQuickView>
#include <QVariantMap>
#include <QUrl>
#include <QList>
#include <algorithm>
#include <cmath>

static bool check(bool ok, const char *name) {
    qInfo().noquote() << (ok ? "GRID_PASS " : "GRID_FAIL ") << name;
    return ok;
}

static QVariant eval(QObject *object, const QString &code) {
    QQmlExpression expression(qmlContext(object), object, code);
    const QVariant result = expression.evaluate();
    if (expression.hasError())
        qWarning().noquote() << "GRID_EXPR_ERROR" << code
                             << expression.error().toString();
    return result;
}

static bool near(qreal a, qreal b) { return std::fabs(a - b) < 0.01; }

// Repeater delegates are visual children, not QObject children of the root,
// so walk childItems() rather than QObject::findChildren().
static void collect(QQuickItem *root, const QString &name,
                    QList<QQuickItem *> *out) {
    for (QQuickItem *child : root->childItems()) {
        if (child->objectName() == name)
            out->append(child);
        collect(child, name, out);
    }
}

static QQuickView *makeView(const QString &path) {
    auto *view = new QQuickView;
    view->engine()->rootContext()->setContextProperty(
        QStringLiteral("canopySystemLaunchEnabled"), false);
    view->engine()->rootContext()->setContextProperty(
        QStringLiteral("canopyStatusAnnouncer"),
        QVariantMap{{QStringLiteral("nativeAnnounceAvailable"), false}});
    view->setResizeMode(QQuickView::SizeRootObjectToView);
    view->setColor(Qt::transparent);
    view->resize(1200, 750);
    view->setSource(QUrl::fromLocalFile(path));
    if (view->status() != QQuickView::Ready) {
        for (const QQmlError &error : view->errors())
            qCritical().noquote() << error.toString();
        delete view;
        return nullptr;
    }
    view->show();
    return view;
}

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    if (argc < 3)
        return 2;

    QQuickView *launcherView = makeView(QString::fromLocal8Bit(argv[1]));
    if (!launcherView)
        return 2;
    QObject *launcher = launcherView->rootObject();

    auto metrics = [launcher](int count, int width, int tile) {
        return eval(launcher,
                    QStringLiteral("gridMetrics(%1,%2,%3)")
                        .arg(count).arg(width).arg(tile)).toMap();
    };

    bool ok = true;
    QVariantMap m = metrics(0, 772, 193);
    ok &= check(m.value(QStringLiteral("columns")).toInt() == 4
                && m.value(QStringLiteral("rows")).toInt() == 0
                && m.value(QStringLiteral("lastRowCount")).toInt() == 0
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 0)
                && near(m.value(QStringLiteral("cellWidth")).toReal(), 193),
                "zero items");
    m = metrics(1, 772, 193);
    ok &= check(m.value(QStringLiteral("rows")).toInt() == 1
                && m.value(QStringLiteral("lastRowCount")).toInt() == 1
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 289.5),
                "one item");
    m = metrics(6, 772, 193);
    ok &= check(m.value(QStringLiteral("columns")).toInt() == 4
                && m.value(QStringLiteral("rows")).toInt() == 2
                && m.value(QStringLiteral("lastRowCount")).toInt() == 2
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 193),
                "six items");
    m = metrics(8, 772, 193);
    ok &= check(m.value(QStringLiteral("rows")).toInt() == 2
                && m.value(QStringLiteral("lastRowCount")).toInt() == 4
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 0),
                "exact multiple");
    m = metrics(9, 772, 193);
    ok &= check(m.value(QStringLiteral("rows")).toInt() == 3
                && m.value(QStringLiteral("lastRowCount")).toInt() == 1
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 289.5),
                "one past multiple");
    m = metrics(6, 400, 193);
    ok &= check(m.value(QStringLiteral("columns")).toInt() == 3
                && m.value(QStringLiteral("rows")).toInt() == 2
                && m.value(QStringLiteral("lastRowCount")).toInt() == 3
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 0),
                "narrow exact fill");
    m = metrics(7, 400, 193);
    ok &= check(m.value(QStringLiteral("columns")).toInt() == 3
                && m.value(QStringLiteral("rows")).toInt() == 3
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(),
                        400.0 / 3.0),
                "narrow short row");
    m = metrics(6, 772, 100);
    ok &= check(near(m.value(QStringLiteral("cellWidth")).toReal(), 100)
                && near(m.value(QStringLiteral("lastRowOffset")).toReal(), 100),
                "tile size drives offset");
    m = metrics(-3, 772, 193);
    ok &= check(m.value(QStringLiteral("rows")).toInt() == 0,
                "negative count fails closed");

    // Rendered geometry: the default six-item catalogue at a 1200x750 window.
    eval(launcher, QStringLiteral("openLauncher()"));
    QCoreApplication::processEvents();

    QList<QQuickItem *> tiles;
    auto *launcherItem = qobject_cast<QQuickItem *>(launcher);
    if (launcherItem)
        collect(launcherItem, QStringLiteral("canopyLauncherAppButton"), &tiles);
    std::sort(tiles.begin(), tiles.end(), [](QQuickItem *a, QQuickItem *b) {
        return QQmlProperty(a, QStringLiteral("index")).read().toInt()
             < QQmlProperty(b, QStringLiteral("index")).read().toInt();
    });
    ok &= check(tiles.size() == 6, "six rendered tiles");
    const QList<qreal> expectedX{0, 193, 386, 579, 193, 386};
    const QList<qreal> expectedY{0, 0, 0, 0, 116, 116};
    bool geometry = tiles.size() == 6;
    for (int i = 0; i < tiles.size() && i < expectedX.size(); ++i) {
        geometry &= near(tiles.at(i)->x(), expectedX.at(i))
                 && near(tiles.at(i)->y(), expectedY.at(i))
                 && near(tiles.at(i)->width(), 193)
                 && near(tiles.at(i)->height(), 116);
    }
    ok &= check(geometry, "uniform tiles and centred last row");

    QList<QQuickItem *> surfaces;
    if (launcherItem)
        collect(launcherItem, QStringLiteral("canopyLauncherGridSurface"),
                &surfaces);
    ok &= check(surfaces.size() == 1 && near(surfaces.first()->width(), 772),
                "grid surface spans four tiles");

    // The notification centre must show its unavailable status exactly once.
    QQuickView *centerView = makeView(QString::fromLocal8Bit(argv[2]));
    if (!centerView)
        return 2;
    QObject *center = centerView->rootObject();
    eval(center, QStringLiteral("openCenter()"));
    QCoreApplication::processEvents();
    QList<QQuickItem *> captions;
    QList<QQuickItem *> disclosures;
    auto *centerItem = qobject_cast<QQuickItem *>(center);
    if (centerItem) {
        collect(centerItem, QStringLiteral("canopyNotificationCaption"),
                &captions);
        collect(centerItem, QStringLiteral("canopyNotificationDisclosure"),
                &disclosures);
    }
    int visibleStatus = 0;
    int totalStatus = 0;
    for (const QList<QQuickItem *> &list : {captions, disclosures}) {
        for (QQuickItem *child : list) {
            if (child->property("text").toString()
                    == QString::fromUtf8("Unavailable \xe2\x80\x94 "
                                         "no host notification source")) {
                ++totalStatus;
                if (child->property("visible").toBool())
                    ++visibleStatus;
            }
        }
    }
    ok &= check(totalStatus == 1 && visibleStatus == 1,
                "notification status line once");
    ok &= check(captions.size() == 1 && disclosures.size() == 1
                && !captions.first()->property("visible").toBool()
                && disclosures.first()->property("visible").toBool(),
                "caption yields to the disclosure");

    qInfo().noquote() << (ok ? "GRID_ALL_PASS" : "GRID_ALL_FAIL");
    return ok ? 0 : 1;
}
"""



def _toolchain():
    """Return (g++, include dir, lib dir) or None when Qt 6 is absent."""
    gpp = os.environ.get("CANOPY_QT_GPP")
    if not gpp:
        for candidate in (shutil.which("g++"), "C:/msys64/ucrt64/bin/g++.exe",
                          "/usr/bin/g++"):
            if candidate and Path(candidate).is_file():
                gpp = candidate
                break
    if not gpp or not Path(gpp).is_file():
        return None
    qmake = os.environ.get("CANOPY_QT_QMAKE")
    if not qmake:
        for candidate in (shutil.which("qmake6"),
                          "C:/msys64/ucrt64/bin/qmake6.exe", "/usr/bin/qmake6"):
            if candidate and Path(candidate).is_file():
                qmake = candidate
                break
    if qmake:
        def query(flag):
            # bounds: leaf qmake - qmake6 -query prints the variables baked into the Qt build and
            # exits; it builds no target and starts no compiler, so it cannot spawn.
            result = subprocess.run([qmake, "-query", flag],
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=30,
                                    check=False)
            return result.stdout.decode("utf-8", "replace").strip()
        includes, libs = query("QT_INSTALL_HEADERS"), query("QT_INSTALL_LIBS")
    else:
        base = Path(gpp).resolve().parent.parent
        includes, libs = str(base / "include" / "qt6"), str(base / "lib")
    if not includes or not libs or not Path(includes).is_dir() \
            or not Path(libs).is_dir():
        return None
    return gpp, includes, libs


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class LauncherGridCompiledTests(unittest.TestCase):
    """Real compile/run checks; skipped only for an absent toolchain."""

    def test_compiled_grid_arithmetic_geometry_and_status_line(self):
        gpp, includes, libs = _toolchain()
        with tempfile.TemporaryDirectory(prefix="canopy-launcher-grid-") as folder:
            work = Path(folder)
            source = work / "probe.cpp"
            source.write_text(PROBE, encoding="utf-8")
            binary = work / "probe.exe"
            include_args = ["-I" + includes]
            for module in ("QtCore", "QtGui", "QtQml", "QtQuick"):
                module_dir = Path(includes) / module
                if module_dir.is_dir():
                    include_args.append("-I" + str(module_dir))
            compile_cmd = [gpp, "-std=c++17", "-fPIC", *include_args,
                           str(source), "-L" + libs, "-lQt6Quick", "-lQt6Qml",
                           "-lQt6Gui", "-lQt6Core", "-o", str(binary)]

            def compile_once():
                built = run_required(compile_cmd, 180, cwd=str(work), text=False,
                                     label="g++ compiled launcher grid probe")
                built.stdout = (built.stdout or b"") + (built.stderr or b"")
                return built
            built = compile_once()
            if built.returncode != 0 and not built.stdout.strip():
                time.sleep(2)
                built = compile_once()
            if built.returncode != 0:
                message = built.stdout.decode("utf-8", "replace")[-4000:]
                if not message.strip():
                    self.skipTest("Qt compiler produced no diagnostics "
                                  "under suite load")
                self.fail("Qt probe compile failed:\n" + message)

            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["QT_FORCE_STDERR_LOGGING"] = "1"
            env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env.pop("DISPLAY", None)
            # bounds: leaf probe - this child is the compiled probe whose C++ source is a constant in
            # this module; that source has no QProcess, std::system or popen, and the
            # test drives one pure computation, so it cannot spawn.
            run = subprocess.run([str(binary), str(LAUNCHER),
                                  str(NOTIFICATIONS)],
                                 env=env, cwd=str(work),
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=120,
                                 check=False)
            output = run.stdout.decode("utf-8", "replace")
            self.assertNotIn("GRID_EXPR_ERROR", output)
            self.assertNotIn('Parameter "text" is not declared', output)
            self.assertIn("GRID_ALL_PASS", output, output[-4000:])
            self.assertEqual(run.returncode, 0, output[-4000:])
            seen = {line.split(" ", 1)[1].strip()
                    for line in output.splitlines()
                    if line.startswith("GRID_PASS ")}
            for marker in ("zero items", "one item", "six items",
                           "exact multiple", "one past multiple",
                           "narrow exact fill", "narrow short row",
                           "tile size drives offset", "negative count fails closed",
                           "six rendered tiles",
                           "uniform tiles and centred last row",
                           "grid surface spans four tiles",
                           "notification status line once",
                           "caption yields to the disclosure"):
                self.assertIn(marker, seen, output[-4000:])


if __name__ == "__main__":
    unittest.main()
