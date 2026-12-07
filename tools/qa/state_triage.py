#!/usr/bin/env python3
"""Bucket every ``MISSING`` shell state as OVER, GAP or FAC -- and prove the rule.

``tools.qa.state_matrix`` says which of the 1,280 declared shell states no test
claims.  It does not say *why* a state is unclaimed.  This module supplies the
why, as three buckets:

``OVER``
    over-modelled: a dimension value in the state has no constructor in the
    compiled shell, so the product cannot present it.
``GAP``
    reachable, but no test drives it yet.
``FAC``
    reachable on a shell that is correct, but it needs a facility this host
    does not have (here: a QPlatformInputContext for ``input-method=active``).

Rules are ordered and disjoint: the first rule whose predicate holds gives the
verdict, and the default is ``GAP``.  Every rule declares the dimensions it
reads (``Rule.reads``); ``tests/test_c100_state_triage.py`` flips every unread
dimension and proves the predicate does not move, so a label cannot silently
grow a dependency on a dimension it reports on.

Why this module exists
----------------------
The first version of this triage labelled 18 states ``FAC`` because they carry
``input-method=active``.  Nine of them are ``settings``/``notifications``/
``quick-controls`` with ``focus=overlays``: the overlay owns the keyboard, but
none of those three panels contains a ``TextField``, so the state is
byte-for-byte its ``input-method=none`` twin.  Calling it ``FAC`` said it needed
an input method; it needs a text target that does not exist.  The old rule only
looked at the ``focus`` dimension and never at what the focused overlay holds.

``text_target()`` now resolves the focused input surface from the whole state --
``panel``, ``menu`` and ``focus`` -- and ``PANEL_TEXT_TARGETS`` / ``TEXTLESS_PANELS``
are checked against the QML they name by ``verify_sources()``.  An overlay that
gains a text field, or loses one, fails that check instead of quietly changing
what the bucket means.

The same audit applied to every other label: ``NO-DRAG``, ``NO-SUBMENU``,
``MENU-IS-A-SCOPE``, ``NO-PANEL-SURFACE`` and ``NO-LOCK-SURFACE`` are global
absence claims, so the one dimension they read is the whole question;
``MENU-OWNS-FOCUS``/``PANEL-OWNS-FOCUS``/``PANEL-CLOSES-MENUS`` read both
dimensions their claim relates.  Only the two input-method labels read a
dimension whose *contents* decided the answer; those are the ones fixed here.

Usage::

    python tools/qa/state_triage.py            # census + per-panel table
    python tools/qa/state_triage.py --format json
    python tools/qa/state_triage.py --check-sources   # exit 4 on QML drift
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import json
import sys
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.qa import state_matrix as sm  # noqa: E402

OVER = "OVER"
GAP = "GAP"
FAC = "FAC"
BUCKETS = (OVER, GAP, FAC)

#: QML controls that accept text and can therefore own an input context.
TEXT_WIDGETS = ("TextField", "TextArea", "TextInput", "TextEdit")

#: The QML surface that renders each open panel, relative to the repo root.
PANEL_QML: Mapping[str, str] = {
    "launcher": "prototype/classic/LauncherOverlay.qml",
    "quick-controls": "prototype/classic/QuickControlsOverlay.qml",
    "settings": "prototype/classic/SettingsPanel.qml",
    "notifications": "prototype/classic/NotificationCenter.qml",
}


@dataclass(frozen=True)
class TextTarget:
    """A surface that accepts text, and the widget that makes it one."""

    qml: str
    widget: str


#: Panels that own a text field.  A panel absent from this map and listed in
#: ``TEXTLESS_PANELS`` cannot attach an input context, whatever ``focus`` says.
PANEL_TEXT_TARGETS: Mapping[str, TextTarget] = {
    "launcher": TextTarget("prototype/classic/LauncherOverlay.qml", "TextField"),
}

#: Panels with an overlay surface but no text-accepting widget.
TEXTLESS_PANELS: Tuple[str, ...] = ("quick-controls", "settings", "notifications")

#: ``focus=window-content`` means the Files window owns the keyboard; its
#: search field is the only text target outside a panel.
WINDOW_TEXT_TARGET = TextTarget("prototype/classic/PreviewWindow.qml", "TextField")


def text_target(fields: Mapping[str, str]) -> Optional[TextTarget]:
    """Return the text target this state can focus, or ``None``.

    Reads the whole state, not just ``focus``:

    * ``menu`` open -- a Qt ``Menu`` popup is its own focus scope, so the
      keyboard is in the menu, not in a panel field;
    * ``panel=closed`` -- no overlay surface exists to own ``focus=overlays``;
    * ``focus=overlays`` -- only the open panel's own contents can hold a field;
    * ``focus=window-content`` -- the Files window's search field;
    * ``focus=none``/``dock-tile`` -- nothing text-accepting holds the keyboard.
    """
    if fields["menu"] != "none":
        return None
    if fields["focus"] == "window-content":
        return WINDOW_TEXT_TARGET
    if fields["focus"] != "overlays" or fields["panel"] == "closed":
        return None
    return PANEL_TEXT_TARGETS.get(fields["panel"])


@dataclass(frozen=True)
class Rule:
    """One bucket rule. ``holds`` is a pure predicate over the state's fields."""

    rule_id: str
    bucket: str
    reason: str
    confidence: str
    reads: Tuple[str, ...]
    holds: Callable[[Mapping[str, str]], bool]


