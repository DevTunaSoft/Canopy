"""Drive the quick-controls pointer affordance's host bridge to `openControls()`.

The affordance itself is a QML Button; its ``onClicked`` calls
``root.openQuickControls()``, which calls the host object
``canopyQuickControls``.  ``QuickControlsBridge::open()`` in
``prototype/classic/main.cpp`` is that object: it invokes the overlay's
``openControls()`` and returns whether the call was delivered.

This module proves the transition, not the existence of the parts:

* the bridge class is extracted from the real ``main.cpp`` and compiled into a
  probe, so the code under test is the host's, not a restatement;
* the probe loads the real ``QuickControlsOverlay.qml`` offscreen, attaches it
  to the bridge, calls ``open()`` and records ``opened``, effective visibility
  and the overlay's ``open quick_controls`` stack event;
* the negative controls show the overlay stays closed when the bridge is not
  invoked or has no overlay attached, so a probe that merely loads the panel
  cannot pass the claim.

The same probe's ``BRIDGE_OPENED 1`` line is the assertion the state claim in
``tools/qa/state_claims.json`` cites.  No desktop, compositor, daemon or guest
VM state is touched; Qt runs with ``QT_QPA_PLATFORM=offscreen``.
"""
from __future__ import annotations

from pathlib import Path
import os
import tempfile
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.qt_toolchain_support import qt_toolchain as _toolchain
    from tests.qt_toolchain_support import toolchain_env as _tool_env
    from tests.subtest_tables_support import assert_one_rows, assert_rows
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from qt_toolchain_support import qt_toolchain as _toolchain
    from qt_toolchain_support import toolchain_env as _tool_env
    from subtest_tables_support import assert_one_rows, assert_rows
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = CLASSIC / "main.cpp"
MAIN_QML = CLASSIC / "Main.qml"
OVERLAY_QML = CLASSIC / "QuickControlsOverlay.qml"

BRIDGE_HEADER = "class QuickControlsBridge final : public QObject {"
BRIDGE_TAIL = "\n};\n"

PROBE_HEADER = r"""
#include <QGuiApplication>
#include <QQmlError>
#include <QQmlProperty>
#include <QQuickItem>
#include <QQuickView>
#include <QQuickWindow>
#include <QSignalSpy>
#include <QPointer>
#include <QStringList>
#include <cstdio>
"""

PROBE_MAIN = r"""
static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3)
        return 2;
    const QString mode = QString::fromLocal8Bit(argv[2]);
    QQuickView view;
    view.setSource(QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
    if (view.status() != QQuickView::Ready) {
        for (const QQmlError &error : view.errors())
            out(QStringLiteral("QML_ERROR ") + error.toString());
        return 2;
    }
    view.resize(1200, 750);
    view.show();
    QObject *root = view.rootObject();
    auto *overlay = qobject_cast<QQuickItem *>(root);
    if (!overlay) {
        out(QStringLiteral("NO_OVERLAY_ITEM"));
        return 2;
    }
    QSignalSpy events(root,
                      SIGNAL(overlayStackEvent(QString,QString,QString)));
    out(QStringLiteral("SPY_VALID %1").arg(events.isValid() ? 1 : 0));
    out(QStringLiteral("BEFORE_OPENED %1").arg(
        QQmlProperty(root, QStringLiteral("opened")).read().toBool() ? 1 : 0));
    out(QStringLiteral("BEFORE_VISIBLE %1").arg(overlay->isVisible() ? 1 : 0));

    QuickControlsBridge bridge;
    if (mode != QStringLiteral("detached"))
        bridge.attach(overlay);
    bool called = false;
    if (mode != QStringLiteral("no-open"))
        called = bridge.open();
    QCoreApplication::processEvents();

    out(QStringLiteral("BRIDGE_OPEN %1").arg(called ? 1 : 0));
    out(QStringLiteral("BRIDGE_OPENED %1").arg(
        QQmlProperty(root, QStringLiteral("opened")).read().toBool() ? 1 : 0));
    out(QStringLiteral("BRIDGE_VISIBLE %1").arg(overlay->isVisible() ? 1 : 0));
    QStringList seen;
    for (const QList<QVariant> &args : events) {
        QStringList parts;
        for (const QVariant &arg : args)
            parts.append(arg.toString());
        seen.append(parts.join(QLatin1Char('|')));
    }
    out(QStringLiteral("BRIDGE_EVENTS ") + seen.join(QChar(0x1f)));
    return 0;
}
"""


