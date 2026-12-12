#!/usr/bin/env python3
"""Measure three Classic shell states the matrix calls ``MISSING``.

Why this exists
---------------
``tools/qa/state_matrix.py`` reports 523 states with no test, and the triage in
``docs/evidence/state-matrix-triage-20261206.md`` classified 21 of them as
reachable-but-untested (GAP).  Three are gate-keepers:

* ``closed/none/idle/none/unlocked/none`` -- the shell at rest.  Every
  ``IMPOSSIBLE`` verdict rests on the premise that a presentation can be closed
  and the shell returns to a state with nothing visible and no overlay holding
  focus.  If a close path leaves an overlay ``visible: opened`` or leaves
  ``activeFocusItem`` inside it, later assertions inherit that residue.
* ``settings/none/hover-panel/overlays/unlocked/none`` -- settings open with the
  pointer over the panel's own surface.  The dismiss scrim is a separate
  ``MouseArea`` under the card; a panel that mistakes a hover or a click inside
  itself for an outside click closes while the user is using it.
* ``closed/none/hover-dock/dock-tile/unlocked/none`` -- a dock tile hovered and
  focused at once.  ``DockTile.qml`` paints the hover fill and the keyboard
  focus border from one rectangle; if they stop sharing it, a hover halo can
  mask the focus ring and a keyboard user sees "the dock has no focus".

This module is the measurement, not the assertion.  It compiles a small probe
against the real QML sources (no mock of the shell), loads the real components
in an offscreen window, drives them through their own public methods and real
pointer events, and prints typed ``KEY VALUE`` facts.  The tests in
``tests/test_c100_classic_state_gaps.py`` assert those facts.

The QML is imported by directory, so nothing in ``prototype/classic`` is
modified and no QML module has to be built: the probe loads the same files the
product compiles, at whatever tree it is pointed at.

Usage
-----
    python tools/qa/classic_state_gap_probe.py --mode rest
    python tools/qa/classic_state_gap_probe.py --mode settings-hover
    python tools/qa/classic_state_gap_probe.py --mode dock-tile --json

``--classic PATH`` points the probe at another classic directory (a scratch
copy), which is how a regression is proved without editing the pinned tree.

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

REST = "rest"
SETTINGS_HOVER = "settings-hover"
DOCK_TILE = "dock-tile"
MODES = (REST, SETTINGS_HOVER, DOCK_TILE)

# The four overlay roots Main.qml composes, and the method each one publishes to
# open and close itself.  Pinned by name because the claim is about these
# components: a renamed overlay is a different shell, not a passing test.
OVERLAYS = (
    ("launcher", "canopyApplicationLauncher", "openLauncher", "closeLauncher"),
    ("settings", "canopySettingsPanel", "openPanel", "closePanel"),
    ("center", "canopyNotificationCenterOverlay", "openCenter", "closeCenter"),
    ("controls", "canopyQuickControlsOverlay", "openControls", "closeControls"),
)

# Widget names measured in the settings scene.
SETTINGS_CARD = "canopySettingsPanelCard"

# The dock tile's halo: the single rectangle DockTile.qml draws inside
# `background`, sized to the icon rather than the tall button.
DOCK_TILE_NAME = "canopyDockTile"
HALO_SIZE = 56
HALO_OFFSET = (1, 7)


# ---------------------------------------------------------------------------
# The scenes: real components, imported by directory.
# ---------------------------------------------------------------------------
OVERLAYS_SCENE = '''import QtQuick
import "@CLASSIC@"

Rectangle {
    id: host
    color: "#3a4a5a"
    width: 1200
    height: 750

    LauncherOverlay {
        id: launcher
        objectName: "@LAUNCHER@"
        anchors.fill: parent
    }
    NotificationCenter {
        id: center
        objectName: "@CENTER@"
        anchors.fill: parent
        controller: null
        panelModel: null
    }
    QuickControlsOverlay {
        id: controls
        objectName: "@CONTROLS@"
        anchors.fill: parent
    }
    SettingsPanel {
        id: settings
        objectName: "@SETTINGS@"
        anchors.fill: parent
    }
}
'''

DOCK_SCENE = '''import QtQuick
import "@CLASSIC@"

Rectangle {
    id: host
    color: "#3a4a5a"
    width: 200
    height: 200

    DockTile {
        id: tile
        objectName: "@TILE@"
        iconName: "Files"
        anchors.centerIn: parent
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
#include <cstdio>
#include <algorithm>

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

static bool inside(QQuickItem *item, QQuickItem *ancestor)
{
    for (QQuickItem *walk = item; walk; walk = walk->parentItem())
        if (walk == ancestor)
            return true;
    return false;
}

// Topmost item at a scene point, in paint order.  QQuickItem::childAt stops at
// the first child level, so a panel card would never be reached through the
// overlay root; this walks to the deepest visible item instead.
static QQuickItem *hitTest(QQuickItem *item, const QPointF &scenePoint)
{
    if (!item || !item->isVisible())
        return nullptr;
    if (!item->contains(item->mapFromScene(scenePoint)))
        return nullptr;
    QList<QQuickItem *> children = item->childItems();
    std::stable_sort(children.begin(), children.end(),
                     [](QQuickItem *a, QQuickItem *b) { return a->z() < b->z(); });
    for (int i = children.size() - 1; i >= 0; --i)
        if (QQuickItem *hit = hitTest(children[i], scenePoint))
            return hit;
    return item;
}

static bool focusAtShellRoot(QQuickWindow *window)
{
    QQuickItem *focus = window->activeFocusItem();
    return focus == nullptr || focus == window->contentItem();
}

static bool focusInside(QQuickWindow *window, QQuickItem *overlay)
{
    QQuickItem *focus = window->activeFocusItem();
    return focus && overlay && inside(focus, overlay);
}

static QString colorName(const QVariant &value)
{
    if (!value.isValid())
        return QStringLiteral("invalid");
    QColor color = value.value<QColor>();
    return color.isValid() ? color.name(QColor::HexArgb) : QStringLiteral("invalid");
}

static QObject *borderOf(QQuickItem *rect)
{
    return rect ? rect->property("border").value<QObject *>() : nullptr;
}

static double borderWidth(QQuickItem *rect)
{
    QObject *border = borderOf(rect);
    return border ? border->property("width").toDouble() : -1.0;
}

static QString borderColor(QQuickItem *rect)
{
    QObject *border = borderOf(rect);
    return border ? colorName(border->property("color")) : QStringLiteral("invalid");
}

static QImage grab(QQuickView *view)
{
    return view->grabWindow();
}

static QRgb pixelAt(const QImage &image, const QPointF &point)
{
    const QPoint p = point.toPoint();
    if (image.isNull() || p.x() < 0 || p.y() < 0
            || p.x() >= image.width() || p.y() >= image.height())
        return qRgba(-1, -1, -1, -1);
    return image.pixel(p);
}

static void reportPixel(const char *key, QRgb value)
{
    factInt((QString::fromLatin1(key) + "_r").toUtf8().constData(), qRed(value));
    factInt((QString::fromLatin1(key) + "_g").toUtf8().constData(), qGreen(value));
    factInt((QString::fromLatin1(key) + "_b").toUtf8().constData(), qBlue(value));
}

static void hover(QQuickView *view, const QPointF &scenePoint)
{
    const QPointF global = view->mapToGlobal(scenePoint.toPoint());
    QHoverEvent enter(QEvent::HoverEnter, scenePoint, global, QPointF());
    QCoreApplication::sendEvent(view, &enter);
    QHoverEvent move(QEvent::HoverMove, scenePoint, global, scenePoint);
    QCoreApplication::sendEvent(view, &move);
    QTest::qWait(120);
}

static void leave(QQuickView *view)
{
    const QPointF outside(-50.0, -50.0);
    QHoverEvent leaveEvent(QEvent::HoverLeave, outside,
                           view->mapToGlobal(QPoint(-50, -50)), outside);
    QCoreApplication::sendEvent(view, &leaveEvent);
    QTest::qWait(120);
}

static void measureRest(QQuickView *view)
{
    QQuickItem *root = view->rootObject();
    factBool("focus_is_shell_root_at_rest", focusAtShellRoot(view));
    struct Spec { const char *key; const char *name; const char *open; const char *close; };
    const Spec specs[] = {
        {"launcher", "@LAUNCHER@", "openLauncher", "closeLauncher"},
        {"settings", "@SETTINGS@", "openPanel", "closePanel"},
        {"center", "@CENTER@", "openCenter", "closeCenter"},
        {"controls", "@CONTROLS@", "openControls", "closeControls"},
    };
    for (const Spec &spec : specs) {
        QQuickItem *overlay = findByName(root, QString::fromLatin1(spec.name));
        const QByteArray stem(spec.key);
        if (!overlay) {
            factBool((stem + "_present").constData(), false);
            continue;
        }
        factBool((stem + "_present").constData(), true);
        factBool((stem + "_opened_at_rest").constData(),
                 overlay->property("opened").toBool());
        factBool((stem + "_visible_at_rest").constData(), overlay->isVisible());
        factBool((stem + "_opened_by_open").constData(),
                 QMetaObject::invokeMethod(overlay, spec.open));
        QTest::qWait(180);
        factBool((stem + "_opened_after_open").constData(),
                 overlay->property("opened").toBool());
        factBool((stem + "_visible_after_open").constData(), overlay->isVisible());
        factBool((stem + "_focus_inside_after_open").constData(),
                 focusInside(view, overlay));
        factBool((stem + "_closed_by_close").constData(),
                 QMetaObject::invokeMethod(overlay, spec.close));
        QTest::qWait(180);
        factBool((stem + "_opened_after_close").constData(),
                 overlay->property("opened").toBool());
        factBool((stem + "_visible_after_close").constData(), overlay->isVisible());
        factBool((stem + "_focus_returns_to_root").constData(),
                 focusAtShellRoot(view));
    }
}

static void measureSettingsHover(QQuickView *view)
{
    QQuickItem *root = view->rootObject();
    QQuickItem *settings = findByName(root, "@SETTINGS@");
    QQuickItem *card = findByName(root, "@CARD@");
    if (!settings || !card) {
        factBool("settings_present", false);
        return;
    }
    factBool("settings_present", true);
    factBool("settings_opened_by_open",
             QMetaObject::invokeMethod(settings, "openPanel"));
    QTest::qWait(220);
    factBool("settings_opened", settings->property("opened").toBool());
    factBool("settings_visible", settings->isVisible());
    factBool("card_visible", card->isVisible());
    factInt("card_width", int(card->width()));
    factInt("card_height", int(card->height()));

    const QPointF centre =
        card->mapToScene(QPointF(card->width() / 2, card->height() / 2));
    QQuickItem *insideHit = hitTest(root, centre);
    factBool("inside_hit_is_in_card", inside(hitTest(root, centre), card));
    factText("inside_hit_type", insideHit
             ? QString::fromLatin1(insideHit->metaObject()->className())
             : QStringLiteral("null"));

    hover(view, centre);
    factBool("opened_after_hover_inside", settings->property("opened").toBool());
    factBool("visible_after_hover_inside", settings->isVisible());
    factBool("focus_inside_after_hover", focusInside(view, settings));

    QTest::mouseClick(view, Qt::LeftButton, Qt::NoModifier, centre.toPoint());
    QTest::qWait(180);
    factBool("opened_after_inside_click", settings->property("opened").toBool());
    factBool("visible_after_inside_click", settings->isVisible());

    if (!settings->property("opened").toBool())
        QMetaObject::invokeMethod(settings, "openPanel");
    QTest::qWait(180);
    const QPointF outside(6.0, 6.0);
    QQuickItem *outsideHit = hitTest(root, outside);
    factBool("outside_hit_is_scrim",
             outsideHit != nullptr && !inside(outsideHit, card)
                 && outsideHit->inherits("QQuickMouseArea"));
    factText("outside_hit_type", outsideHit
             ? QString::fromLatin1(outsideHit->metaObject()->className())
             : QStringLiteral("null"));
    QTest::mouseClick(view, Qt::LeftButton, Qt::NoModifier, outside.toPoint());
    QTest::qWait(200);
    factBool("opened_after_outside_click", settings->property("opened").toBool());
    factBool("visible_after_outside_click", settings->isVisible());
    factBool("focus_at_root_after_outside_click", focusAtShellRoot(view));
}

static void measureDockTile(QQuickView *view)
{
    QQuickItem *root = view->rootObject();
    QQuickItem *tile = findByName(root, "@TILE@");
    if (!tile) {
        factBool("tile_present", false);
        return;
    }
    QQuickItem *background = tile->property("background").value<QQuickItem *>();
    if (!background || background->childItems().isEmpty()) {
        factBool("tile_present", true);
        factBool("halo_present", false);
        return;
    }
    // The halo is the rectangle the tile paints from hover/focus state; the
    // second rectangle in `background` is the preview dot, which never binds
    // hover or focus.  Identify the halo by behaviour, not by index.
    QQuickItem *halo = nullptr;
    int painted = 0;
    for (QQuickItem *child : background->childItems()) {
        if (QString::fromLatin1(child->metaObject()->className())
                .contains(QStringLiteral("Rectangle")))
            ++painted;
        if (child->property("visible").isValid()
                && child->property("width").toDouble() == 56.0)
            halo = child;
    }
    factBool("tile_present", true);
    factInt("background_rectangle_count", painted);
    if (!halo) {
        factBool("halo_present", false);
        return;
    }
    factBool("halo_present", true);
    factInt("halo_width", int(halo->width()));
    factInt("halo_height", int(halo->height()));
    factInt("halo_x", int(halo->x()));
    factInt("halo_y", int(halo->y()));

    const QPointF centre = tile->mapToScene(
        QPointF(tile->width() / 2, tile->height() / 2));
    const QPointF edge = halo->mapToScene(QPointF(1.0, halo->height() / 2));
    const QPointF mid = halo->mapToScene(
        QPointF(halo->width() / 2, halo->height() / 2));

    // 1. At rest: nothing painted, no focus, and the backdrop is the tile's
    //    own background so the translucent halo is measurable.
    QImage image = grab(view);
    factBool("rest_halo_visible", halo->isVisible());
    factBool("rest_border_present", borderWidth(halo) > 0.0);
    reportPixel("rest_mid", pixelAt(image, mid));

    // 2. Hover only: the fill appears, the focus border does not.
    hover(view, centre);
    factBool("hover_tile_hovered", tile->property("hovered").toBool());
    factBool("hover_tile_focused", tile->property("activeFocus").toBool());
    factBool("hover_halo_visible", halo->isVisible());
    factText("hover_fill", colorName(halo->property("color")));
    factText("hover_border_color", borderColor(halo));
    factInt("hover_border_width", int(borderWidth(halo)));
    image = grab(view);
    reportPixel("hover_mid", pixelAt(image, mid));
    reportPixel("hover_edge", pixelAt(image, edge));

    // 3. Hover and focus at once: the same rectangle now carries both.  The
    //    fill must survive; the border must be visible in pixels.
    tile->forceActiveFocus();
    QTest::qWait(150);
    factBool("both_tile_hovered", tile->property("hovered").toBool());
    factBool("both_tile_focused", tile->property("activeFocus").toBool());
    factBool("both_halo_visible", halo->isVisible());
    factText("both_fill", colorName(halo->property("color")));
    factText("both_border_color", borderColor(halo));
    factInt("both_border_width", int(borderWidth(halo)));
    image = grab(view);
    reportPixel("both_mid", pixelAt(image, mid));
    reportPixel("both_edge", pixelAt(image, edge));

    // 4. Focus without hover: the keyboard-only path.  A border bound to
    //    hover paints nothing here, which is the "dock has no focus" defect.
    leave(view);
    QTest::qWait(150);
    factBool("focus_only_tile_hovered", tile->property("hovered").toBool());
    factBool("focus_only_tile_focused", tile->property("activeFocus").toBool());
    factBool("focus_only_halo_visible", halo->isVisible());
    factText("focus_only_fill", colorName(halo->property("color")));
    factInt("focus_only_border_width", int(borderWidth(halo)));
    factText("focus_only_border_color", borderColor(halo));
    image = grab(view);
    reportPixel("focus_only_edge", pixelAt(image, edge));
    factBool("window_active_focus_is_tile",
             view->activeFocusItem() == tile);
}

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    if (argc < 3) {
        printf("usage: probe <scene.qml> <mode>\n");
        return 3;
    }
    const QString mode = QString::fromLocal8Bit(argv[2]);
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
    if (mode == QStringLiteral("dock-tile"))
        view.resize(200, 200);
    else
        view.resize(1200, 750);
    view.show();
    (void)QTest::qWaitForWindowExposed(&view);
    QTest::qWait(200);

    if (mode == QStringLiteral("rest"))
        measureRest(&view);
    else if (mode == QStringLiteral("settings-hover"))
        measureSettingsHover(&view);
    else if (mode == QStringLiteral("dock-tile"))
        measureDockTile(&view);
    else {
        printf("unknown mode\n");
        return 3;
    }
    return 0;
}
'''


# ---------------------------------------------------------------------------
# Facts.
# ---------------------------------------------------------------------------
def parse_facts(text: str) -> Dict[str, object]:
    """Read typed ``<b|i|s> KEY VALUE`` lines; drop anything else."""
    facts: Dict[str, object] = {}
    for raw in text.splitlines():
        parts = raw.strip().split(" ", 2)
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
    """Pass or a named set of failed legs; never a boolean alone."""

    state: str
    reasons: Tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.state == "pass"

    def to_dict(self) -> Dict[str, object]:
        return {"state": self.state, "reasons": list(self.reasons)}


def _missing(facts: Mapping[str, object], key: str) -> bool:
    return key not in facts


def rgb(facts: Mapping[str, object], stem: str) -> Optional[Tuple[int, int, int]]:
    """The ``<stem>_r``/``_g``/``_b`` triple, or None if not measured."""
    values = [facts.get(f"{stem}_{channel}") for channel in "rgb"]
    if any(not isinstance(value, int) or value < 0 for value in values):
        return None
    return tuple(values)  # type: ignore[return-value]


def classify_rest(facts: Mapping[str, object]) -> Verdict:
    reasons = []
    if _missing(facts, "focus_is_shell_root_at_rest") \
            or facts.get("focus_is_shell_root_at_rest") is not True:
        reasons.append("focus-not-at-shell-root-at-rest")
    for key, *_ in OVERLAYS:
        if facts.get(f"{key}_present") is not True:
            reasons.append(f"{key}-missing")
            continue
        for leg, wanted in (
            ("opened_at_rest", False),
            ("visible_at_rest", False),
            ("opened_after_open", True),
            ("visible_after_open", True),
            ("focus_inside_after_open", True),
            ("opened_after_close", False),
            ("visible_after_close", False),
            ("focus_returns_to_root", True),
        ):
            name = f"{key}_{leg}"
            if _missing(facts, name):
                reasons.append(f"{name}-not-measured")
            elif facts.get(name) is not wanted:
                reasons.append(name)
    return Verdict("pass" if not reasons else "fail", tuple(reasons))


def classify_settings_hover(facts: Mapping[str, object]) -> Verdict:
    reasons = []
    for key, wanted in (
        ("settings_present", True),
        ("settings_opened_by_open", True),
        ("settings_opened", True),
        ("settings_visible", True),
        ("card_visible", True),
        ("inside_hit_is_in_card", True),
        ("opened_after_hover_inside", True),
        ("visible_after_hover_inside", True),
        ("focus_inside_after_hover", True),
        ("opened_after_inside_click", True),
        ("visible_after_inside_click", True),
        ("outside_hit_is_scrim", True),
        ("opened_after_outside_click", False),
        ("visible_after_outside_click", False),
        ("focus_at_root_after_outside_click", True),
    ):
        if _missing(facts, key):
            reasons.append(f"{key}-not-measured")
        elif facts.get(key) is not wanted:
            reasons.append(key)
    height = facts.get("card_height")
    if not isinstance(height, int) or height <= 0:
        reasons.append("card-not-laid-out")
    return Verdict("pass" if not reasons else "fail", tuple(reasons))


def _blend(top: Tuple[int, int, int], alpha: float,
           base: Tuple[int, int, int]) -> Tuple[float, float, float]:
    return tuple(top[i] * alpha + base[i] * (1.0 - alpha) for i in range(3))


def classify_dock_tile(facts: Mapping[str, object]) -> Verdict:
    reasons = []
    for key, wanted in (
        ("tile_present", True),
        ("halo_present", True),
        ("background_rectangle_count", 2),
        ("rest_halo_visible", False),
        ("rest_border_present", False),
        ("hover_tile_hovered", True),
        ("hover_tile_focused", False),
        ("hover_halo_visible", True),
        ("hover_fill", "#30ffffff"),
        ("hover_border_width", 0),
        ("both_tile_hovered", True),
        ("both_tile_focused", True),
        ("both_halo_visible", True),
        ("both_fill", "#30ffffff"),
        ("both_border_width", 2),
        ("both_border_color", "#aac9f2ff"),
        ("focus_only_tile_hovered", False),
        ("focus_only_tile_focused", True),
        ("focus_only_halo_visible", True),
        ("focus_only_fill", "#18ffffff"),
        ("focus_only_border_width", 2),
        ("focus_only_border_color", "#aac9f2ff"),
        ("window_active_focus_is_tile", True),
    ):
        if _missing(facts, key):
            reasons.append(f"{key}-not-measured")
        elif facts.get(key) != wanted:
            reasons.append(key)
    for key, wanted in (
        ("halo_width", HALO_SIZE),
        ("halo_height", HALO_SIZE),
        ("halo_x", HALO_OFFSET[0]),
        ("halo_y", HALO_OFFSET[1]),
    ):
        if facts.get(key) != wanted:
            reasons.append(key)

    # One rectangle, not two: the halo is 56x56, the only painted rectangle
    # that size, and it is the same item in both states.
    if facts.get("background_rectangle_count") == 2 \
            and facts.get("halo_width") != HALO_SIZE:
        reasons.append("halo-not-the-icon-rectangle")

    backdrop = rgb(facts, "rest_mid")
    hover_mid = rgb(facts, "hover_mid")
    both_mid = rgb(facts, "both_mid")
    hover_edge = rgb(facts, "hover_edge")
    both_edge = rgb(facts, "both_edge")
    focus_edge = rgb(facts, "focus_only_edge")
    if backdrop is None:
        reasons.append("rest-pixel-not-measured")
    else:
        # The hover fill is #30ffffff over the tile's own background: a
        # translucent white wash.  Derived from the measured backdrop, so the
        # assertion does not depend on the host's rasteriser rounding.
        expected_hover = _blend((255, 255, 255), 0x30 / 255.0, backdrop)
        def close(left, right, tolerance=3):
            return left is not None and all(
                abs(a - b) <= tolerance for a, b in zip(left, right))
        if not close(hover_mid, expected_hover):
            reasons.append("hover-fill-not-painted")
        if not close(both_mid, expected_hover):
            reasons.append("focus-erased-the-hover-fill")
        if hover_edge is not None and both_edge is not None \
                and max(abs(a - b) for a, b in zip(hover_edge, both_edge)) < 12:
            reasons.append("focus-border-not-visible-over-hover")
        if both_edge is None:
            reasons.append("hover-focus-border-not-measured")
        if focus_edge is None or both_edge is None \
                or max(abs(a - b) for a, b in zip(focus_edge, both_edge)) > 6:
            reasons.append("focus-border-differs-without-hover")
        # The border colour is #aac9f2ff: mostly opaque, so the edge pixel must
        # be much closer to it than to the backdrop.
        def distance(pixel, colour):
            return sum((a - b) ** 2 for a, b in zip(pixel, colour))
        if both_edge is not None and backdrop is not None:
            if distance(both_edge, (0xC9, 0xF2, 0xFF)) \
                    >= distance(both_edge, backdrop):
                reasons.append("focus-border-colour-not-drawn")
    return Verdict("pass" if not reasons else "fail", tuple(reasons))


CLASSIFIERS = {
    REST: classify_rest,
    SETTINGS_HOVER: classify_settings_hover,
    DOCK_TILE: classify_dock_tile,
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
        return {
            "mode": self.mode,
            "returncode": self.returncode,
            "verdict": self.verdict.to_dict() if self.verdict else None,
            "facts": self.facts,
            "output": self.output,
        }


class ProbeUnavailable(RuntimeError):
    """No Qt 6 C++ toolchain; callers skip, they never pass."""


class ProbeError(RuntimeError):
    """The probe exists but could not be built or run."""


def _first_existing(candidates) -> Optional[str]:
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _driver_beside(qmake: str) -> Optional[str]:
    """The ``g++`` installed beside the ``qmake`` that answered, if any.

    A probe that links against *this* Qt must compile with the driver from the
    same prefix.  A MinGW ``g++`` from another install links its own ``crt2.o``
    against this Qt install's ``libmingw32.a``, and ``ld`` then reports every CRT
    support symbol as undefined (``_gnu_exception_handler`` and friends) -- a
    missing-PATH symptom that looks like a broken compiler.  See
    ``tests/qt_toolchain_support.py`` for the same rule on the test side.
    """
    prefix = Path(qmake).resolve().parent
    for name in ("g++.exe", "g++"):
        candidate = prefix / name
        if candidate.is_file():
            return str(candidate)
    return None


def toolchain() -> Optional[Toolchain]:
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
    # A MinGW cc1plus started from a plain shell cannot find its own runtime
    # DLLs and exits 1 with no diagnostics; the compiler bin dir first is what
    # turns that silent failure into a real compile.
    env["PATH"] = str(toolchain_.bindir) + os.pathsep + env.get("PATH", "")
    return env


def _run_env(toolchain_: Toolchain) -> Dict[str, str]:
    env = _build_env(toolchain_)
    env["QT_QPA_PLATFORM"] = "offscreen"
    # Software raster: grabWindow() then returns deterministic pixels on every
    # host, instead of depending on a GL driver that offscreen may not have.
    env["QT_QUICK_BACKEND"] = "software"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["QT_ASSUME_STDERR_HAS_CONSOLE"] = "1"
    env.pop("DISPLAY", None)
    return env


def _scene_text(mode: str, classic: Path) -> str:
    uri = classic.resolve().as_uri()
    if mode == DOCK_TILE:
        return (DOCK_SCENE.replace("@CLASSIC@", uri)
                .replace("@TILE@", DOCK_TILE_NAME))
    names = {key: object_name for key, object_name, *_ in OVERLAYS}
    text = (OVERLAYS_SCENE.replace("@CLASSIC@", uri)
            .replace("@LAUNCHER@", names["launcher"])
            .replace("@SETTINGS@", names["settings"])
            .replace("@CENTER@", names["center"])
            .replace("@CONTROLS@", names["controls"])
            .replace("@CARD@", SETTINGS_CARD))
    return text


def _probe_text() -> str:
    """Bind the pinned object names into the compiled measurement."""
    text = PROBE_SOURCE
    for key, object_name, *_ in OVERLAYS:
        text = text.replace("@" + key.upper() + "@", object_name)
    return text.replace("@CARD@", SETTINGS_CARD).replace(
        "@TILE@", DOCK_TILE_NAME)


@dataclass
class Built:
    workspace: Path
    binary: Path
    scenes: Dict[str, Path]
    classic: Path
    toolchain: Toolchain


def build(workspace: Path, classic: Optional[Path] = None) -> Built:
    """Write every scene, compile the probe once, return the runnable binary."""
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
    source = workspace / "classic_state_gap_probe.cpp"
    source.write_text(_probe_text(), encoding="utf-8")
    binary = workspace / ("classic_state_gap_probe.exe" if os.name == "nt"
                          else "classic_state_gap_probe")

    include_args = ["-I" + str(toolchain_.includes)]
    for module in ("QtCore", "QtGui", "QtQml", "QtQuick", "QtTest"):
        module_dir = toolchain_.includes / module
        if module_dir.is_dir():
            include_args.append("-I" + str(module_dir))
    command = [str(toolchain_.gpp), "-std=c++17", "-fPIC", "-DQT_GUI_LIB",
               *include_args, str(source), "-L" + str(toolchain_.libs),
               "-lQt6Quick", "-lQt6Qml", "-lQt6Gui", "-lQt6Core", "-lQt6Test",
               "-o", str(binary)]
    result = subprocess.run(command, cwd=str(workspace),
                            env=_build_env(toolchain_),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=300, check=False)
    if result.returncode != 0:
        message = result.stdout.decode("utf-8", "replace")[-4000:]
        raise ProbeError("Qt probe compile failed:\n" + message)
    return Built(workspace, binary, scenes, classic, toolchain_)


def run(built: Built, mode: str) -> Run:
    command = [str(built.binary), str(built.scenes[mode]), mode]
    result = subprocess.run(command, cwd=str(built.workspace),
                            env=_run_env(built.toolchain),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=180, check=False)
    output = result.stdout.decode("utf-8", "replace")
    facts = parse_facts(output)
    return Run(mode, result.returncode, output, facts,
               CLASSIFIERS[mode](facts))


_WORKSPACES: Dict[str, Built] = {}


def check(mode: str, classic: Optional[Path] = None,
          workspace: Optional[Path] = None) -> Run:
    """Build once per classic directory, then measure and classify."""
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    classic_path = (classic or (ROOT / CLASSIC_REL)).resolve()
    if workspace is None:
        workspace = Path(tempfile.gettempdir()) / (
            "canopy-state-gap-" + str(os.getpid()))
    built = _WORKSPACES.get(str(classic_path))
    if built is None:
        built = build(workspace, classic_path)
        _WORKSPACES[str(classic_path)] = built
    return run(built, mode)


def report(run_: Run) -> str:
    lines = [f"mode: {run_.mode}",
             f"exit: {run_.returncode}",
             f"verdict: {run_.verdict.state if run_.verdict else 'unknown'}"]
    for reason in (run_.verdict.reasons if run_.verdict else ()):
        lines.append("REASON " + reason)
    lines.append("facts:")
    for key in sorted(run_.facts):
        lines.append(f"  {key} = {run_.facts[key]}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure the three reachable Classic shell states.")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--classic", default=None,
                        help="classic directory to measure (default: this tree)")
    parser.add_argument("--json", action="store_true",
                        help="print the structured result")
    parser.add_argument("--explain", action="store_true",
                        help="list the required fact legs and exit")
    options = parser.parse_args(argv)
    if options.explain:
        print("modes:", ", ".join(MODES))
        print("overlays:", ", ".join(key for key, *_ in OVERLAYS))
        return 0
    if toolchain() is None:
        print("NOT_RUN: Qt 6 C++ toolchain not available", file=sys.stderr)
        return 3
    run_ = check(options.mode,
                 Path(options.classic) if options.classic else None)
    if options.json:
        print(json.dumps(run_.to_dict(), indent=2, sort_keys=True))
    else:
        print(report(run_))
    return 0 if run_.verdict and run_.verdict.passed else 1


if __name__ == "__main__":
    sys.exit(main())