def _field(state: Mapping[str, str], name: str) -> str:
    return state[name]


#: Global absence claims.  Each reads the one dimension its absence questions;
#: there is no other dimension whose contents could change the answer.
_NO_DRAG = Rule(
    "NO-DRAG",
    OVER,
    "no drag implementation: the only five MouseAreas are dismiss scrims "
    "(LauncherOverlay.qml, NotificationCenter.qml, PreviewWindow.qml, "
    "QuickControlsOverlay.qml, SettingsPanel.qml); no DragHandler or drag "
    "property in prototype/classic/*.qml or main.cpp",
    "high",
    ("pointer",),
    lambda s: _field(s, "pointer") == "dragging",
)

_NO_SUBMENU = Rule(
    "NO-SUBMENU",
    OVER,
    "six flat PremiumMenus (ShellMenuPopupSet.qml); no nested Menu and no "
    "sub-menu property in the shell, so menu=submenu has no constructor",
    "high",
    ("menu",),
    lambda s: _field(s, "menu") == "submenu",
)

_MENU_IS_A_SCOPE = Rule(
    "MENU-IS-A-SCOPE",
    OVER,
    "a Qt Menu popup is its own focus scope -- the matrix's own MENU_FOCUS rule "
    "says so (state_matrix.py); menus open only through openMenuAt() from a "
    "click (ShellMenuBar.qml) and dismiss on outside input, so 'open but "
    "unfocused' has no constructor",
    "high",
    ("menu",),
    lambda s: _field(s, "menu") == "open-unfocused",
)

_MENU_OWNS_FOCUS = Rule(
    "MENU-OWNS-FOCUS",
    OVER,
    "menu=open-focused asserts the menu owns focus; pairing it with "
    "focus=dock-tile or window-content contradicts itself, because a Qt Menu "
    "popup holds the focus scope for as long as it is visible "
    "(ShellMenuPopupSet.qml:164-171, opened only through openMenuAt())",
    "high",
    ("menu", "focus"),
    lambda s: _field(s, "menu") != "none" and _field(s, "focus") != "overlays",
)

_PANEL_CLOSES_MENUS = Rule(
    "PANEL-CLOSES-MENUS",
    OVER,
    "every panel's open path closes shell menus: claimOverlayFocus() -> "
    "closeUnownedOverlays() -> closeShellMenus() (LauncherOverlay.qml, "
    "SettingsPanel.qml, NotificationCenter.qml, QuickControlsOverlay.qml); the "
    "bar is under a full-window scrim, so it cannot be clicked to reopen one",
    "high",
    ("panel", "menu"),
    lambda s: _field(s, "panel") != "closed" and _field(s, "menu") != "none",
)

_PANEL_OWNS_FOCUS = Rule(
    "PANEL-OWNS-FOCUS",
    OVER,
    "claimOverlayFocus() forceActiveFocus()es the overlay's first target "
    "(LauncherOverlay.qml, SettingsPanel.qml, NotificationCenter.qml, "
    "QuickControlsOverlay.qml) and each overlay intercepts Tab inside itself, "
    "while its scrim blocks clicks into the Files window or the dock; no path "
    "clears focus while a panel is open, so a panel implies focus=overlays",
    "high",
    ("panel", "focus"),
    lambda s: _field(s, "panel") != "closed" and _field(s, "focus") != "overlays",
)

_NO_PANEL_SURFACE = Rule(
    "NO-PANEL-SURFACE",
    OVER,
    "pointer=hover-panel names the flyout surface; with panel=closed there is "
    "none to hover (the bar is chrome, Main.qml). Low confidence: if the "
    "author meant the bar, these states are reachable bar-hover states instead",
    "low",
    ("panel", "pointer"),
    lambda s: _field(s, "panel") == "closed" and _field(s, "pointer") == "hover-panel",
)

_NO_LOCK = Rule(
    "NO-LOCK-SURFACE",
    OVER,
    "the shell has no lock surface at all (no lock screen in prototype/, "
    "canopy_core/, canopy_features/ or rust/); QuickControlsOverlay.qml only "
    "renders the host's session label 'Locked', so session=locked is not a "
    "shell state",
    "high",
    ("session",),
    lambda s: _field(s, "session") == "locked",
)

