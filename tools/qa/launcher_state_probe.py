#!/usr/bin/env python3
"""Prove the Classic launcher opened, or refuse to claim it.

Why this exists
---------------
The "launcher is open" state was demoted because the evidence cited for it was
``canopyLauncherGridSurface.visible``.  That property is bound to
``!launcher.catalogueEmpty``: it is true whenever the fixed catalogue is not
empty, so it stays true with the launcher closed and with no window at all.
The assertion passed even when ``openLauncher()`` was never called.  A visible
grid, a non-empty catalogue and a mapped window are each a *false positive*
for this state, and this probe refuses all three on their own.

What is accepted
----------------
Exactly one thing counts as the launcher being open: after the same call the
shell itself uses, three independent facts must all hold.

1. the overlay's ``opened`` went false -> true;
2. the overlay's *effective* visibility (``QQuickItem::isVisible``, which
   needs the item, its parents and its window) went false -> true;
3. the shared overlay focus stack recorded an open event under this overlay's
   own name (``launcher``) at its own rank (``2``), with a live dismiss
   handler owned by it.

They are reported separately and never in place of each other: two out of
three is a failure with the missing leg named.

The entry point
---------------
There is one, and it is the same shape as the quick-controls bridge's
``openControls()``: the QML method ``openLauncher()`` on the object named
``canopyApplicationLauncher`` (``toggleLauncher()`` wraps it for the
Ctrl+Space shortcut).  Everything that opens the launcher reaches that method:

* ``Ctrl+Space`` -> ``toggleLauncher()`` -> ``openLauncher()``;
* the Tux menu's "Browse applications" -> ``openLauncher()``;
* Help -> Browse Applications (``ShellMenuBar.showLauncherRequested``) ->
  ``openLauncher()``;
* the host's dock launch bridges, which reuse the overlay as their refusal
  surface, invoke it by name through ``QMetaObject::invokeMethod``;
* the compiled self-test invokes it by name.

The dock has no launcher button of its own; it reaches the method only to show
a refused launch.  That is reported as it is, not upgraded into a fourth
mechanism.

Usage
-----
    python tools/qa/launcher_state_probe.py                 # claim check
    python tools/qa/launcher_state_probe.py --mode no-open  # negative control
    python tools/qa/launcher_state_probe.py --mode detached # negative control
    python tools/qa/launcher_state_probe.py --json

Exit codes: 0 the launcher opened and every fact agrees; 1 the state is not
open (the reasons and any refused false positives are printed); 2 the source
contract drifted or the probe could not run; 3 no Qt 6 C++ toolchain.

``--mode no-open`` runs the identical scene and measurements but never makes
the open call; it must report CLOSED.  ``--mode shown-closed`` shows the
overlay's surface without opening it -- the exact shape of the demoted
evidence, a visible grid with the launcher closed -- and must also report
CLOSED.  ``--mode detached`` creates the overlay with no window; it must
report REJECTED even though ``opened`` and the stack event both become true.
All three are demonstrations that the probe can fail.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Dict, Mapping, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]

LAUNCHER_REL = Path("prototype") / "classic" / "LauncherOverlay.qml"
MAIN_REL = Path("prototype") / "classic" / "Main.qml"
HOST_REL = Path("prototype") / "classic" / "main.cpp"
CLASSIC_REL = Path("prototype") / "classic"

# The overlay's QML object name, the name it registers on the shared stack,
# and its escape rank.  Pinned because the claim is about *this* overlay.
OVERLAY_OBJECT_NAME = "canopyApplicationLauncher"
OVERLAY_STACK_NAME = "launcher"
OVERLAY_RANK = 2

OPEN_STATE = "open"
CLOSED_STATE = "closed"
REJECTED_STATE = "rejected"

# Signals that are true in the demoted evidence and prove nothing on their own.
FALSE_POSITIVE_SIGNALS = (
    "grid-surface-visible",
    "catalogue-non-empty",
    "window-mapped",
)

# The only facts the OPEN verdict may read.  Deliberately disjoint from
# FALSE_POSITIVE_* above; test_c100_launcher_state_probe asserts that.
OPEN_EVIDENCE_KEYS = (
    "mode",
    "window_attached",
    "opened_before",
    "opened_after",
    "effective_visible_before",
    "effective_visible_after",
    "surface_effective_visible_after",
    "overlay_id",
    "overlay_rank",
    "stack_owner",
    "stack_topmost",
    "stack_handler",
    "stack_meta_open",
    "toggle_opened",
    "toggle_effective_visible",
    "toggle_stack_open",
)

BOOL_KEYS = frozenset({
    "window_attached", "window_mapped",
    "surface_raw_visible_before", "surface_raw_visible_after",
    "surface_effective_visible_before", "surface_effective_visible_after",
    "opened_before", "opened_after", "effective_visible_before",
    "effective_visible_after", "invoked", "stack_handler", "stack_meta_open",
    "toggle_opened", "toggle_effective_visible", "toggle_stack_open",
})
INT_KEYS = frozenset({"catalog_count", "overlay_rank"})
TEXT_KEYS = frozenset({"mode", "overlay_id", "stack_owner", "stack_topmost"})


# ---------------------------------------------------------------------------
# The verdict: one pure function, so every test can enumerate its inputs.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Verdict:
    """``open``, ``closed`` or ``rejected``, with the reasons it says so."""

    state: str
    reasons: Tuple[str, ...] = ()
    refused_signals: Tuple[str, ...] = ()

    @property
    def is_open(self) -> bool:
        return self.state == OPEN_STATE

    def to_dict(self) -> Dict[str, object]:
        return {
            "state": self.state,
            "reasons": list(self.reasons),
            "refused_signals": list(self.refused_signals),
        }


def _int(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def refused_signals(facts: Mapping[str, object]) -> Tuple[str, ...]:
    """True false positives: each is exactly what got the claim demoted."""
    refused = []
    if facts.get("surface_raw_visible_after") is True:
        refused.append(FALSE_POSITIVE_SIGNALS[0])
    if (_int(facts.get("catalog_count")) or 0) > 0:
        refused.append(FALSE_POSITIVE_SIGNALS[1])
    if facts.get("window_mapped") is True:
        refused.append(FALSE_POSITIVE_SIGNALS[2])
    return tuple(refused)


def classify(facts: Mapping[str, object]) -> Verdict:
    """Decide the launcher state from measured facts; never guesses.

    Exact booleans only: ``1`` or ``"true"`` is not ``True``, so a caller that
    supplies the wrong type cannot accidentally satisfy the claim.  The three
    demoted signals are read solely to name them as refused.
    """
    refused = refused_signals(facts)
    reasons = []

    if facts.get("window_attached") is not True:
        reasons.append("overlay-not-attached")
    if facts.get("opened_before") is True:
        reasons.append("already-open-before-the-call")
    if facts.get("opened_after") is not True:
        reasons.append("open-call-did-not-change-state")
        return Verdict(CLOSED_STATE, tuple(reasons), refused)

    if facts.get("effective_visible_before") is True:
        reasons.append("effectively-visible-before-the-call")
    if facts.get("effective_visible_after") is not True:
        reasons.append("opened-but-not-effectively-visible")
    if facts.get("surface_effective_visible_after") is not True:
        reasons.append("grid-surface-not-effectively-visible")

    overlay_id = facts.get("overlay_id")
    if not isinstance(overlay_id, str) or not overlay_id \
            or facts.get("stack_owner") != overlay_id:
        reasons.append("open-event-owner-mismatch")
    if facts.get("stack_meta_open") is not True:
        reasons.append("open-event-missing")
    # The stack must answer "who is on top" with the owner it just recorded.
    # The rank is still measured (overlay_rank) but it decides paint order,
    # not the top layer: a second answer is what #1067 removed.
    if facts.get("stack_topmost") != overlay_id:
        reasons.append("open-event-topmost-mismatch")
    if facts.get("stack_handler") is not True:
        reasons.append("open-event-handler-missing")

    # The claim names the method the shortcut uses, so the shortcut path is
    # exercised in the open run as well.
    if facts.get("mode") == "open":
        if facts.get("toggle_opened") is not True:
            reasons.append("shortcut-toggle-did-not-open")
        elif facts.get("toggle_effective_visible") is not True:
            reasons.append("shortcut-toggle-not-effectively-visible")
        elif facts.get("toggle_stack_open") is not True:
            reasons.append("shortcut-toggle-not-recorded-on-the-stack")

    if reasons:
        return Verdict(REJECTED_STATE, tuple(reasons), refused)
    return Verdict(OPEN_STATE, (), refused)


# ---------------------------------------------------------------------------
# Probe output parsing.
# ---------------------------------------------------------------------------
def parse_facts(text: str) -> Dict[str, object]:
    """Read ``KEY VALUE`` lines; unknown keys and malformed values are dropped."""
    facts: Dict[str, object] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or " " not in line:
            continue
        key, value = line.split(" ", 1)
        key = key.strip().lower().replace("-", "_")
        value = value.strip()
        if key in BOOL_KEYS:
            if value in ("0", "1"):
                facts[key] = value == "1"
        elif key in INT_KEYS:
            if re.fullmatch(r"-?\d+", value):
                facts[key] = int(value)
        elif key in TEXT_KEYS:
            facts[key] = value
    return facts


# ---------------------------------------------------------------------------
# Source contract: one entry point, one writer, one stack record.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Caller:
    mechanism: str
    file: str
    line: int
    method: str


@dataclass(frozen=True)
class EntryPoints:
    method: str
    object_name: str
    overlay_id: str
    rank: int
    definition_count: int
    callers: Tuple[Caller, ...]

    def mechanisms(self) -> Tuple[str, ...]:
        return tuple(sorted({caller.mechanism for caller in self.callers}))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, header: str) -> str:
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
    raise ValueError("unbalanced function body for " + header)


def _qml_mechanism(lines, index: int) -> str:
    # `onActivated` belongs to the Ctrl+Space shortcut; `onTriggered` is a menu
    # item; `onShowLauncherRequested` is the Help menu's signal handler.
    window = lines[max(0, index - 14):index + 1]
    blob = "\n".join(window)
    if "onActivated" in lines[index]:
        for candidate in reversed(window):
            match = re.search(r'sequence:\s*"([^"]+)"', candidate)
            if match:
                return "shortcut:" + match.group(1)
        return "shortcut:unknown"
    if "onShowLauncherRequested" in lines[index]:
        return "menu:help-browse-applications"
    if "onTriggered" in lines[index]:
        if "Browse applications" in blob:
            return "menu:tux-browse-applications"
        return "menu:unidentified"
    return "qml:unidentified"


def _cpp_mechanism(lines, index: int) -> str:
    window = lines[max(0, index - 220):index + 1]
    blob = "\n".join(window)
    if "SELF_TEST" in blob or "self-test" in blob:
        return "host:self-test"
    if "DockLaunchBridge" in blob or "statusOverlay" in blob:
        return "host:dock-refusal-status"
    return "host:invokeMethod"


def find_entry_points(root: Path = ROOT) -> EntryPoints:
    """Name the one method that opens the launcher and every caller of it."""
    launcher = _read(root / LAUNCHER_REL)
    match = re.search(r'objectName:\s*"([^"]+)"', launcher)
    object_name = match.group(1) if match else ""
    match = re.search(r'readonly property string overlayId:\s*"([^"]+)"', launcher)
    overlay_id = match.group(1) if match else ""
    match = re.search(r'readonly property int escapePrecedence:\s*(\d+)', launcher)
    rank = int(match.group(1)) if match else -1
    definitions = len(re.findall(r"\bfunction\s+openLauncher\s*\(", launcher))

    callers = []
    main_lines = _read(root / MAIN_REL).splitlines()
    for index, line in enumerate(main_lines):
        for method in ("openLauncher", "toggleLauncher"):
            if "appLauncher.%s()" % method in line:
                callers.append(Caller(_qml_mechanism(main_lines, index),
                                      MAIN_REL.as_posix(), index + 1, method))
    host_lines = _read(root / HOST_REL).splitlines()
    for index, line in enumerate(host_lines):
        if re.search(r'invokeMethod\(\s*[\w.>]+\s*,\s*"openLauncher"', line):
            callers.append(Caller(_cpp_mechanism(host_lines, index),
                                  HOST_REL.as_posix(), index + 1,
                                  "openLauncher"))
    return EntryPoints("openLauncher", object_name, overlay_id, rank,
                       definitions, tuple(callers))


def source_contract(root: Path = ROOT) -> Tuple[str, ...]:
    """Problems that would make the runtime probe prove the wrong thing."""
    problems = []
    launcher = _read(root / LAUNCHER_REL)
    entry = find_entry_points(root)

    if entry.object_name != OVERLAY_OBJECT_NAME:
        problems.append("launcher overlay objectName is %r, expected %r"
                        % (entry.object_name, OVERLAY_OBJECT_NAME))
    if entry.overlay_id != OVERLAY_STACK_NAME:
        problems.append("launcher overlay stack name is %r, expected %r"
                        % (entry.overlay_id, OVERLAY_STACK_NAME))
    if entry.rank != OVERLAY_RANK:
        problems.append("launcher escape rank is %r, expected %r"
                        % (entry.rank, OVERLAY_RANK))
    if entry.definition_count != 1:
        problems.append("expected one openLauncher() definition, found %d"
                        % entry.definition_count)

    # `opened` is the state; it is written in exactly one place, and the
    # overlay's own visibility and focus follow it.
    if launcher.count("opened = true") != 1:
        problems.append("opened = true must appear exactly once")
    if launcher.count("opened = false") != 1:
        problems.append("opened = false must appear exactly once")
    if "visible: opened" not in launcher or "focus: opened" not in launcher:
        problems.append("overlay visibility/focus must be bound to opened")

    body = function_body(launcher, "function claimOverlayFocus()")
    for marker in ("stack.meta[overlayId] = { open: true }",
                   "stack.owner = overlayId",
                   "stack.handlers[overlayId] = function()",
                   "opened = true"):
        if marker not in body:
            problems.append("claimOverlayFocus() no longer records: " + marker)
    release = function_body(launcher, "function releaseOverlayFocus()")
    for marker in ("delete stack.handlers[overlayId]",
                   "delete stack.meta[overlayId]"):
        if marker not in release:
            problems.append("releaseOverlayFocus() no longer clears: " + marker)

    # The grid surface is layout, not state: its raw visibility must stay
    # independent of `opened`, which is exactly why it was a false positive.
    if "visible: !launcher.catalogueEmpty" not in launcher:
        problems.append("grid surface visibility is no longer catalogue-driven; "
                        "re-validate why the demoted claim was a false positive")

    if not any(call.mechanism.startswith("shortcut:") for call in entry.callers):
        problems.append("no shortcut caller found for openLauncher/toggleLauncher")
    if "menu:tux-browse-applications" not in entry.mechanisms():
        problems.append("no Tux menu caller found for openLauncher")
    if "menu:help-browse-applications" not in entry.mechanisms():
        problems.append("no Help menu caller found for openLauncher")
    if not any(call.mechanism.startswith("host:") for call in entry.callers):
        problems.append("the host never invokes openLauncher by name")

    # Only these three files may reach the open method; a new caller is a new
    # entry point and must be reviewed rather than silently absorbed.
    allowed = {LAUNCHER_REL.as_posix(), MAIN_REL.as_posix(), HOST_REL.as_posix()}
    for path in sorted((root / CLASSIC_REL).rglob("*")):
        if path.suffix.lower() not in (".qml", ".cpp", ".h"):
            continue
        relative = path.relative_to(root).as_posix()
        if "openLauncher" not in _read(path):
            continue
        if relative not in allowed:
            problems.append("unreviewed launcher open path in " + relative)
    return tuple(problems)


# ---------------------------------------------------------------------------
# The compiled measurement.
# ---------------------------------------------------------------------------
PROBE_SOURCE = r'''
#include <QGuiApplication>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlComponent>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQmlExpression>
#include <QQuickItem>
#include <QQuickView>
#include <QUrl>
#include <QVariantMap>
#include <cstdio>

static void line(const QString &text)
{
    fputs(text.toUtf8().constData(), stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static void factText(const char *key, const QString &value)
{
    line(QString::fromLatin1(key) + QLatin1Char(' ') + value);
}

static void factInt(const char *key, int value)
{
    factText(key, QString::number(value));
}

static void factBool(const char *key, bool value)
{
    factText(key, value ? QStringLiteral("1") : QStringLiteral("0"));
}

static QVariant evalIn(QObject *object, const char *code)
{
    QQmlExpression expression(qmlContext(object), object,
                              QString::fromUtf8(code));
    const QVariant value = expression.evaluate();
    if (expression.hasError())
        line(QStringLiteral("EXPR_ERROR ") + expression.error().toString());
    return value;
}

static void collectNamed(QQuickItem *root, const QString &name,
                         QList<QQuickItem *> *out)
{
    if (!root)
        return;
    if (root->objectName() == name)
        out->append(root);
    for (QQuickItem *child : root->childItems())
        collectNamed(child, name, out);
}

struct StackSnapshot {
    QString owner;
    QString topmost;
    QString id;
    int rank = -1;
    bool hasHandler = false;
    bool metaOpen = false;
};

// `meta`, `handlers` and `owner` are one shared JavaScript object. Reading
// them through one expression keeps a partially updated stack from being
// mistaken for a recorded open event.
static StackSnapshot stackSnapshot(QObject *overlay)
{
    StackSnapshot snapshot;
    const QString json = evalIn(overlay,
        "(function(){var s=focusStackCarrier;var m=s.meta[overlayId];"
        "return JSON.stringify({owner:s.owner,"
        "topmost:topmostOverlay(),"
        "id:overlayId,rank:escapePrecedence,"
        "hasHandler:typeof s.handlers[overlayId]==='function',"
        "metaOpen:!!(m&&m.open===true)});})()").toString();
    const QJsonObject object = QJsonDocument::fromJson(json.toUtf8()).object();
    snapshot.owner = object.value(QStringLiteral("owner")).toString();
    snapshot.topmost = object.value(QStringLiteral("topmost")).toString();
    snapshot.id = object.value(QStringLiteral("id")).toString();
    snapshot.rank = object.value(QStringLiteral("rank")).toInt(-1);
    snapshot.hasHandler = object.value(QStringLiteral("hasHandler")).toBool();
    snapshot.metaOpen = object.value(QStringLiteral("metaOpen")).toBool();
    return snapshot;
}

static void reportStack(const char *prefix, const StackSnapshot &stack)
{
    const QString stem = QString::fromLatin1(prefix);
    factText((stem + QStringLiteral("_OWNER")).toUtf8().constData(),
             stack.owner);
    factText((stem + QStringLiteral("_TOPMOST")).toUtf8().constData(),
             stack.topmost);
    factBool((stem + QStringLiteral("_HANDLER")).toUtf8().constData(),
             stack.hasHandler);
    factBool((stem + QStringLiteral("_META_OPEN")).toUtf8().constData(),
             stack.metaOpen);
}

static void report(QObject *overlay, const QString &tag)
{
    auto *item = qobject_cast<QQuickItem *>(overlay);
    QList<QQuickItem *> surfaces;
    collectNamed(item, QStringLiteral("canopyLauncherGridSurface"), &surfaces);
    QQuickItem *surface = surfaces.isEmpty() ? nullptr : surfaces.first();

    factBool("WINDOW_ATTACHED",
             evalIn(overlay, "Window.window !== null").toBool());
    factInt("CATALOG_COUNT", evalIn(overlay, "catalogCount").toInt());
    factText("OVERLAY_ID", evalIn(overlay, "overlayId").toString());
    factInt("OVERLAY_RANK", evalIn(overlay, "escapePrecedence").toInt());
    factBool("SURFACE_RAW_VISIBLE_" + QByteArray(tag.toLatin1()),
             surface ? surface->property("visible").toBool() : false);
    factBool("SURFACE_EFFECTIVE_VISIBLE_" + QByteArray(tag.toLatin1()),
             surface ? surface->isVisible() : false);
    factBool("OPENED_" + QByteArray(tag.toLatin1()),
             evalIn(overlay, "opened").toBool());
    factBool("EFFECTIVE_VISIBLE_" + QByteArray(tag.toLatin1()),
             item ? item->isVisible() : false);
    const QString prefix = tag == QStringLiteral("AFTER")
            ? QStringLiteral("STACK")
            : QStringLiteral("STACK_") + tag;
    reportStack(prefix.toUtf8().constData(), stackSnapshot(overlay));
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 4) {
        line(QStringLiteral("USAGE probe <scene.qml> <overlay.qml> "
                            "<open|no-open|shown-closed|detached>"));
        return 2;
    }
    const QString mode = QString::fromLocal8Bit(argv[3]);
    factText("MODE", mode);

    QObject *overlay = nullptr;
    QQuickView *view = nullptr;

    if (mode == QStringLiteral("detached")) {
        // The engine must outlive the overlay: a stack-local engine would be
        // destroyed while the created object is still being measured, which
        // silently turns every property read into a default value.
        auto *engine = new QQmlEngine;
        engine->rootContext()->setContextProperty(
            QStringLiteral("canopySystemLaunchEnabled"), false);
        engine->rootContext()->setContextProperty(
            QStringLiteral("canopyStatusAnnouncer"),
            QVariantMap{{QStringLiteral("nativeAnnounceAvailable"), false}});
        QQmlComponent component(
            engine, QUrl::fromLocalFile(QString::fromLocal8Bit(argv[2])));
        overlay = component.create();
        if (!overlay) {
            for (const QQmlError &error : component.errors())
                line(QStringLiteral("QML_ERROR ") + error.toString());
            return 2;
        }
        factBool("WINDOW_MAPPED", false);
    } else {
        view = new QQuickView;
        view->engine()->rootContext()->setContextProperty(
            QStringLiteral("canopySystemLaunchEnabled"), false);
        view->engine()->rootContext()->setContextProperty(
            QStringLiteral("canopyStatusAnnouncer"),
            QVariantMap{{QStringLiteral("nativeAnnounceAvailable"), false}});
        view->setResizeMode(QQuickView::SizeRootObjectToView);
        view->setColor(Qt::transparent);
        view->resize(1200, 750);
        view->setSource(QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
        if (view->status() != QQuickView::Ready) {
            for (const QQmlError &error : view->errors())
                line(QStringLiteral("QML_ERROR ") + error.toString());
            return 2;
        }
        view->show();
        QCoreApplication::processEvents();
        overlay = view->rootObject()
            ? view->rootObject()->findChild<QObject *>(
                  QString::fromLatin1("canopyApplicationLauncher"))
            : nullptr;
        if (!overlay) {
            line(QStringLiteral("QML_ERROR launcher overlay not found"));
            return 2;
        }
        factBool("WINDOW_MAPPED", view->isVisible());
    }

    // The demoted evidence in its exact shape: the surface is on screen while
    // the launcher is closed. Showing the item without the open call is what
    // a visible grid, a non-empty catalogue and a mapped window all agree on.
    if (mode == QStringLiteral("shown-closed")) {
        if (auto *item = qobject_cast<QQuickItem *>(overlay)) {
            item->setProperty("visible", true);
            QCoreApplication::processEvents();
        }
    }

    report(overlay, QStringLiteral("BEFORE"));

    bool invoked = false;
    if (mode != QStringLiteral("no-open")
            && mode != QStringLiteral("shown-closed"))
        invoked = QMetaObject::invokeMethod(overlay, "openLauncher",
                                            Qt::DirectConnection);
    factBool("INVOKED", invoked);
    QCoreApplication::processEvents();

    report(overlay, QStringLiteral("AFTER"));

    if (mode == QStringLiteral("open")) {
        // dismissLauncher() takes the close reason (#1080), so the call
        // carries it: a probe that drives the close directly is the same
        // path Escape takes.
        QMetaObject::invokeMethod(overlay, "dismissLauncher",
                                  Qt::DirectConnection,
                                  Q_ARG(QVariant,
                                        QVariant(QStringLiteral("topmost"))));
        QCoreApplication::processEvents();
        const StackSnapshot dismissed = stackSnapshot(overlay);
        factBool("DISMISS_OPENED", evalIn(overlay, "opened").toBool());
        factBool("DISMISS_STACK_OPEN", dismissed.metaOpen);

        QMetaObject::invokeMethod(overlay, "toggleLauncher",
                                  Qt::DirectConnection);
        QCoreApplication::processEvents();
        const StackSnapshot toggled = stackSnapshot(overlay);
        auto *item = qobject_cast<QQuickItem *>(overlay);
        factBool("TOGGLE_OPENED", evalIn(overlay, "opened").toBool());
        factBool("TOGGLE_EFFECTIVE_VISIBLE", item ? item->isVisible() : false);
        factBool("TOGGLE_STACK_OPEN",
                 toggled.metaOpen && toggled.owner == toggled.id);
    }

    Q_UNUSED(view);
    line(QStringLiteral("PROBE_COMPLETE"));
    return 0;
}
'''

SCENE_SOURCE = '''import QtQuick
import "@CLASSIC@"

Item {
    id: host
    objectName: "canopyLauncherProbeHost"
    width: 1200
    height: 750

    LauncherOverlay {
        id: launcher
        anchors.fill: parent
    }
}
'''


class ProbeUnavailable(RuntimeError):
    """No Qt 6 C++ toolchain; the caller should skip, not pass."""


class ProbeError(RuntimeError):
    """The probe exists but could not be built or run."""


@dataclass(frozen=True)
class Toolchain:
    gpp: Path
    includes: Path
    libs: Path

    @property
    def bindir(self) -> Path:
        return self.gpp.parent


@dataclass
class Built:
    workspace: Path
    binary: Path
    scene: Path
    overlay: Path
    toolchain: Toolchain


@dataclass
class Run:
    mode: str
    returncode: int
    output: str
    facts: Dict[str, object] = field(default_factory=dict)
    verdict: Optional[Verdict] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "mode": self.mode,
            "returncode": self.returncode,
            "verdict": self.verdict.to_dict() if self.verdict else None,
            "facts": self.facts,
            "output": self.output,
        }


def _first_existing(candidates) -> Optional[str]:
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _driver_beside(qmake: str) -> Optional[str]:
    """The ``g++`` installed beside the ``qmake`` that answered, if any.

    The compiler and the Qt install have to come from one prefix: a MinGW
    ``g++`` from another install links its own ``crt2.o`` against this Qt's
    ``libmingw32.a`` and ``ld`` reports every CRT support symbol as undefined
    (``_gnu_exception_handler`` and friends) -- a PATH symptom that looks like a
    broken compiler.  ``tests/qt_toolchain_support.py`` applies the same rule on
    the test side.
    """
    prefix = Path(qmake).resolve().parent
    for name in ("g++.exe", "g++"):
        candidate = prefix / name
        if candidate.is_file():
            return str(candidate)
    return None


def toolchain() -> Optional[Toolchain]:
    """Return the Qt 6 C++ toolchain, or None when it is genuinely absent."""
    qmake = os.environ.get("CANOPY_QT_QMAKE") or _first_existing((
        shutil.which("qmake6"), "C:/msys64/ucrt64/bin/qmake6.exe",
        "/usr/bin/qmake6"))
    # The driver beside qmake wins over an unrelated g++ earlier on PATH: the
    # two are linked together, so they have to come from one prefix.
    gpp = os.environ.get("CANOPY_QT_GPP") or (
        (_driver_beside(qmake) if qmake else None)
        or _first_existing((shutil.which("g++"),
                            "C:/msys64/ucrt64/bin/g++.exe", "/usr/bin/g++")))
    if not gpp:
        return None
    if qmake:
        def query(flag: str) -> str:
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
    return Toolchain(Path(gpp), Path(includes), Path(libs))


def _build_env(toolchain_: Toolchain) -> Dict[str, str]:
    env = os.environ.copy()
    # A MinGW cc1plus launched from a plain shell cannot find its own runtime
    # DLLs and exits 1 with no diagnostics; putting the compiler's bin
    # directory first is what turns that silent failure into a real compile.
    env["PATH"] = str(toolchain_.bindir) + os.pathsep + env.get("PATH", "")
    return env


def _run_env(toolchain_: Toolchain) -> Dict[str, str]:
    env = _build_env(toolchain_)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_FORCE_STDERR_LOGGING"] = "1"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env.pop("DISPLAY", None)
    return env


def build(workspace: Path, root: Path = ROOT) -> Built:
    """Write the scene and probe, compile once, return the runnable binary."""
    toolchain_ = toolchain()
    if toolchain_ is None:
        raise ProbeUnavailable("Qt 6 C++ toolchain not available")
    workspace.mkdir(parents=True, exist_ok=True)

    classic = (root / CLASSIC_REL).resolve()
    scene = workspace / "launcher_scene.qml"
    scene.write_text(SCENE_SOURCE.replace("@CLASSIC@", classic.as_uri()),
                     encoding="utf-8")
    source = workspace / "launcher_state_probe.cpp"
    source.write_text(PROBE_SOURCE, encoding="utf-8")
    binary = workspace / ("launcher_state_probe.exe" if os.name == "nt"
                          else "launcher_state_probe")

    include_args = ["-I" + str(toolchain_.includes)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick"):
        module_dir = toolchain_.includes / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    command = [str(toolchain_.gpp), "-std=c++17", "-fPIC", *include_args,
               str(source), "-L" + str(toolchain_.libs), "-lQt6Quick",
               "-lQt6Qml", "-lQt6Gui", "-lQt6Core", "-o", str(binary)]

    result = None
    for attempt in range(3):
        result = subprocess.run(command, cwd=str(workspace),
                                env=_build_env(toolchain_),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=240,
                                check=False)
        if result.returncode == 0:
            break
        if result.stdout.strip():
            break
        if attempt < 2:
            time.sleep(2)
    assert result is not None
    if result.returncode != 0:
        message = result.stdout.decode("utf-8", "replace")[-4000:]
        raise ProbeError("Qt probe compile failed:\n" + message
                         if message.strip()
                         else "Qt probe compile failed with no diagnostics")
    return Built(workspace, binary, scene, root / LAUNCHER_REL, toolchain_)


def run(built: Built, mode: str) -> Run:
    """Measure one mode; the process itself must complete for a real result."""
    command = [str(built.binary), str(built.scene), str(built.overlay), mode]
    result = subprocess.run(command, cwd=str(built.workspace),
                            env=_run_env(built.toolchain),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=120, check=False)
    output = result.stdout.decode("utf-8", "replace")
    facts = parse_facts(output)
    return Run(mode, result.returncode, output, facts, classify(facts))


def check(mode: str = "open", root: Path = ROOT,
          workspace: Optional[Path] = None) -> Run:
    """Convenience for callers that just want one measured mode."""
    temporary = None
    if workspace is None:
        temporary = tempfile.TemporaryDirectory(prefix="canopy-launcher-state-")
        workspace = Path(temporary.name)
    try:
        return run(build(workspace, root), mode)
    finally:
        if temporary is not None:
            temporary.cleanup()


def report(run_: Run, entry: EntryPoints) -> str:
    lines = [
        "LAUNCHER STATE PROBE",
        "entry point: %s() on %s (stack name %r, rank %d)"
        % (entry.method, entry.object_name, entry.overlay_id, entry.rank),
        "callers:",
    ]
    for caller in entry.callers:
        lines.append("  %-32s %s:%d (%s)"
                     % (caller.mechanism, caller.file, caller.line,
                        caller.method))
    lines.append("mode: " + run_.mode)
    lines.append("facts:")
    for key in sorted(run_.facts):
        lines.append("  %s = %s" % (key, run_.facts[key]))
    if run_.verdict and not run_.verdict.is_open:
        for signal in run_.verdict.refused_signals:
            lines.append("REFUSED_SIGNAL %s (true here, never sufficient "
                         "alone)" % signal)
    state = run_.verdict.state if run_.verdict else "unknown"
    lines.append("LAUNCHER_STATE " + state.upper())
    for reason in (run_.verdict.reasons if run_.verdict else ()):
        lines.append("REASON " + reason)
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Prove the Classic launcher opened, or refuse to claim it.")
    parser.add_argument("--root", default=str(ROOT),
                        help="repository root (default: this tree)")
    parser.add_argument("--mode", default="open",
                        choices=("open", "no-open", "shown-closed", "detached"),
                        help="open claims the state; the other three are the "
                             "negative controls and must fail")
    parser.add_argument("--json", action="store_true",
                        help="print the structured result")
    parser.add_argument("--print-entry-points", action="store_true",
                        help="print the open entry point and its callers")
    parser.add_argument("--workdir", default=None,
                        help="build directory (default: a temporary one)")
    options = parser.parse_args(argv)
    root = Path(options.root).resolve()

    problems = source_contract(root)
    if problems:
        for problem in problems:
            print("SOURCE_CONTRACT_FAIL " + problem, file=sys.stderr)
        return 2

    entry = find_entry_points(root)
    if options.print_entry_points:
        print("entry point: %s() on %s (stack name %r, rank %d)"
              % (entry.method, entry.object_name, entry.overlay_id, entry.rank))
        for caller in entry.callers:
            print("  %-32s %s:%d (%s)"
                  % (caller.mechanism, caller.file, caller.line, caller.method))
        return 0

    try:
        if options.workdir:
            run_ = run(build(Path(options.workdir), root), options.mode)
        else:
            run_ = check(options.mode, root)
    except ProbeUnavailable as error:
        print("PROBE_UNAVAILABLE " + str(error), file=sys.stderr)
        return 3
    except ProbeError as error:
        print("PROBE_ERROR " + str(error), file=sys.stderr)
        return 2

    if options.json:
        print(json.dumps({"entry_point": {
            "method": entry.method,
            "object_name": entry.object_name,
            "stack_name": entry.overlay_id,
            "rank": entry.rank,
            "callers": [caller.__dict__ for caller in entry.callers],
        }, "run": run_.to_dict()}, indent=2, sort_keys=True))
    else:
        print(report(run_, entry))
    if run_.returncode != 0:
        print("PROBE_ERROR probe process exited %d" % run_.returncode,
              file=sys.stderr)
        return 2
    return 0 if run_.verdict and run_.verdict.is_open else 1


if __name__ == "__main__":
    sys.exit(main())
