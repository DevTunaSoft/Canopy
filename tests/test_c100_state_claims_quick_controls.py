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
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from qt_toolchain_support import qt_toolchain as _toolchain
    from qt_toolchain_support import toolchain_env as _tool_env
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
    start = text.index(BRIDGE_HEADER)
    end = text.index(BRIDGE_TAIL, start) + len(BRIDGE_TAIL)
    block = text[start:end]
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
    source = folder / "qc_bridge_probe.cpp"
    binary = folder / "qc_bridge_probe.exe"
    source.write_text(probe_source(), encoding="utf-8")
    include_args = ["-I" + includes]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtTest"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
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
    values = {}
    for line in output.splitlines():
        key, _, value = line.partition(" ")
        if key and value:
            values[key] = value
    return values


class AffordanceSourceContractTests(unittest.TestCase):
    """The click path that reaches the bridge, pinned in committed source."""

    @classmethod
    def setUpClass(cls):
        cls.main_qml = MAIN_QML.read_text(encoding="utf-8")
        cls.main_cpp = MAIN_CPP.read_text(encoding="utf-8")
        cls.bridge = bridge_class_source()

    def test_bridge_class_is_extracted_from_the_host_source(self):
        self.assertIn("Q_INVOKABLE bool open()", self.bridge)
        self.assertIn('QMetaObject::invokeMethod(m_overlay, "openControls"',
                      self.bridge)
        self.assertIn("void attach(QQuickItem *overlay)", self.bridge)

    def test_bridge_is_registered_and_attached_after_the_overlay_exists(self):
        self.assertIn('QStringLiteral("canopyQuickControls")', self.main_cpp)
        attach = self.main_cpp.index("quickControlsBridge.attach(quickControlsOverlay);")
        create = self.main_cpp.index(
            "quickControlsOverlay = qobject_cast<QQuickItem *>("
        )
        self.assertGreater(attach, create)

    def test_affordance_click_calls_the_bridge_entry_point(self):
        affordance = self.main_qml[
            self.main_qml.index("id: quickControlsAffordance"):
        ]
        affordance = affordance[:affordance.index("\n    }\n")]
        self.assertIn("onClicked: if (visible) root.openQuickControls()", affordance)
        self.assertIn('objectName: "canopyQuickControlsAffordance"', affordance)

        function = self.main_qml[
            self.main_qml.index("    function openQuickControls()"):
        ]
        function = function[:function.index("\n    }\n")]
        self.assertIn("canopyQuickControls.open()", function)
        self.assertNotIn("root.contentItem", function)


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
        env = _tool_env(self.gpp)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_FORCE_STDERR_LOGGING"] = "1"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env.pop("DISPLAY", None)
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
        output = self.run_probe("open")
        scalars = parse_scalars(output)
        self.assertIn("QuickControlsBridge", bridge_class_source())
        self.assertIn("BRIDGE_OPENED 1", output)
        self.assertEqual(scalars["SPY_VALID"], "1", output)
        self.assertEqual(scalars["BEFORE_OPENED"], "0", output)
        self.assertEqual(scalars["BEFORE_VISIBLE"], "0", output)
        self.assertEqual(scalars["BRIDGE_OPEN"], "1", output)
        self.assertEqual(scalars["BRIDGE_OPENED"], "1", output)
        self.assertEqual(scalars["BRIDGE_VISIBLE"], "1", output)
        events = scalars["BRIDGE_EVENTS"].split("\x1f")
        self.assertIn("open|quick_controls|", events, output)

    def test_overlay_stays_closed_when_the_bridge_is_not_invoked(self):
        output = self.run_probe("no-open")
        scalars = parse_scalars(output)
        self.assertEqual(scalars["BEFORE_OPENED"], "0", output)
        self.assertEqual(scalars["BRIDGE_OPEN"], "0", output)
        self.assertEqual(scalars["BRIDGE_OPENED"], "0", output)
        self.assertEqual(scalars["BRIDGE_VISIBLE"], "0", output)

    def test_bridge_refuses_when_the_overlay_is_not_attached(self):
        output = self.run_probe("detached")
        scalars = parse_scalars(output)
        self.assertEqual(scalars["BRIDGE_OPEN"], "0", output)
        self.assertEqual(scalars["BRIDGE_OPENED"], "0", output)
        self.assertEqual(scalars["BRIDGE_VISIBLE"], "0", output)


if __name__ == "__main__":
    unittest.main()
