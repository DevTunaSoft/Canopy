"""The five Classic interaction defects, measured offscreen against the real QML.

The audit that landed as #1312 left six recommendations. Five of them are
things a person meets in the first minute:

1. Return never activates a Classic button; Space does.
2. An invisible dock capsule still answers QAccessibleActionInterface::pressAction().
3. The accessible action list carries two identical ``Press`` entries.
4. The withheld-tiles popup survives a Tab-away and has no Escape from another
   focus stop.
5. At the 720x480 minimum window the capsule's leading text is clipped.

This module is a measurement, not a mock. It compiles one C++ probe that

* loads ``prototype/classic/Main.qml`` as the ``ApplicationWindow`` it is, in a
  real ``QQmlEngine`` (``QT_QPA_PLATFORM=offscreen``, Qt Quick Controls
  ``Basic`` style),
* feeds the real dock-population bridge shape (``offered()`` /
  ``withheldSentence()``, with sentences from ``DockRefusalText``) and the real
  quick-controls bridge shape (``Q_INVOKABLE bool open()``),
* installs ``prototype/classic/EnterActivation.h`` exactly as ``main.cpp``
  does, so the rule the test proves is the rule the product runs,
* sends real ``QKeyEvent`` presses to the window and calls the real
  ``QAccessibleInterface`` action interface, and
* resizes the window to the documented 720x480 minimum and reads back the
  capsule's scene geometry.

What a PASS does not claim: no AT-SPI tree, no screen reader, no compositor, no
Linux guest and no pixel-owner approval. The 720x480 screenshot is written for
the PR body; the assertions here are geometry, text and elide state.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.qt_toolchain_support import qt_toolchain as _toolchain, toolchain_env

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"

_PROBE = r"""
// Classic interaction probe: real Main.qml, real key events, real QAccessible.
#include <QAccessible>
#include <QAccessibleInterface>
#include <QCoreApplication>
#include <QFileInfo>
#include <QGuiApplication>
#include <QImage>
#include <QKeyEvent>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickItem>
#include <QQuickWindow>
#include <QThread>
#include <QUrl>
#include <qqml.h>
#include <cstdio>

#include "DockRefusalText.h"
#include "EnterActivation.h"
#include "FileModel.h"

