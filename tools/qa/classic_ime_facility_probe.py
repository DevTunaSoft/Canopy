#!/usr/bin/env python3
"""Measure the Classic shell's input-method states with a real QPA IME.

Why this exists
---------------
``tools/qa/state_matrix.py`` reports 523 states with no test.  The triage
(``docs/evidence/state-matrix-triage-20261206.md``) put 18 of them in the
``input-method=active`` column and called them facility-bound: reachable only
with an input-method engine, which this host does not have.  The facility is
real but it is not a daemon: an input method reaches a Qt application through
exactly one seam, ``QPlatformInputContext``, which is where ibus and fcitx plug
in.  This probe installs a scripted context on that seam (Qt's own
``QInputMethodPrivate::testContext`` hook), so the QML under test receives the
same ``QInputMethodEvent`` stream it would get from an engine.  Nothing in
``prototype/classic`` is mocked: the components are imported by directory and
loaded in an offscreen window.

What is *not* measured is key interception.  An engine consumes keys through
``QPlatformInputContext::filterEvent`` before the shell sees them, but Qt's
``testContext`` hook is not on that path, so modelling it here would measure the
harness.  These states are measured where the shell actually reacts: what the
preedit does to the query, to the focus owner and to the pixels.

The states covered, and why each one is worth a test:

* ``launcher/none/idle/overlays/unlocked/active`` and
  ``launcher/none/hover-dock/overlays/unlocked/active`` and
  ``launcher/none/hover-panel/overlays/unlocked/active`` -- the launcher's
  search field composing.  ``searchQuery`` aliases ``TextField.text``, which
  during composition carries the *committed* text only; if that alias ever
  moved to ``displayText`` the app grid would filter on candidate text and a
  commit would land on a result list the user never chose.
* ``closed/none/idle/window-content/unlocked/active`` and
  ``closed/none/hover-dock/window-content/unlocked/active`` -- the Files
  window's search field composing.  ``onTextChanged`` feeds
  ``preview.setSearch(text)``, so the same rule must hold with no shell panel
  open, including while the pointer is on the dock.

Usage
-----
    python tools/qa/classic_ime_facility_probe.py --mode launcher-idle
    python tools/qa/classic_ime_facility_probe.py --mode launcher-hover-dock --json

``--classic PATH`` points the probe at another classic directory (a scratch
copy), which is how a mutation is proved RED without editing the pinned tree.

Exit codes: 0 the measurement ran; 2 the scene or probe could not be built;
3 no Qt 6 C++ toolchain.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
CLASSIC_REL = Path("prototype") / "classic"

LAUNCHER_IDLE = "launcher-idle"
LAUNCHER_HOVER_DOCK = "launcher-hover-dock"
LAUNCHER_HOVER_PANEL = "launcher-hover-panel"
PREVIEW_IDLE = "preview-idle"
PREVIEW_HOVER_DOCK = "preview-hover-dock"
MODES = (LAUNCHER_IDLE, LAUNCHER_HOVER_DOCK, LAUNCHER_HOVER_PANEL,
         PREVIEW_IDLE, PREVIEW_HOVER_DOCK)

# Object names the claim is about.  A renamed component is a different shell,
# not a passing test.
LAUNCHER = "canopyApplicationLauncher"
PREVIEW = "canopyPreviewWindow"
LAUNCHER_SEARCH = "canopyLauncherSearch"
PREVIEW_SEARCH = "canopyPreviewSearch"
DOCK_TILE = "canopyFacDockTile"
SEARCH_INSET = 4
PLUGIN_KEY = "canopyprobe"

# ---------------------------------------------------------------------------
# Scenes: the real components, imported by directory, dock underneath the
# overlay exactly as Main.qml composes them (the dismiss scrim does not accept
# hover, so a dock tile is still hoverable while a panel is open).
# ---------------------------------------------------------------------------
LAUNCHER_SCENE = '''import QtQuick
import "@CLASSIC@"

Rectangle {
    id: host
    color: "#3a4a5a"
    width: 1200
    height: 750

    Row {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 22
        spacing: 8
        DockTile { objectName: "@TILE@"; iconName: "Files" }
    }
    LauncherOverlay {
        id: launcher
        objectName: "@LAUNCHER@"
        anchors.fill: parent
    }
}
'''

PREVIEW_SCENE = '''import QtQuick
import "@CLASSIC@"

Rectangle {
    id: host
    color: "#3a4a5a"
    width: 900
    height: 600

    Row {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 8
        spacing: 8
        DockTile { objectName: "@TILE@"; iconName: "Files" }
    }
    PreviewWindow {
        id: preview
        objectName: "@PREVIEW@"
        x: 10
        y: 10
        width: 880
        height: 520
    }
}
'''

# ---------------------------------------------------------------------------
# The compiled measurement.
# ---------------------------------------------------------------------------
PROBE_SOURCE = r'''
#include <QCoreApplication>
#include <QGuiApplication>
#include <QHoverEvent>
#include <QImage>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickItem>
#include <QQuickView>
#include <QQuickWindow>
#include <QTest>
#include <private/qinputmethod_p.h>
#include <qpa/qplatforminputcontext.h>
#include "FileModel.h"
#include <cstdio>

// The input method is the plugin the run env loads (QT_IM_MODULE).  This is
// the seam an engine uses; the probe only speaks to it through QObject
// properties and Q_INVOKABLEs, so the shell under test cannot tell the
// difference between this and fcitx.
static QObject *ime()
{
    return QInputMethodPrivate::get(QGuiApplication::inputMethod())
        ->platformInputContext();
}

static void imeCompose(const QString &preedit)
{
    if (QObject *context = ime())
        QMetaObject::invokeMethod(context, "compose", Q_ARG(QString, preedit));
}

static void imeCommit(const QString &text)
{
    if (QObject *context = ime())
        QMetaObject::invokeMethod(context, "commit", Q_ARG(QString, text));
}

static void factBool(const char *key, bool value)
{
    printf("b %s %d\n", key, value ? 1 : 0);
    fflush(stdout);
}

static void factInt(const char *key, int value)
{
    printf("i %s %d\n", key, value);
    fflush(stdout);
}

static void factText(const char *key, const QString &value)
{
    printf("s %s %s\n", key, value.toUtf8().constData());
    fflush(stdout);
}

static QQuickItem *findByName(QQuickItem *root, const QString &name)
{
    if (!root)
        return nullptr;
    if (root->objectName() == name)
        return root;
    for (QQuickItem *child : root->childItems())
        if (QQuickItem *hit = findByName(child, name))
            return hit;
    return nullptr;
}

static void hover(QQuickView *view, const QPointF &scenePoint)
{
    const QPointF global = view->mapToGlobal(scenePoint.toPoint());
    QHoverEvent enter(QEvent::HoverEnter, scenePoint, global, QPointF());
    QCoreApplication::sendEvent(view, &enter);
    QHoverEvent move(QEvent::HoverMove, scenePoint, global, scenePoint);
    QCoreApplication::sendEvent(view, &move);
    QTest::qWait(140);
}

static QImage grab(QQuickView *view) { return view->grabWindow(); }

static QRectF sceneRectOf(QQuickItem *item)
{
    return QRectF(item->mapToScene(QPointF(0, 0)),
                  QSizeF(item->width(), item->height()));
}

// Pixels inside an item's scene rectangle that differ between two grabs: the
// composition is only real if it is painted, not merely a property.
static int changedPixels(const QImage &left, const QImage &right,
                         const QRectF &sceneRect)
{
    const QRect rect = sceneRect.toRect().adjusted(@INSET@, @INSET@,
                                                   -@INSET@, -@INSET@);
    const QRect clip = rect.intersected(QRect(QPoint(0, 0), left.size()));
    int changed = 0;
    for (int y = clip.top(); y <= clip.bottom(); ++y)
        for (int x = clip.left(); x <= clip.right(); ++x) {
            const QRgb a = left.pixel(x, y), b = right.pixel(x, y);
            if (qAbs(qRed(a) - qRed(b)) + qAbs(qGreen(a) - qGreen(b))
                    + qAbs(qBlue(a) - qBlue(b)) > 24)
                ++changed;
        }
    return changed;
}

static void openLauncher(QQuickView *view, const QString &launcherName)
{
    QQuickItem *launcher = findByName(view->rootObject(), launcherName);
    factBool("launcher_present", launcher != nullptr);
    if (!launcher)
        return;
    factBool("opened_by_call", QMetaObject::invokeMethod(launcher, "openLauncher"));
    QTest::qWait(260);
    factBool("opened", launcher->property("opened").toBool());
    factBool("visible", launcher->isVisible());
    factInt("filtered_all", launcher->property("filteredCount").toInt());
}

static void measureLauncher(QQuickView *view, const QString &mode)
{
    openLauncher(view, "@LAUNCHER@");
    QQuickItem *launcher = findByName(view->rootObject(), "@LAUNCHER@");
    QQuickItem *search = findByName(view->rootObject(), "@LSEARCH@");
    QQuickItem *tile = findByName(view->rootObject(), "@TILE@");
    factBool("search_present", search != nullptr);
    factBool("tile_present", tile != nullptr);
    if (!launcher || !search || !tile)
        return;

    search->forceActiveFocus();
    QTest::qWait(180);
    factBool("search_focused", view->activeFocusItem() == search);
    factBool("ime_focus_is_search", QGuiApplication::focusObject() == search);

    const QRectF field(sceneRectOf(search));
    QImage empty = grab(view);

    imeCompose(QString::fromUtf8("にほ"));
    QTest::qWait(200);
    factBool("composing", search->property("inputMethodComposing").toBool());
    factText("text_during", search->property("text").toString());
    factText("display_during", search->property("displayText").toString());
    factText("query_during", launcher->property("searchQuery").toString());
    factInt("filtered_during", launcher->property("filteredCount").toInt());
    QImage during = grab(view);
    factInt("pixels_during", changedPixels(empty, during, field));

    if (mode != "launcher-idle") {
        const bool dock = mode == "launcher-hover-dock";
        const QPointF at = dock
            ? tile->mapToScene(QPointF(tile->width() / 2, tile->height() / 2))
            : launcher->mapToScene(QPointF(launcher->width() / 2,
                                           launcher->height() / 2));
        hover(view, at);
        factBool("dock_hovered", dock && tile->property("hovered").toBool());
        factBool("opened_after_hover", launcher->property("opened").toBool());
        factBool("composing_after_hover",
                 search->property("inputMethodComposing").toBool());
        factBool("focus_after_hover_is_search", view->activeFocusItem() == search);
        factInt("filtered_after_hover", launcher->property("filteredCount").toInt());
        QImage hovered = grab(view);
    }

    imeCompose(QString::fromUtf8("ふ"));
    QTest::qWait(120);
    imeCommit(QStringLiteral("Fi"));
    QTest::qWait(220);
    factText("text_after_commit", search->property("text").toString());
    factText("query_after_commit", launcher->property("searchQuery").toString());
    factInt("filtered_after_commit", launcher->property("filteredCount").toInt());
    factBool("opened_after_commit", launcher->property("opened").toBool());
    factBool("focus_after_commit_is_search", view->activeFocusItem() == search);
    QImage committed = grab(view);
    factInt("pixels_after_commit", changedPixels(during, committed, field));
}

static void measurePreview(QQuickView *view, const QString &mode)
{
    QQuickItem *preview = findByName(view->rootObject(), "@PREVIEW@");
    QQuickItem *search = findByName(view->rootObject(), "@PSEARCH@");
    QQuickItem *tile = findByName(view->rootObject(), "@TILE@");
    factBool("preview_present", preview != nullptr);
    factBool("search_present", search != nullptr);
    factBool("tile_present", tile != nullptr);
    if (!preview || !search || !tile)
        return;

    search->forceActiveFocus();
    QTest::qWait(220);
    factBool("search_focused", view->activeFocusItem() == search);
    factBool("ime_focus_is_search", QGuiApplication::focusObject() == search);
    factText("query_before", preview->property("searchQuery").toString());
    factInt("entries_all", preview->property("entryCount").toInt());
    const QRectF field(sceneRectOf(search));
    QImage empty = grab(view);

    imeCompose(QString::fromUtf8("にほ"));
    QTest::qWait(200);
    factBool("composing", search->property("inputMethodComposing").toBool());
    factText("text_during", search->property("text").toString());
    factText("display_during", search->property("displayText").toString());
    factText("query_during", preview->property("searchQuery").toString());
    factInt("entries_during", preview->property("entryCount").toInt());
    QImage during = grab(view);
    factInt("pixels_during", changedPixels(empty, during, field));

    if (mode == "preview-hover-dock") {
        hover(view, tile->mapToScene(QPointF(tile->width() / 2,
                                             tile->height() / 2)));
        factBool("dock_hovered", tile->property("hovered").toBool());
        factBool("composing_after_hover",
                 search->property("inputMethodComposing").toBool());
        factBool("focus_after_hover_is_search", view->activeFocusItem() == search);
        factText("query_after_hover", preview->property("searchQuery").toString());
    }

    imeCompose(QString::fromUtf8("ふ"));
    QTest::qWait(120);
    imeCommit(QStringLiteral("a"));
    QTest::qWait(260);
    factText("text_after_commit", search->property("text").toString());
    factText("query_after_commit", preview->property("searchQuery").toString());
    factInt("entries_after_commit", preview->property("entryCount").toInt());
    factBool("focus_after_commit_is_search", view->activeFocusItem() == search);
    QImage committed = grab(view);
    factInt("pixels_after_commit", changedPixels(during, committed, field));
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3) {
        printf("usage: probe <scene.qml> <mode>\n");
        return 3;
    }
    const QString mode = QString::fromLocal8Bit(argv[2]);
    // PreviewWindow imports Canopy.Classic for its FileModel; registering the
    // real type is what the product's module build does.
    qmlRegisterType<FileModel>("Canopy.Classic", 1, 0, "FileModel");

    QQuickView view;
    view.engine()->rootContext()->setContextProperty("canopyApprovedMode", false);
    view.engine()->rootContext()->setContextProperty("canopyOwnerIconsPreview", false);
    view.engine()->rootContext()->setContextProperty("canopySystemLaunchEnabled", false);
    view.setSource(QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
    if (view.status() != QQuickView::Ready) {
        for (const QQmlError &error : view.errors())
            printf("s load_error %s\n", error.toString().toUtf8().constData());
        return 2;
    }
    view.resize(1200, 750);
    view.show();
    (void)QTest::qWaitForWindowExposed(&view);
    QTest::qWait(220);
    factBool("ime_installed", ime() != nullptr);

    if (mode.startsWith(QStringLiteral("launcher")))
        measureLauncher(&view, mode);
    else if (mode.startsWith(QStringLiteral("preview")))
        measurePreview(&view, mode);
    else {
        printf("unknown mode\n");
        return 3;
    }
    return 0;
}
'''

# The input method itself: a QPA platform input-context plugin, the same kind
# of shared object ibus and fcitx ship.  QT_IM_MODULE picks it by key.
PLUGIN_SOURCE = r'''
#include <QGuiApplication>
#include <QInputMethodEvent>
#include <QObject>
#include <qpa/qplatforminputcontext.h>
#include <qpa/qplatforminputcontextplugin_p.h>

class ScriptedIme : public QPlatformInputContext
{
    Q_OBJECT
    Q_PROPERTY(bool composing READ composing NOTIFY changed)
public:
    bool isValid() const override { return true; }
    bool composing() const { return m_composing; }
    Q_INVOKABLE void compose(const QString &preedit)
    {
        QObject *target = QGuiApplication::focusObject();
        if (!target)
            return;
        m_composing = true;
        QInputMethodEvent event(preedit, {});
        QCoreApplication::sendEvent(target, &event);
        emit changed();
    }
    Q_INVOKABLE void commit(const QString &text)
    {
        QObject *target = QGuiApplication::focusObject();
        if (!target)
            return;
        QInputMethodEvent event;
        event.setCommitString(text);
        QCoreApplication::sendEvent(target, &event);
        m_composing = false;
        emit changed();
    }
signals:
    void changed();

private:
    bool m_composing = false;
};

class ScriptedImePlugin : public QPlatformInputContextPlugin
{
    Q_OBJECT
    Q_PLUGIN_METADATA(
        IID "org.qt-project.Qt.QPlatformInputContextFactoryInterface.5.1"
        FILE "canopy_ime.json")
public:
    QPlatformInputContext *create(const QString &key,
                                  const QStringList &) override
    {
        return key.compare(QStringLiteral("canopyprobe"),
                           Qt::CaseInsensitive) ? nullptr : new ScriptedIme;
    }
};

#include "plugin.moc"
'''

PLUGIN_METADATA = '{"Keys": ["canopyprobe"]}\n'


# ---------------------------------------------------------------------------
# Facts.
# ---------------------------------------------------------------------------
def parse_facts(text: str) -> Dict[str, object]:
    facts: Dict[str, object] = {}
    for raw in text.splitlines():
        parts = raw.rstrip("\r\n").split(" ", 2)
        if len(parts) != 3:
            continue
        kind, key, value = parts
        if kind == "b" and value in ("0", "1"):
            facts[key] = value == "1"
        elif kind == "i" and re.fullmatch(r"-?\d+", value):
            facts[key] = int(value)
        elif kind == "s":
            facts[key] = value
    return facts


@dataclass(frozen=True)
class Verdict:
    state: str
    reasons: Tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.state == "pass"

    def to_dict(self) -> Dict[str, object]:
        return {"state": self.state, "reasons": list(self.reasons)}


def _check(facts: Mapping[str, object], wanted) -> list:
    reasons = []
    for key, value in wanted:
        if key not in facts:
            reasons.append(f"{key}-not-measured")
        elif facts[key] != value:
            reasons.append(f"{key}={facts[key]!r}")
    return reasons


def _compose_legs(facts, filtered_key, query_key, commit):
    """The composition legs shared by both fields: preedit never reaches the
    query, the commit does, and both are painted."""
    return _check(facts, (
        ("search_focused", True),
        ("ime_focus_is_search", True),
        ("ime_installed", True),
        ("composing", True),
        ("text_during", ""),
        ("display_during", "にほ"),
        (query_key, ""),
        (filtered_key, facts.get("filtered_all", facts.get("entries_all"))),
        ("text_after_commit", commit),
        ("focus_after_commit_is_search", True),
    ))


def classify_launcher(facts: Mapping[str, object], mode: str) -> Verdict:
    reasons = _check(facts, (
        ("launcher_present", True), ("search_present", True), ("tile_present", True),
        ("opened_by_call", True), ("opened", True), ("visible", True),
        ("opened_after_commit", True),
    ))
    reasons += _compose_legs(facts, "filtered_during", "query_during", "Fi")
    reasons += _check(facts, (("query_after_commit", "Fi"),))
    filtered = facts.get("filtered_all")
    if not isinstance(filtered, int) or filtered < 2:
        reasons.append("no-app-grid-to-filter")
    elif not isinstance(facts.get("filtered_after_commit"), int) \
            or facts["filtered_after_commit"] >= filtered:
        reasons.append("commit-did-not-filter")
    if not isinstance(facts.get("filtered_during"), int) \
            or facts["filtered_during"] != filtered:
        reasons.append("preedit-filtered-the-grid")
    for key in ("pixels_during", "pixels_after_commit"):
        if key in facts and not (isinstance(facts[key], int) and facts[key] >= 1):
            reasons.append(f"{key}-not-painted")
    if mode != LAUNCHER_IDLE:
        dock = mode == LAUNCHER_HOVER_DOCK
        reasons += _check(facts, (
            ("opened_after_hover", True),
            ("composing_after_hover", True),
            ("focus_after_hover_is_search", True),
            ("filtered_after_hover", filtered),
        ))
        if dock and facts.get("dock_hovered") is not True:
            reasons.append("dock-not-hovered-under-the-open-panel")
        if not dock and facts.get("dock_hovered") is not False:
            reasons.append("panel-hover-reported-as-dock-hover")
    return Verdict("pass" if not reasons else "fail", tuple(reasons))


def classify_preview(facts: Mapping[str, object], mode: str) -> Verdict:
    reasons = _check(facts, (
        ("preview_present", True), ("search_present", True), ("tile_present", True),
        ("query_before", ""),
    ))
    # The preview has no shell panel, so its query/filter keys differ.
    reasons += _check(facts, (
        ("ime_installed", True), ("search_focused", True),
        ("ime_focus_is_search", True), ("composing", True),
        ("text_during", ""), ("display_during", "にほ"), ("query_during", ""),
        ("text_after_commit", "a"), ("query_after_commit", "a"),
        ("focus_after_commit_is_search", True),
    ))
    # The file list is empty in an offscreen home, so the count is not the
    # evidence.  query_during/query_after_commit are: they are the exact string
    # PreviewWindow hands to fileModel.setSearch().
    if mode == PREVIEW_HOVER_DOCK:
        reasons += _check(facts, (
            ("dock_hovered", True), ("composing_after_hover", True),
            ("focus_after_hover_is_search", True), ("query_after_hover", ""),
        ))
    for key in ("pixels_during", "pixels_after_commit"):
        if not (isinstance(facts.get(key), int) and facts[key] >= 1):
            reasons.append(f"{key}-not-painted")
    return Verdict("pass" if not reasons else "fail", tuple(reasons))


CLASSIFIERS = {
    LAUNCHER_IDLE: lambda facts: classify_launcher(facts, LAUNCHER_IDLE),
    LAUNCHER_HOVER_DOCK: lambda facts: classify_launcher(facts, LAUNCHER_HOVER_DOCK),
    LAUNCHER_HOVER_PANEL: lambda facts: classify_launcher(facts, LAUNCHER_HOVER_PANEL),
    PREVIEW_IDLE: lambda facts: classify_preview(facts, PREVIEW_IDLE),
    PREVIEW_HOVER_DOCK: lambda facts: classify_preview(facts, PREVIEW_HOVER_DOCK),
}


# ---------------------------------------------------------------------------
# Build and run.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Toolchain:
    gpp: Path
    includes: Path
    libs: Path

    @property
    def bindir(self) -> Path:
        return self.gpp.parent


@dataclass
class Run:
    mode: str
    returncode: int
    output: str
    facts: Dict[str, object] = field(default_factory=dict)
    verdict: Optional[Verdict] = None

    def to_dict(self) -> Dict[str, object]:
        return {"mode": self.mode, "returncode": self.returncode,
                "verdict": self.verdict.to_dict() if self.verdict else None,
                "facts": self.facts, "output": self.output}


class ProbeUnavailable(RuntimeError):
    """No Qt 6 C++ toolchain; callers skip, they never pass."""


class ProbeError(RuntimeError):
    """The probe exists but could not be built or run."""


def _first_existing(candidates) -> Optional[str]:
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def toolchain() -> Optional[Toolchain]:
    # The compiler must match the Qt build: a WinLibs g++ linked against an
    # MSYS2 Qt fails at link with crt stubs, so the qmake's own sibling compiler
    # wins over whatever is first on PATH.
    qmake = os.environ.get("CANOPY_QT_QMAKE") or _first_existing((
        shutil.which("qmake6"), "C:/msys64/ucrt64/bin/qmake6.exe", "/usr/bin/qmake6"))
    sibling = str(Path(qmake).with_name("g++.exe")) if qmake else None
    gpp = os.environ.get("CANOPY_QT_GPP") or _first_existing((
        sibling, shutil.which("g++"), "/usr/bin/g++"))
    if not gpp:
        return None
    if qmake:
        def query(flag: str) -> str:
            result = subprocess.run([qmake, "-query", flag], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=30, check=False)
            return result.stdout.decode("utf-8", "replace").strip()
        includes, libs = query("QT_INSTALL_HEADERS"), query("QT_INSTALL_LIBS")
    else:
        base = Path(gpp).resolve().parent.parent
        includes, libs = str(base / "include" / "qt6"), str(base / "lib")
    if not includes or not libs or not Path(includes).is_dir() or not Path(libs).is_dir():
        return None
    return Toolchain(Path(gpp), Path(includes), Path(libs))


def _build_env(toolchain_: Toolchain) -> Dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = str(toolchain_.bindir) + os.pathsep + env.get("PATH", "")
    return env


def _run_env(built: "Built") -> Dict[str, str]:
    env = _build_env(built.toolchain)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_BACKEND"] = "software"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
    # The input method is a plugin on the QPA seam, loaded the way a real one
    # is: by key.  A run without it measures ime_installed=False, never a pass.
    env["QT_IM_MODULE"] = PLUGIN_KEY
    env["QT_PLUGIN_PATH"] = str(built.workspace)
    env.pop("DISPLAY", None)
    return env


def _scene_text(mode: str, classic: Path) -> str:
    uri = classic.resolve().as_uri()
    if mode.startswith("launcher"):
        return (LAUNCHER_SCENE.replace("@CLASSIC@", uri)
                .replace("@LAUNCHER@", LAUNCHER).replace("@SEARCH@", LAUNCHER_SEARCH)
                .replace("@TILE@", DOCK_TILE))
    return (PREVIEW_SCENE.replace("@CLASSIC@", uri)
            .replace("@PREVIEW@", PREVIEW).replace("@SEARCH@", PREVIEW_SEARCH)
            .replace("@TILE@", DOCK_TILE))


def _probe_text() -> str:
    return (PROBE_SOURCE.replace("@LAUNCHER@", LAUNCHER)
            .replace("@PREVIEW@", PREVIEW).replace("@LSEARCH@", LAUNCHER_SEARCH)
            .replace("@PSEARCH@", PREVIEW_SEARCH)
            .replace("@TILE@", DOCK_TILE).replace("@INSET@", str(SEARCH_INSET)))


@dataclass
class Built:
    workspace: Path
    binary: Path
    scenes: Dict[str, Path]
    classic: Path
    toolchain: Toolchain


def _version_include(includes: Path, module: str) -> Optional[Path]:
    """The ``QtGui/<ver>`` dir private headers hang off: qmake puts it on -I."""
    module_dir = includes / module
    if not module_dir.is_dir():
        return None
    for child in sorted(module_dir.iterdir(), reverse=True):
        if child.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+", child.name):
            return child
    return None


def build(workspace: Path, classic: Optional[Path] = None) -> Built:
    toolchain_ = toolchain()
    if toolchain_ is None:
        raise ProbeUnavailable("Qt 6 C++ toolchain not available")
    classic = (classic or (ROOT / CLASSIC_REL)).resolve()
    if not classic.is_dir():
        raise ProbeError(f"classic directory not found: {classic}")
    workspace.mkdir(parents=True, exist_ok=True)
    scenes: Dict[str, Path] = {}
    for mode in MODES:
        scene = workspace / f"scene_{mode.replace('-', '_')}.qml"
        scene.write_text(_scene_text(mode, classic), encoding="utf-8")
        scenes[mode] = scene
    # The preview's FileModel is a real product type, not a double: copy its
    # two files and moc the header, the way the classic module build does.
    for name in ("FileModel.h", "FileModel.cpp"):
        shutil.copyfile(classic / name, workspace / name)
    source = workspace / "classic_ime_facility_probe.cpp"
    source.write_text(_probe_text(), encoding="utf-8")
    binary = workspace / ("classic_ime_facility_probe.exe" if os.name == "nt"
                          else "classic_ime_facility_probe")

    include_args = ["-I" + str(toolchain_.includes)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtTest"):
        if (toolchain_.includes / module).is_dir():
            include_args.append("-I" + str(toolchain_.includes / module))
    for module in ("QtCore", "QtGui"):
        versioned = _version_include(toolchain_.includes, module)
        if versioned is None:
            raise ProbeUnavailable(f"{module} private headers are not installed")
        include_args += ["-I" + str(versioned), "-I" + str(versioned / module)]
    moc_name = "moc.exe" if os.name == "nt" else "moc"
    moc = _first_existing((Path(toolchain_.bindir) / moc_name,
                           toolchain_.bindir.parent / "share" / "qt6" / "bin" / moc_name,
                           shutil.which("moc")))
    if moc is None:
        raise ProbeUnavailable("Qt moc is not installed")
    command = [str(toolchain_.gpp), "-std=c++17", "-fPIC", "-DQT_GUI_LIB",
               *include_args, str(source), "FileModel.cpp", "moc_FileModel.cpp",
               "-L" + str(toolchain_.libs),
               "-lQt6Quick", "-lQt6Qml", "-lQt6Gui", "-lQt6Core", "-lQt6Test",
               "-o", str(binary)]

    def compile_step(step: tuple, what: str) -> None:
        built_step = subprocess.run([str(part) for part in step], cwd=str(workspace),
                                    env=_build_env(toolchain_), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=300, check=False)
        if built_step.returncode != 0:
            raise ProbeError(f"{what} failed:\n"
                             + built_step.stdout.decode("utf-8", "replace")[-4000:])

    compile_step((moc, "-DQT_NO_DEBUG", "FileModel.h", "-o", "moc_FileModel.cpp"),
                 "FileModel moc")
    compile_step(tuple(command), "Qt probe compile")

    # The input method: moc the plugin, then link the shared object under a
    # platforminputcontexts/ directory that QT_PLUGIN_PATH will search.
    plugin_source = workspace / "canopy_ime_plugin.cpp"
    plugin_source.write_text(PLUGIN_SOURCE, encoding="utf-8")
    (workspace / "canopy_ime.json").write_text(PLUGIN_METADATA, encoding="utf-8")
    plugin_dir = workspace / "platforminputcontexts"
    plugin_dir.mkdir(exist_ok=True)
    plugin = plugin_dir / ("canopyime.dll" if os.name == "nt" else "canopyime.so")
    # QT_NO_DEBUG keeps moc's metadata byte in step with a release Qt build.
    compile_step((moc, "-DQT_NO_DEBUG", plugin_source.name, "-o", "plugin.moc"),
                 "input-method moc")
    compile_step((toolchain_.gpp, "-std=c++17", "-fPIC", "-shared", "-DQT_PLUGIN",
                  "-DQT_NO_DEBUG", *include_args, plugin_source.name,
                  "-L" + str(toolchain_.libs), "-lQt6Gui", "-lQt6Core",
                  "-o", str(plugin)), "input-method plugin link")
    return Built(workspace, binary, scenes, classic, toolchain_)


def run(built: Built, mode: str) -> Run:
    command = [str(built.binary), str(built.scenes[mode]), mode]
    result = subprocess.run(command, cwd=str(built.workspace),
                            env=_run_env(built), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=180, check=False)
    output = result.stdout.decode("utf-8", "replace")
    facts = parse_facts(output)
    return Run(mode, result.returncode, output, facts, CLASSIFIERS[mode](facts))


_WORKSPACES: Dict[str, Built] = {}


def check(mode: str, classic: Optional[Path] = None,
          workspace: Optional[Path] = None) -> Run:
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    classic_path = (classic or (ROOT / CLASSIC_REL)).resolve()
    if workspace is None:
        workspace = Path(tempfile.gettempdir()) / ("canopy-ime-facility-"
                                                   + str(os.getpid()))
    built = _WORKSPACES.get(str(classic_path))
    if built is None:
        built = build(workspace, classic_path)
        _WORKSPACES[str(classic_path)] = built
    return run(built, mode)


def report(run_: Run) -> str:
    lines = [f"mode: {run_.mode}", f"exit: {run_.returncode}",
             f"verdict: {run_.verdict.state if run_.verdict else 'unknown'}"]
    for reason in (run_.verdict.reasons if run_.verdict else ()):
        lines.append("REASON " + reason)
    lines.append("facts:")
    for key in sorted(run_.facts):
        lines.append(f"  {key} = {run_.facts[key]}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure the Classic shell's input-method states.")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--classic", default=None,
                        help="classic directory to measure (default: this tree)")
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(argv)
    if toolchain() is None:
        print("NOT_RUN: Qt 6 C++ toolchain not available", file=sys.stderr)
        return 3
    run_ = check(options.mode, Path(options.classic) if options.classic else None)
    print(json.dumps(run_.to_dict(), indent=2, sort_keys=True)
          if options.json else report(run_))
    return 0 if run_.verdict and run_.verdict.passed else 1


if __name__ == "__main__":
    sys.exit(main())