#: The two input-method labels.  Both resolve the text target from the state's
#: panel, menu and focus; neither is allowed to answer from ``focus`` alone.
_NO_TEXT_TARGET = Rule(
    "NO-TEXT-TARGET",
    OVER,
    "input-method=active needs a focused text input, and this state has none: "
    "no open panel owns the focus, a menu owns it, or the focused overlay holds "
    "no TextField (the shell's text targets are LauncherOverlay.qml and "
    "PreviewWindow.qml). The state is its input-method=none twin",
    "high",
    ("input-method", "panel", "menu", "focus"),
    lambda s: _field(s, "input-method") == "active" and text_target(s) is None,
)

_IME = Rule(
    "IME",
    FAC,
    "reachable only with an input method: a text field owns the keyboard, so a "
    "QPlatformInputContext could attach, but ibus or fcitx5 plus a text-input "
    "protocol is not installed on this host and the offscreen fixture cannot "
    "compose text",
    "high",
    ("input-method", "panel", "menu", "focus"),
    lambda s: _field(s, "input-method") == "active",
)

#: Ordered, first match wins.  The order is the audit: a state is over-modelled
#: for the first reason that applies, so the census does not double-count.
RULES: Tuple[Rule, ...] = (
    _NO_DRAG,
    _NO_SUBMENU,
    _MENU_IS_A_SCOPE,
    _MENU_OWNS_FOCUS,
    _PANEL_CLOSES_MENUS,
    _PANEL_OWNS_FOCUS,
    _NO_PANEL_SURFACE,
    _NO_LOCK,
    _NO_TEXT_TARGET,
    _IME,
)

GAP_RULE = Rule(
    "GAP",
    GAP,
    "no rule excludes it; every dimension value has a live constructor in the "
    "compiled shell",
    "high",
    (),
    lambda s: True,
)


@dataclass(frozen=True)
class Verdict:
    """One classified state."""

    state_id: str
    rule_id: str
    bucket: str
    reason: str
    confidence: str


@dataclass(frozen=True)
class Census:
    """Every verdict plus the totals a caller may assert on."""

    total: int
    by_bucket: Mapping[str, int]
    by_rule: Mapping[str, int]
    verdicts: Tuple[Verdict, ...]

    def ids_in(self, bucket: str) -> Tuple[str, ...]:
        return tuple(v.state_id for v in self.verdicts if v.bucket == bucket)

    def ids_by_rule(self, rule_id: str) -> Tuple[str, ...]:
        return tuple(v.state_id for v in self.verdicts if v.rule_id == rule_id)

    def counts(self) -> Dict[str, int]:
        counts = {bucket: self.by_bucket.get(bucket, 0) for bucket in BUCKETS}
        counts["total"] = self.total
        return counts


def classify(fields: Mapping[str, str]) -> Rule:
    """Return the first rule that excludes this state, else the GAP default."""
    for rule in RULES:
        if rule.holds(fields):
            return rule
    return GAP_RULE


def verdict_for(state_id: str) -> Verdict:
    """Classify one state id (``panel/menu/pointer/focus/session/input-method``)."""
    fields = sm.parse_state_id(state_id)
    rule = classify(fields)
    return Verdict(state_id, rule.rule_id, rule.bucket, rule.reason, rule.confidence)


def triage(matrix: Optional[sm.Matrix] = None) -> Census:
    """Classify every ``MISSING`` cell of ``matrix`` (default: the committed ledger)."""
    if matrix is None:
        matrix = sm.build_matrix(sm.load_claims(REPO_ROOT / "tools" / "qa" / "state_claims.json"))
    verdicts = []
    by_bucket: Dict[str, int] = {}
    by_rule: Dict[str, int] = {}
    for cell in matrix.cells:
        if cell.status != sm.MISSING:
            continue
        rule = classify(cell.state.fields)
        verdicts.append(
            Verdict(cell.state.id, rule.rule_id, rule.bucket, rule.reason, rule.confidence)
        )
        by_bucket[rule.bucket] = by_bucket.get(rule.bucket, 0) + 1
        by_rule[rule.rule_id] = by_rule.get(rule.rule_id, 0) + 1
    return Census(len(verdicts), by_bucket, by_rule, tuple(verdicts))