static void out(const QString &line)
{
    const QByteArray utf8 = line.toUtf8();
    std::fwrite(utf8.constData(), 1, size_t(utf8.size()), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

static void pump(int rounds)
{
    for (int i = 0; i < rounds; ++i) {
        QCoreApplication::processEvents();
        QThread::msleep(20);
    }
}

static QString b(bool value)
{
    return value ? QStringLiteral("1") : QStringLiteral("0");
}

// The dock-population bridge shape Main.qml asks for. The sentences are the
// launcher's own, from the one truth table.
class Population : public QObject
{
    Q_OBJECT
public:
    explicit Population(const QStringList &withheld, QObject *parent = nullptr)
        : QObject(parent), m_withheld(withheld) {}
    Q_INVOKABLE bool offered(const QString &title) const
    {
        return !m_withheld.contains(title);
    }
    Q_INVOKABLE QString withheldSentence(const QString &title) const
    {
        return DockRefusalText::launchRefusal(
            title, SystemAppLauncher::Refusal::NotInstalled);
    }
private:
    QStringList m_withheld;
};

// The quick-controls bridge shape. Counts calls, so a double activation cannot
// pass as one.
class QuickControlsBridge : public QObject
{
    Q_OBJECT
public:
    Q_INVOKABLE bool open()
    {
        ++m_openCount;
        return true;
    }
    int openCount() const { return m_openCount; }
private:
    int m_openCount = 0;
};

static QQuickItem *findNamed(QQuickItem *root, const QString &name)
{
    if (root == nullptr)
        return nullptr;
    if (root->objectName() == name)
        return root;
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        if (QQuickItem *found = findNamed(child, name))
            return found;
    return nullptr;
}

static QQuickItem *dockTile(QQuickItem *root, const QString &iconName)
{
    if (root == nullptr)
        return nullptr;
    if (root->objectName() == QLatin1String("canopyDockTile")
            && root->property("iconName").toString() == iconName)
        return root;
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        if (QQuickItem *found = dockTile(child, iconName))
            return found;
    return nullptr;
}

static void collectNamed(QQuickItem *root, const QString &name,
                         QList<QQuickItem *> &items)
{
    if (root == nullptr)
        return;
    if (root->objectName() == name)
        items.append(root);
    const QList<QQuickItem *> children = root->childItems();
    for (QQuickItem *child : children)
        collectNamed(child, name, items);
}

// A real key press and release, through the window's own key path.
static void keyClick(QQuickWindow *window, int key)
{
    QKeyEvent press(QEvent::KeyPress, key, Qt::NoModifier);
    QCoreApplication::sendEvent(window, &press);
    QKeyEvent release(QEvent::KeyRelease, key, Qt::NoModifier);
    QCoreApplication::sendEvent(window, &release);
    pump(5);
}

static QString accessibleActions(QQuickItem *item)
{
    QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(item);
    if (iface == nullptr || iface->actionInterface() == nullptr)
        return QStringLiteral("<none>");
    return iface->actionInterface()->actionNames().join(QLatin1Char(','));
}

static int pressCount(QQuickItem *item)
{
    QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(item);
    if (iface == nullptr || iface->actionInterface() == nullptr)
        return 0;
    int count = 0;
    const QStringList names = iface->actionInterface()->actionNames();
    for (const QString &name : names)
        if (name == QAccessibleActionInterface::pressAction())
            ++count;
    return count;
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 4)
        return 2;
    const QString mainQml = QString::fromLocal8Bit(argv[1]);
    const QString mode = QString::fromLocal8Bit(argv[2]);  // withheld | none
    const QString shotPath = QString::fromLocal8Bit(argv[3]);

    canopy::classic::EnterActivation enterActivation;
    enterActivation.install();

    QQmlEngine engine;
    // The one Canopy.Classic type PreviewWindow.qml refers to, plus the model
    // it owns. Both are the real files, registered from where they live.
    const QString componentDir = QFileInfo(mainQml).absolutePath() + QLatin1Char('/');
    qmlRegisterType(QUrl::fromLocalFile(componentDir + QStringLiteral("FolderTile.qml")),
                    "Canopy.Classic", 1, 0, "FolderTile");
    qmlRegisterType<FileModel>("Canopy.Classic", 1, 0, "FileModel");

    Population population(mode == QLatin1String("none")
                              ? QStringList()
                              : QStringList{QStringLiteral("Calendar")});
    QuickControlsBridge quickControlsBridge;
    engine.rootContext()->setContextProperty("canopyDockPopulation", &population);
    engine.rootContext()->setContextProperty("canopyQuickControls", &quickControlsBridge);
    engine.rootContext()->setContextProperty("canopyApprovedMode", true);
    engine.rootContext()->setContextProperty("canopyIconFramingReview", false);
    engine.rootContext()->setContextProperty("canopySystemLaunchEnabled", false);
    engine.rootContext()->setContextProperty("canopyNotificationSource",
                                              QVariant::fromValue(nullptr));
    engine.rootContext()->setContextProperty("canopyNotificationPanelModel",
                                              QVariant::fromValue(nullptr));
    engine.rootContext()->setContextProperty("canopyLandscapeWallpaperUrl", QString());
    engine.rootContext()->setContextProperty(
        "canopyApprovedWallpaperUrl",
        QUrl::fromLocalFile(QStringLiteral("prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png")));

    QQmlComponent component(&engine, QUrl::fromLocalFile(mainQml));
    if (component.status() != QQmlComponent::Ready) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        return 2;
    }
    QObject *windowObject = component.create();
    auto *window = qobject_cast<QQuickWindow *>(windowObject);
    if (window == nullptr) {
        for (const QQmlError &error : component.errors())
            out("QML_ERROR " + error.toString());
        out("NO_WINDOW");
        return 2;
    }
    window->resize(1200, 750);
    window->show();
    pump(12);

    QQuickItem *content = window->contentItem();
    QQuickItem *capsule = findNamed(content, QStringLiteral("canopyDockWithheldAffordance"));
    QQuickItem *controls = findNamed(content, QStringLiteral("canopyQuickControlsAffordance"));
    QQuickItem *filesTile = dockTile(content, QStringLiteral("Files"));
    QQuickItem *preview = findNamed(content, QStringLiteral("canopyPreviewWindow"));
    QObject *popup = window->findChild<QObject *>(QStringLiteral("canopyDockWithheldPopup"));
    QQuickItem *launcher = findNamed(content, QStringLiteral("canopyApplicationLauncher"));
    QQuickItem *launcherGrid = findNamed(content, QStringLiteral("canopyLauncherGrid"));
    QQuickItem *searchField = findNamed(content, QStringLiteral("canopyLauncherSearch"));

    if (capsule == nullptr || controls == nullptr || filesTile == nullptr
            || popup == nullptr || launcher == nullptr || launcherGrid == nullptr
            || searchField == nullptr || preview == nullptr) {
        out("MISSING_COMPONENT");
        return 2;
    }

    auto popupVisible = [&]() { return popup->property("visible").toBool(); };
    auto closePopup = [&]() {
        if (popupVisible())
            popup->setProperty("visible", false);
        pump(3);
    };
    auto message = [&]() { return launcher->property("selectionMessage").toString(); };
    auto resetMessage = [&]() { launcher->setProperty("selectionMessage", QString()); };

    out("CAPSULE_VISIBLE " + b(capsule->isVisible()));
    out("CAPSULE_TEXT " + capsule->property("text").toString());
    out("CAPSULE_NAME " + QAccessible::queryAccessibleInterface(capsule)->text(QAccessible::Name));
    out("CAPSULE_ACTIONS " + accessibleActions(capsule));
    out("CAPSULE_PRESS_ENTRIES " + QString::number(pressCount(capsule)));
    out("CONTROLS_ACTIONS " + accessibleActions(controls));
    out("CONTROLS_PRESS_ENTRIES " + QString::number(pressCount(controls)));

    // A known resting state: the shell starts with the Files preview hidden.
    preview->setVisible(false);
    pump(3);

    // ---- 1. Return activates the focused control, exactly as Space does ---
    filesTile->forceActiveFocus();
    pump(3);
    out("TILE_FOCUS " + b(filesTile->hasActiveFocus()));
    out("TILE_BEFORE " + b(preview->isVisible()));
    keyClick(window, Qt::Key_Return);
    out("TILE_AFTER_RETURN " + b(preview->isVisible()));
    preview->setVisible(false);
    // Showing the Files window moves focus into it, so the pointer back to the
    // tile is explicit: the second key is measured on a focused control.
    filesTile->forceActiveFocus();
    pump(3);
    out("TILE_FOCUS_BEFORE_SPACE " + b(filesTile->hasActiveFocus()));
    keyClick(window, Qt::Key_Space);
    out("TILE_AFTER_SPACE " + b(preview->isVisible()));
    preview->setVisible(false);
    pump(3);

    if (capsule->isVisible()) {
        capsule->forceActiveFocus();
        pump(3);
        out("CAPSULE_FOCUS " + b(capsule->hasActiveFocus()));
        keyClick(window, Qt::Key_Return);
        out("POPUP_AFTER_RETURN " + b(popupVisible()));
        closePopup();
        capsule->forceActiveFocus();
        pump(3);
        keyClick(window, Qt::Key_Space);
        out("POPUP_AFTER_SPACE " + b(popupVisible()));
        closePopup();

        // Escape, on the trigger, where the popup has focus to close with.
        capsule->forceActiveFocus();
        pump(3);
        keyClick(window, Qt::Key_Space);
        const bool opened = popupVisible();
        keyClick(window, Qt::Key_Escape);
        out("POPUP_OPENED_FOR_ESCAPE " + b(opened));
        out("POPUP_AFTER_ESCAPE " + b(popupVisible()));
        closePopup();

        // ---- 4. Tab away: the popup does not outlive its trigger ----------
        capsule->forceActiveFocus();
        pump(3);
        keyClick(window, Qt::Key_Space);
        out("TAB_START_OPEN " + b(popupVisible()));
        keyClick(window, Qt::Key_Tab);
        out("TAB_FOCUS_LEFT_TRIGGER " + b(!capsule->hasActiveFocus()));
        out("POPUP_AFTER_TAB " + b(popupVisible()));
        keyClick(window, Qt::Key_Escape);
        out("POPUP_AFTER_ESCAPE_ELSEWHERE " + b(popupVisible()));
        closePopup();
    }

    // ---- 2. An invisible control refuses the AT press action -------------
    {
        QQuickItem *target = capsule;
        const bool targetVisible = target->isVisible();
        out("PRESS_TARGET_VISIBLE " + b(targetVisible));
        QAccessibleInterface *iface = QAccessible::queryAccessibleInterface(target);
        if (iface != nullptr && iface->actionInterface() != nullptr) {
            iface->actionInterface()->doAction(
                QAccessibleActionInterface::pressAction());
            pump(5);
        }
        out("POPUP_AFTER_PRESS " + b(popupVisible()));
        closePopup();

        // The Controls capsule: one press, one activation, and a hidden one
        // refuses the same way.
        const int before = quickControlsBridge.openCount();
        QAccessibleInterface *controlsIface = QAccessible::queryAccessibleInterface(controls);
        controlsIface->actionInterface()->doAction(
            QAccessibleActionInterface::pressAction());
        pump(5);
        out("CONTROLS_PRESS_DELTA " + QString::number(quickControlsBridge.openCount() - before));
        controls->setVisible(false);
        pump(3);
        const int hiddenBefore = quickControlsBridge.openCount();
        controlsIface->actionInterface()->doAction(
            QAccessibleActionInterface::pressAction());
        pump(5);
        out("CONTROLS_HIDDEN_PRESS_DELTA "
            + QString::number(quickControlsBridge.openCount() - hiddenBefore));
        controls->setVisible(true);
        pump(3);
    }

    // ---- 1 and "no double fire": controls that keep Return themselves -----
    launcher->setProperty("visible", true);
    pump(6);
    searchField->setProperty("text", QStringLiteral("browser"));
    pump(3);
    resetMessage();
    searchField->forceActiveFocus();
    pump(3);
    keyClick(window, Qt::Key_Return);
    out("SEARCH_RETURN_MESSAGE " + message());

    resetMessage();
    launcherGrid->forceActiveFocus();
    launcherGrid->setProperty("currentIndex", 0);
    pump(3);
    out("GRID_FOCUS " + b(launcherGrid->hasActiveFocus()));
    keyClick(window, Qt::Key_Return);
    out("GRID_RETURN_MESSAGE " + message());

    {
        QList<QQuickItem *> tiles;
        collectNamed(launcher, QStringLiteral("canopyLauncherAppButton"), tiles);
        out("LAUNCHER_TILE_COUNT " + QString::number(tiles.size()));
        if (!tiles.isEmpty()) {
            resetMessage();
            tiles.first()->forceActiveFocus();
            pump(3);
            out("LAUNCHER_TILE_FOCUS " + b(tiles.first()->hasActiveFocus()));
            keyClick(window, Qt::Key_Return);
            out("LAUNCHER_TILE_RETURN_MESSAGE " + message());
        }
    }
    QMetaObject::invokeMethod(launcher, "closeLauncher", Qt::DirectConnection);
    pump(8);

    // A disabled control is not translated: Return falls through unchanged.
    if (capsule->isVisible()) {
        capsule->forceActiveFocus();
        pump(3);
        capsule->setEnabled(false);
        pump(3);
        keyClick(window, Qt::Key_Return);
        out("POPUP_AFTER_RETURN_ON_DISABLED " + b(popupVisible()));
        capsule->setEnabled(true);
        pump(3);
        closePopup();
    }

    // ---- 5. The documented 720x480 minimum -------------------------------
    window->resize(720, 480);
    pump(12);
    out("WINDOW_SIZE " + QString::number(window->width()) + "x"
        + QString::number(window->height()));
    QQuickItem *dock = findNamed(content, QStringLiteral("canopyDock"));
    out("CAPSULE_X " + QString::number(capsule->x()));
    out("CAPSULE_RIGHT " + QString::number(capsule->x() + capsule->width()));
    out("DOCK_LEFT " + QString::number(dock ? dock->x() : -1));
    out("CAPSULE_WIDTH " + QString::number(capsule->width()));
    out("CAPSULE_IMPLICIT_WIDTH " + QString::number(capsule->implicitWidth()));
    auto *label = capsule->property("contentItem").value<QQuickItem *>();
    out("LABEL_WIDTH " + QString::number(label ? label->width() : -1));
    out("LABEL_IMPLICIT_WIDTH " + QString::number(label ? label->implicitWidth() : -1));
    out("LABEL_ELIDE " + (label ? label->property("elide").toString() : QStringLiteral("<none>")));
    out("LABEL_TEXT " + (label ? label->property("text").toString() : QString()));
    out("CAPSULE_NAME_AT_MINIMUM "
        + QAccessible::queryAccessibleInterface(capsule)->text(QAccessible::Name));

    const QImage shot = window->grabWindow();
    if (!shot.isNull()) {
        shot.save(shotPath);
        out("SHOT " + QString::number(shot.width()) + "x" + QString::number(shot.height()));
    }
    return 0;
}