def bridge_class_source() -> str:
    """The real QuickControlsBridge, made compilable without a moc run.

    ``Q_OBJECT`` is removed because the probe calls ``open()`` directly and
    never needs the meta-object of the bridge itself.  The body -- including
    the ``openControls`` invocation -- is the host's committed source.
    """
    text = MAIN_CPP.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(BRIDGE_HEADER); block = text[start:text.index(BRIDGE_TAIL, start) + len(BRIDGE_TAIL)]
    if "    Q_OBJECT\n" not in block:
        raise AssertionError("QuickControlsBridge no longer declares Q_OBJECT")
    return block.replace("    Q_OBJECT\n", "", 1)


def probe_source() -> str:
    return PROBE_HEADER + "\n" + bridge_class_source() + "\n" + PROBE_MAIN


def compiled_probe(folder: Path):
    """Compile the probe once; return its path or skip with the reason."""
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    source, binary = folder / "qc_bridge_probe.cpp", folder / "qc_bridge_probe.exe"
    source.write_text(probe_source(), encoding="utf-8")
    include_args = ["-I" + includes] + ["-I" + str(Path(includes) / m) for m in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtTest") if (Path(includes) / m).is_dir()]
    command = [
        gpp, "-std=c++17", "-fPIC", *include_args, str(source),
        "-L" + libs, "-lQt6Quick", "-lQt6Qml", "-lQt6Test", "-lQt6Gui",
        "-lQt6Core", "-o", str(binary),
    ]
    built = run_required(command, timeout=240, cwd=str(folder),
                         env=_tool_env(gpp), text=False,
                         label="g++ compiled quick-controls bridge probe")
    if built.returncode != 0:
        message = ((built.stdout or b"") + (built.stderr or b"")).decode(
            "utf-8", "replace")[-4000:]
        raise AssertionError("quick-controls probe compile failed:\n" + message)
    return binary


def parse_scalars(output: str):
    return {k: v for line in output.splitlines() if (k := line.partition(" ")[0]) and (v := line.partition(" ")[2])}


class AffordanceSourceContractTests(unittest.TestCase):
    """The click path that reaches the bridge, pinned in committed source."""

    @classmethod
    def setUpClass(cls):
        cls.main_qml = MAIN_QML.read_text(encoding="utf-8")
        cls.main_cpp = MAIN_CPP.read_text(encoding="utf-8")
        cls.bridge = bridge_class_source()

    def test_the_click_path_reaches_the_bridge_in_committed_source(self):
        attach, create = self.main_cpp.index("quickControlsBridge.attach(quickControlsOverlay);"), self.main_cpp.index("quickControlsOverlay = qobject_cast<QQuickItem *>(")
        affordance = self.main_qml[self.main_qml.index("id: quickControlsAffordance"):]
        affordance = affordance[:affordance.index("\n    }\n")]
        function = self.main_qml[self.main_qml.index("    function openQuickControls()"):]
        function = function[:function.index("\n    }\n")]
        assert_rows(self, (
            ("open_decl", self.assertIn, lambda: "Q_INVOKABLE bool open()", lambda: self.bridge),
            ("invoke", self.assertIn, lambda: 'QMetaObject::invokeMethod(m_overlay, "openControls"', lambda: self.bridge),
            ("attach_decl", self.assertIn, lambda: "void attach(QQuickItem *overlay)", lambda: self.bridge),
            ("registered", self.assertIn, lambda: 'QStringLiteral("canopyQuickControls")', lambda: self.main_cpp),
            ("attach_after_create", self.assertGreater, lambda: attach, lambda: create),
            ("click", self.assertIn, lambda: "onClicked: if (visible) root.openQuickControls()", lambda: affordance),
            ("object_name", self.assertIn, lambda: 'objectName: "canopyQuickControlsAffordance"', lambda: affordance),
            ("open_call", self.assertIn, lambda: "canopyQuickControls.open()", lambda: function),
            ("no_tree_walk", self.assertNotIn, lambda: "root.contentItem", lambda: function),
        ))


@unittest.skipUnless(_toolchain(), "Qt 6 C++ toolchain not available")
class QuickControlsBridgeCompiledTests(unittest.TestCase):
    """The real bridge source, compiled against the real overlay QML."""

    @classmethod
    def setUpClass(cls):
        cls.toolchain = _toolchain()
        assert cls.toolchain is not None
        cls.gpp = cls.toolchain[0]
        cls._tmp = tempfile.TemporaryDirectory(prefix="canopy-qc-claims-")
        folder = Path(cls._tmp.name)
        cls.binary = compiled_probe(folder)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_probe(self, mode="open"):
        env = _tool_env(self.gpp); env.update(QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1", QT_QUICK_CONTROLS_STYLE="Basic"); env.pop("DISPLAY", None)
        result = run_required(
            [str(self.binary), str(OVERLAY_QML), mode],
            timeout=120, env=env, cwd=str(Path(self.binary).parent),
            text=False, label="quick-controls bridge probe")
        output = ((result.stdout or b"") + (result.stderr or b"")).decode(
            "utf-8", "replace")
        self.assertEqual(result.returncode, 0, output[-4000:])
        self.assertNotIn("QML_ERROR", output, output[-4000:])
        return output

    def test_bridge_open_transitions_the_real_overlay(self):
        output = self.run_probe("open"); scalars = parse_scalars(output); events = scalars["BRIDGE_EVENTS"].split("\x1f")
        assert_rows(self, (
            ("bridge_class", self.assertIn, lambda: "QuickControlsBridge", lambda: bridge_class_source()),
            ("bridge_opened_line", self.assertIn, lambda: "BRIDGE_OPENED 1", lambda: output),
            ("spy_valid", self.assertEqual, lambda: scalars["SPY_VALID"], lambda: "1"),
            ("before_opened", self.assertEqual, lambda: scalars["BEFORE_OPENED"], lambda: "0"),
            ("before_visible", self.assertEqual, lambda: scalars["BEFORE_VISIBLE"], lambda: "0"),
            ("bridge_open", self.assertEqual, lambda: scalars["BRIDGE_OPEN"], lambda: "1"),
            ("bridge_opened", self.assertEqual, lambda: scalars["BRIDGE_OPENED"], lambda: "1"),
            ("bridge_visible", self.assertEqual, lambda: scalars["BRIDGE_VISIBLE"], lambda: "1"),
            ("event", self.assertIn, lambda: "open|quick_controls|", lambda: events),
        ))
        for mode, scalars_expected in (
            ("no-open", {"BEFORE_OPENED": "0", "BRIDGE_OPEN": "0", "BRIDGE_OPENED": "0", "BRIDGE_VISIBLE": "0"}),
            ("detached", {"BRIDGE_OPEN": "0", "BRIDGE_OPENED": "0", "BRIDGE_VISIBLE": "0"}),
        ):
            with self.subTest(mode=mode):
                neg = parse_scalars(self.run_probe(mode))
                assert_rows(self, tuple((k, self.assertEqual, lambda k=k: neg[k], lambda e=v: e) for k, v in scalars_expected.items()))


if __name__ == "__main__":
    unittest.main()