def verify_sources(root: Path = REPO_ROOT) -> Tuple[str, ...]:
    """Check that the text-target declarations still match the QML they name.

    This is the part the old rule skipped.  ``TEXTLESS_PANELS`` is a claim about
    file contents, so it is read from the files here; a new ``TextField`` in
    Settings fails the check and forces the bucket to be re-derived.
    """
    problems = []
    root = Path(root)
    # Derive the open panels from the matrix's own dimension, so adding a panel
    # value without a QML surface fails here instead of silently triaging it.
    panel_values = next(d.values for d in sm.DIMENSIONS if d.name == "panel")
    open_panels = {value for value in panel_values if value != "closed"}
    if open_panels != set(PANEL_QML):
        problems.append(
            "PANEL_QML covers {} but the panel dimension declares {}".format(
                sorted(PANEL_QML), sorted(open_panels)
            )
        )
    for panel, target in PANEL_TEXT_TARGETS.items():
        path = root / target.qml
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            problems.append("text target for {} is unreadable: {}".format(panel, target.qml))
            continue
        if target.widget not in text:
            problems.append(
                "{} declares a {} but {} contains none".format(panel, target.widget, target.qml)
            )
    for panel in TEXTLESS_PANELS:
        qml = PANEL_QML.get(panel)
        if qml is None:
            problems.append("textless panel {} has no declared QML surface".format(panel))
            continue
        try:
            text = (root / qml).read_text(encoding="utf-8")
        except OSError:
            problems.append("textless panel {} is unreadable: {}".format(panel, qml))
            continue
        for widget in TEXT_WIDGETS:
            if widget in text:
                problems.append(
                    "{} is declared textless but {} contains {}".format(panel, qml, widget)
                )
    try:
        window_text = (root / WINDOW_TEXT_TARGET.qml).read_text(encoding="utf-8")
    except OSError:
        problems.append("window text target is unreadable: " + WINDOW_TEXT_TARGET.qml)
    else:
        if WINDOW_TEXT_TARGET.widget not in window_text:
            problems.append(
                "window content declares a {} but {} contains none".format(
                    WINDOW_TEXT_TARGET.widget, WINDOW_TEXT_TARGET.qml
                )
            )
    return tuple(problems)


def _panel_of(state_id: str) -> str:
    return state_id.split("/")[0]


def render_summary(census: Census) -> str:
    lines = [
        "state triage: {} missing states".format(census.total),
        "  OVER {}  GAP {}  FAC {}".format(
            census.by_bucket.get(OVER, 0), census.by_bucket.get(GAP, 0), census.by_bucket.get(FAC, 0)
        ),
        "",
        "by rule (ordered, first match wins):",
    ]
    for rule in RULES:
        lines.append(
            "  {:<20} {:<4} {:>4}".format(
                rule.rule_id, rule.bucket, census.by_rule.get(rule.rule_id, 0)
            )
        )
    lines.append(
        "  {:<20} {:<4} {:>4}".format("GAP (default)", GAP, census.by_rule.get("GAP", 0))
    )
    panels = sorted({_panel_of(v.state_id) for v in census.verdicts})
    lines.append("")
    lines.append("by panel:")
    lines.append("  {:<15} {:>4} {:>4} {:>4} {:>4}".format("panel", "miss", "OVER", "GAP", "FAC"))
    for panel in panels:
        rows = [v for v in census.verdicts if _panel_of(v.state_id) == panel]
        lines.append(
            "  {:<15} {:>4} {:>4} {:>4} {:>4}".format(
                panel,
                len(rows),
                sum(1 for v in rows if v.bucket == OVER),
                sum(1 for v in rows if v.bucket == GAP),
                sum(1 for v in rows if v.bucket == FAC),
            )
        )
    return "\n".join(lines)


def render_json(census: Census) -> str:
    document = {
        "schema": 1,
        "total": census.total,
        "buckets": census.counts(),
        "rules": dict(sorted(census.by_rule.items())),
        "verdicts": [
            {
                "state": verdict.state_id,
                "bucket": verdict.bucket,
                "rule": verdict.rule_id,
                "confidence": verdict.confidence,
            }
            for verdict in census.verdicts
        ],
    }
    return json.dumps(document, indent=2, sort_keys=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--claims", metavar="PATH", help="claims ledger (default: committed)")
    parser.add_argument("--format", choices=("summary", "json"), default="summary")
    parser.add_argument(
        "--check-sources",
        action="store_true",
        help="exit 4 when the text-target declarations disagree with the QML",
    )
    arguments = parser.parse_args(argv)

    if arguments.claims:
        claims = sm.load_claims(arguments.claims)
    else:
        claims = sm.load_claims(REPO_ROOT / "tools" / "qa" / "state_claims.json")
    census = triage(sm.build_matrix(claims))

    if arguments.format == "json":
        print(render_json(census))
    else:
        print(render_summary(census))
        problems = verify_sources()
        if problems:
            print("")
            print("source check: DISAGREE")
            for problem in problems:
                print("  " + problem)
        else:
            print("")
            print("source check: the text targets match prototype/classic")

    if arguments.check_sources and verify_sources():
        return 4
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # pragma: no cover - piped into head(1)
        sys.exit(0)