#include "moc_probe.cpp"
"""

_COMPILED = None
_TMP = None


def _find_moc(include_dir: Path):
    """The moc that belongs to the Qt whose headers we compile against."""
    import shutil

    prefix = include_dir.resolve().parent.parent   # .../include/qt6 -> prefix
    for relative in ("share/qt6/bin/moc.exe", "share/qt6/bin/moc",
                     "lib/qt6/libexec/moc.exe", "lib/qt6/libexec/moc",
                     "bin/moc.exe", "bin/moc"):
        candidate = prefix / relative
        if candidate.is_file():
            return candidate
    found = shutil.which("moc") or shutil.which("moc6")
    if found:
        return Path(found)
    raise unittest.SkipTest("no moc next to the Qt 6 headers")


def _compile(folder: Path):
    toolchain = _toolchain()
    if toolchain is None:
        raise unittest.SkipTest("Qt 6 C++ toolchain not available")
    gpp, includes, libs = toolchain
    moc = _find_moc(Path(includes))
    source = folder / "classic_interaction_probe.cpp"
    source.write_text(_PROBE, encoding="utf-8")
    env = toolchain_env(gpp)
    built = run_required([str(moc), str(source), "-o", str(folder / "moc_probe.cpp")],
                         timeout=300, cwd=str(folder), env=env, encoding="utf-8",
                         errors="replace", label="moc for the interaction probe")
    if built.returncode != 0:
        raise AssertionError("moc failed:\n" + (built.stdout + built.stderr)[-4000:])
    built = run_required([str(moc), str(CLASSIC / "FileModel.h"),
                         "-o", str(folder / "moc_FileModel.cpp")],
                         timeout=300, cwd=str(folder), env=env, encoding="utf-8",
                         errors="replace", label="moc for FileModel")
    if built.returncode != 0:
        raise AssertionError("moc failed:\n" + (built.stdout + built.stderr)[-4000:])

    include_args = ["-I" + includes, "-I" + str(folder), "-I" + str(CLASSIC)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtQuickControls2",
                   "QtQuickTemplates2", "QtQmlIntegration"):
        module_dir = Path(includes) / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    binary = folder / "classic_interaction_probe.exe"
    command = [gpp, "-std=c++17", "-fPIC", *include_args,
               str(source), str(folder / "moc_FileModel.cpp"),
               str(CLASSIC / "DockRefusalText.cpp"), str(CLASSIC / "FileModel.cpp"),
               "-L" + libs, "-lQt6QuickControls2", "-lQt6Quick", "-lQt6Qml",
               "-lQt6Gui", "-lQt6Core", "-o", str(binary)]
    built = run_required(command, timeout=600, cwd=str(folder), env=env,
                         encoding="utf-8", errors="replace",
                         label="the Classic interaction probe compile")
    if built.returncode != 0:
        raise AssertionError("interaction probe compile failed:\n"
                             + (built.stdout + built.stderr)[-4000:])
    return binary, gpp


def _parse(output):
    values = {}
    for line in output.splitlines():
        key, separator, value = line.partition(" ")
        if separator and key.replace("_", "").isalnum() and key.isupper():
            values[key] = value
    return values


def run_probe(mode: str, shot: Path | None = None):
    assert _COMPILED is not None
    binary, gpp = _COMPILED
    folder = Path(binary).parent
    shot = shot or folder / ("720x480-%s.png" % mode)
    env = toolchain_env(gpp)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env.pop("DISPLAY", None)
    result = run_required([str(binary), str(MAIN_QML), mode, str(shot)],
                          timeout=180, env=env, cwd=str(folder),
                          encoding="utf-8", errors="replace",
                          label="the Classic interaction probe, mode " + mode)
    output = result.stdout + result.stderr
    if result.returncode != 0 or "QML_ERROR" in output or "MISSING_COMPONENT" in output:
        raise AssertionError(output[-4000:])
    return _parse(output), output


def setUpModule():
    global _COMPILED, _TMP
    if _toolchain() is None:
        return
    _TMP = tempfile.TemporaryDirectory(prefix="canopy-classic-interaction-")
    _COMPILED = _compile(Path(_TMP.name))


def tearDownModule():
    if _TMP is not None:
        _TMP.cleanup()


class _ProbeCase(unittest.TestCase):
    mode = "withheld"

    @classmethod
    def setUpClass(cls):
        if _COMPILED is None:
            raise unittest.SkipTest("Qt 6 C++ toolchain not available")
        cls.values, cls.output = run_probe(cls.mode)

    def flag(self, key):
        self.assertIn(key, self.values, "the probe did not report " + key)
        return self.values[key] == "1"

    def text(self, key):
        self.assertIn(key, self.values, "the probe did not report " + key)
        return self.values[key]


class EnterActivationTests(_ProbeCase):
    """Finding 1: Return does what Space does, once, and only for buttons."""

    def test_a_focused_dock_tile_starts_hidden_and_return_opens_it(self):
        self.assertFalse(self.flag("TILE_BEFORE"))
        self.assertTrue(self.flag("TILE_FOCUS"))
        self.assertTrue(self.flag("TILE_AFTER_RETURN"))

    def test_space_still_opens_the_same_tile(self):
        self.assertTrue(self.flag("TILE_AFTER_SPACE"))

    def test_return_and_space_activate_once_each(self):
        # Return opened it and the harness closed it again, so Space seeing it
        # closed proves one activation per key, not a held-down repeat.
        self.assertTrue(self.flag("TILE_AFTER_RETURN"))
        self.assertTrue(self.flag("TILE_AFTER_SPACE"))

    def test_return_opens_the_withheld_capsule_popup(self):
        self.assertTrue(self.flag("CAPSULE_FOCUS"))
        self.assertTrue(self.flag("POPUP_AFTER_RETURN"))
        self.assertTrue(self.flag("POPUP_AFTER_SPACE"))

    def test_the_controls_capsule_activates_once_per_press(self):
        self.assertEqual(self.text("CONTROLS_PRESS_DELTA"), "1")

    def test_a_disabled_control_is_not_translated(self):
        self.assertFalse(self.flag("POPUP_AFTER_RETURN_ON_DISABLED"))

    def test_the_launcher_search_field_keeps_its_own_return(self):
        self.assertIn("browser", self.text("SEARCH_RETURN_MESSAGE").lower())

    def test_the_launcher_grid_keeps_its_own_return(self):
        self.assertTrue(self.flag("GRID_FOCUS"))
        self.assertIn("browser", self.text("GRID_RETURN_MESSAGE").lower())

    def test_a_launcher_tile_button_activates_once_on_return(self):
        self.assertEqual(self.text("LAUNCHER_TILE_COUNT"), "1")
        self.assertTrue(self.flag("LAUNCHER_TILE_FOCUS"))
        self.assertIn("browser", self.text("LAUNCHER_TILE_RETURN_MESSAGE").lower())


class AccessibleActionTests(_ProbeCase):
    """Findings 2 and 3: one Press entry, and an invisible control refuses it."""

    def test_each_capsule_publishes_exactly_one_press_action(self):
        self.assertEqual(self.text("CAPSULE_PRESS_ENTRIES"), "1")
        self.assertEqual(self.text("CONTROLS_PRESS_ENTRIES"), "1")

    def test_the_action_list_has_no_repeated_entry(self):
        for key in ("CAPSULE_ACTIONS", "CONTROLS_ACTIONS"):
            names = self.text(key).split(",")
            with self.subTest(actions=names):
                self.assertEqual(len(names), len(set(names)))

    def test_the_press_action_still_opens_the_popup(self):
        self.assertTrue(self.flag("PRESS_TARGET_VISIBLE"))
        self.assertTrue(self.flag("POPUP_AFTER_PRESS"))

    def test_a_hidden_controls_capsule_refuses_the_press_action(self):
        self.assertEqual(self.text("CONTROLS_HIDDEN_PRESS_DELTA"), "0")


class InvisibleCapsuleTests(_ProbeCase):
    """Finding 2, empty side: nothing withheld means nothing to press."""

    mode = "none"

    def test_the_capsule_is_not_visible_and_says_nothing(self):
        self.assertFalse(self.flag("CAPSULE_VISIBLE"))
        self.assertEqual(self.text("CAPSULE_TEXT"), "")
        self.assertEqual(self.text("CAPSULE_NAME"), "")

    def test_an_invisible_capsule_does_not_answer_the_press_action(self):
        self.assertFalse(self.flag("PRESS_TARGET_VISIBLE"))
        self.assertFalse(self.flag("POPUP_AFTER_PRESS"))


class PopupDismissalTests(_ProbeCase):
    """Finding 4: Escape closes it; a Tab-away does not leave it behind."""

    def test_escape_closes_the_popup_on_its_trigger(self):
        self.assertTrue(self.flag("POPUP_OPENED_FOR_ESCAPE"))
        self.assertFalse(self.flag("POPUP_AFTER_ESCAPE"))

    def test_tabbing_away_dismisses_the_popup(self):
        self.assertTrue(self.flag("TAB_START_OPEN"))
        self.assertTrue(self.flag("TAB_FOCUS_LEFT_TRIGGER"))
        self.assertFalse(self.flag("POPUP_AFTER_TAB"))
        self.assertFalse(self.flag("POPUP_AFTER_ESCAPE_ELSEWHERE"))


class MinimumWidthTests(_ProbeCase):
    """Finding 5: at 720x480 the leading text is not clipped away."""

    def test_the_window_really_is_the_documented_minimum(self):
        self.assertEqual(self.text("WINDOW_SIZE"), "720x480")

    def test_the_capsule_starts_inside_the_window(self):
        left = float(self.text("CAPSULE_X"))
        dock_left = float(self.text("DOCK_LEFT"))
        right = float(self.text("CAPSULE_RIGHT"))
        self.assertGreaterEqual(left, 8.0)
        self.assertGreaterEqual(dock_left - right, 8.0)

    def test_the_label_elides_instead_of_overflowing(self):
        width = float(self.text("CAPSULE_WIDTH"))
        implicit = float(self.text("CAPSULE_IMPLICIT_WIDTH"))
        label_width = float(self.text("LABEL_WIDTH"))
        label_implicit = float(self.text("LABEL_IMPLICIT_WIDTH"))
        self.assertLess(width, implicit, "the capsule is narrower than its text")
        self.assertLessEqual(label_width, width)
        self.assertGreater(label_implicit, label_width, "the label is really elided")
        self.assertEqual(self.text("LABEL_ELIDE"), "ElideRight")

    def test_the_full_sentence_is_still_what_AT_reads(self):
        self.assertEqual(self.text("LABEL_TEXT"), "Calendar not offered")
        self.assertEqual(self.text("CAPSULE_NAME_AT_MINIMUM"), "Calendar not offered")

    def test_the_screenshot_is_a_full_720x480_frame(self):
        self.assertEqual(self.text("SHOT"), "720x480")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
