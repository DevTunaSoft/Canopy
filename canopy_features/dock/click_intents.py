"""The four outcomes a Classic dock click may resolve to, as value types.

The compiled Qt dock emits ``activated(string applicationName)`` from
DockTile.qml. That string crosses a QML trust boundary: it must never become a
command, path, URL, desktop-file id or argument. The dock therefore resolves
each activation to exactly one of :class:`IntentKind`'s four values before any
launch or focus is attempted.

**Where that decision is made.** Not here. The compiled shell owns it, once per
click, in ``WindowActivationState::resolveActivation``
(``prototype/classic/WindowActivationState.cpp``)::

    if (!m_trusted || !isApprovedDockName(appId) || !isApprovedOrigin(originApp))
        return "REJECT";
    if (isRunning(appId)) {
        if (!m_launcherEnabled) return "IGNORE";
        return authorized(originApp, appId) ? "FOCUS" : "REJECT";
    }
    if (m_installed.contains(appId) && m_launcherEnabled) return "LAUNCH";
    return "REJECT";

That function is the handler for every gated dock tile (Files, Browser, Mail,
Calendar, Photos, Music, Terminal) and is consulted once per click by the
bridges in ``prototype/classic/main.cpp``. This module used to carry a second
copy of the same rules as ``DockClickMapper``; that class was deleted, because
two decision-makers for one click is the defect rather than the fix. The
evidence, the before/after intent table and the rejected alternative are
recorded in ``tests/test_c100_dock_intent_wiring.py``.

**What remains is the vocabulary**, and only the vocabulary: the four kinds, the
frozen payload a host may pass between the shell's decision and its consumers
(``dock_action_preview`` and ``dock_presentation_intent`` both take a
:class:`ClickIntent` and check ``kind``/``name``/``reason``), and the approved
label set that mirrors the host GIO allowlist in
``prototype/classic/SystemAppLauncher.cpp``.

Nothing here launches, focuses, polls, reads a file at call time or imports Qt.
The approved label set is read once, at import, from the compiled allowlist
(:mod:`canopy_features.system.launch_allowlist`): the labels are data, and a
copy would be the next thing to go stale.
"""

from dataclasses import dataclass
from enum import Enum

from canopy_features.system.launch_allowlist import LABELS

# The host GIO allowlist in prototype/classic/SystemAppLauncher.cpp and
# WindowActivationState::approvedDockNames(), read from the compiled table
# rather than restated. Exact, case-sensitive dock labels only; no desktop ids
# or free-form input. Trash is deliberately absent: it is a direct
# SystemAppLauncher connection with no intent gate.
APPROVED_DOCK_NAMES = frozenset(LABELS)


class IntentKind(Enum):
    """The only actions a host is allowed to take from a dock click."""

    LAUNCH = "launch"
    FOCUS = "focus"
    REJECT = "reject"
    IGNORE = "ignore"


@dataclass(frozen=True)
class ClickIntent:
    """Decision payload. Frozen, so no caller can mutate a resolved intent."""

    kind: IntentKind
    name: str
    reason: str

    @property
    def actionable(self):
        return self.kind in (IntentKind.LAUNCH, IntentKind.FOCUS)
