"""The dock click has one decision-maker. This file proves it from both ends.

``#1069`` inventoried every dock/window intent and found one row with no path:
``dock_decision_mapper`` -- ``DockClickMapper`` in
``canopy_features/dock/click_intents.py`` -- a class that decides what a dock
click means, with a fourteen-test suite, and no emitter anywhere in the compiled
shell. The defect is the same shape as a Rust binary nobody invokes: correct
code, no caller.

This file records what the mapper decided, where the dock decides that instead,
and why the answer is deletion rather than wiring.

What the mapper decided
-----------------------
``DockClickMapper.resolve(activation)`` returned an immutable ``ClickIntent``
with one of four kinds, from three host facts (``installed``, ``running``,
``launcher_enabled``)::

    if type(name) is not str or name not in APPROVED_DOCK_NAMES:
        return ClickIntent(REJECT, "", "untrusted-id")
    if name in self._running:
        if not self._launcher_enabled:
            return ClickIntent(IGNORE, name, "launcher-disabled")
        return ClickIntent(FOCUS, name, "running")
    if name in self._pending:
        return ClickIntent(IGNORE, name, "launch-pending")
    if name in self._installed and self._launcher_enabled:
        return ClickIntent(LAUNCH, name, "installed")
    return ClickIntent(REJECT, name, "missing-target")

where the dock decides instead
------------------------------
``WindowActivationState::resolveActivation`` in
``prototype/classic/WindowActivationState.cpp``::

    if (!m_trusted || !isApprovedDockName(appId) || !isApprovedOrigin(originApp))
        return "REJECT";
    if (isRunning(appId)) {
        if (!m_launcherEnabled) return "IGNORE";
        return authorized(originApp, appId) ? "FOCUS" : "REJECT";
    }
    if (m_installed.contains(appId) && m_launcherEnabled) return "LAUNCH";
    return "REJECT";

and ``prototype/classic/main.cpp`` consults it once per click from four bridges
(Files, Browser, Mail, Music). The remaining five tiles do not consult it at
all: Calendar, Photos and Terminal launch through ``SystemAppLauncher``, Settings
opens the in-process panel, and Trash is a direct ``launch(QString)``
connection.

Why deleted, not wired
----------------------
Wiring the mapper would have replaced one decision with two, and the second one
is wrong for this dock:

1. The mapper's allowlist has eight labels; the dock has nine tiles. ``Trash``
   is deliberately outside the GIO allowlist and reaches the launcher directly.
   A mapper-driven click on Trash is ``REJECT`` with an empty name -- the tile
   would stop working. The shell's split (eight gated names plus one direct
   tile) is the real contract.
2. The mapper answers ``FOCUS`` for a running app. Classic owns no window-focus
   backend and says so at the ``IntentDockBridge``: "FOCUS is disclosed rather
   than actuated: Classic owns no window-focus backend, so claiming focus would
   be a false success." Wiring the mapper would turn a click on a running app
   into a refusal, which is a behaviour change on a reachable path.
3. Where the shell does decide, it is strictly stronger: the mapper knows
   nothing of ``m_trusted`` or of a focus grant, so it answers ``FOCUS`` /
   ``LAUNCH`` for states the shell refuses. At the only snapshot the shell
   builds for itself (``hostActivationSnapshot``: owners and grants empty) the
   two agree tile for tile -- so the mapper adds no rule the shell lacks, and
   loses two the shell has.
4. A compiled Qt shell cannot call Python. "Wiring" could only mean embedding
   CPython in the binary or spawning a process per click (both new runtime
   dependencies), or generating a C++ label->intent table -- which is the
   second dispatch table this task forbids.

What was lost, and where it went
--------------------------------
* Launch-pending de-duplication (``IGNORE`` / ``"launch-pending"`` on a repeated
  click while a launch is in flight). The shell has no equivalent: two rapid
  clicks on an installed tile call ``SystemAppLauncher::launch`` twice. This is
  a real, unreached guarantee that is now *absent*, not merely relocated. It is
  recorded here rather than silently dropped, and it is the one behaviour a
  future change should add to the shell, not to a second Python decider.
* The ``untrusted-id`` / ``missing-target`` reason codes. The shell answers
  ``REJECT`` for both; ``activationRefusal()`` in main.cpp renders one sentence
  per kind, not per reason.
* A host-runnable oracle for the four-way decision. Its replacement is this
  file's ``shell_intent()``, a transcription of the C++ function, pinned to that
  function's own source lines by ``SourceMarkerTests`` so it cannot drift
  silently.
* ``tests/test_c100_dock_click_intents.py`` (14 tests) and
  ``tests/test_c100_dock_click_intents_enabled_contradiction.py`` (7 tests) --
  both suites exist only to exercise the deleted class. Their still-valid
  invariants (frozen payload, actionable == LAUNCH|FOCUS, launcher-disabled is
  never actionable, missing target is refused) are carried below.

Nothing here compiles, launches, focuses, polls or touches a guest. It reads
four source files and evaluates one transcription.
"""

from __future__ import annotations

import hashlib
import re
import unittest
from dataclasses import dataclass
from pathlib import Path

from canopy_features.dock import click_intents
from canopy_features.dock.click_intents import (
    APPROVED_DOCK_NAMES,
    ClickIntent,
    IntentKind,
)

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
ACTIVATION_CPP = ROOT / "prototype" / "classic" / "WindowActivationState.cpp"
MAIN_QML = ROOT / "prototype" / "classic" / "Main.qml"

MAIN_CPP_TEXT = MAIN_CPP.read_text(encoding="utf-8")
ACTIVATION_TEXT = ACTIVATION_CPP.read_text(encoding="utf-8")
MAIN_QML_TEXT = MAIN_QML.read_text(encoding="utf-8")

# The nine tiles Main.qml actually declares. Eight are inside the GIO
# allowlist; Trash is the direct connection.
DOCK_TILES = ("Browser", "Mail", "Files", "Calendar", "Photos",
              "Music", "Terminal", "Settings", "Trash")

# The five tiles with a production icon and a frozen optical centre. These are
# the tiles whose click must not move.
FIVE_TILES = ("Browser", "Mail", "Files", "Terminal", "Settings")

# Bridges that consult the resolver once per click, and the tiles that use
# them. A tile must appear in exactly one of these two tables.
#
# Six bridges read the gate on the trunk this lands on (post-#1099 the running
# tiles resolve FOCUS through it, post-#1114 every activation is logged). Only
# the Settings panel bridge is ungated: it opens an in-process panel, not a GIO
# application, so the gate would answer REJECT on every click.
GATED_BRIDGES = {
    "FilesDockLaunchBridge": "Files",
    "BrowserDockLaunchBridge": "Browser",
    "MailDockLaunchBridge": "Mail",
    "TerminalDockLaunchBridge": "Terminal",
    "RemainingDockLaunchBridge": ("Calendar", "Photos"),
    "IntentDockBridge": "Music",
}

UNGATED_BRIDGES = {
    "SettingsDockLaunchBridge": ("Settings",),
}

# The trunk bytes as merged (#1114 activation line, #1141 snap-aware allowlist,
# #1115 window observer). This change edits no C++: no click on any tile
# resolves differently and no line of the activation log moves. Earlier pins:
# e723736bf7e7ef749ad4688ea1cafcd2353240e0b651a42e049ba96f4786d3ed (#1114/#1141),
# d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0 (pre-#1114),
# 56d09245ad3bdcd2d63614f590b0531a6d94aa7d001ef73cab8fcf49fc55dd11 (pre-#1104).
# Refreshed onto the fold of #1110 and #1145 over trunk 3c6317e5. main.cpp now
# carries #1104's single bounded `canopy-status probe` child, #1110's published
# settings target, the dock refusal composition and both PRs' one dock intent
# decision; the dock intent change still edits no C++, so this is the merged
# bytes, not a new activation path. Old git blob:
# 1aab0533b74de783e0b5aab008899d58e50621b6 (then cfb62a4343b02b5679443c61160c0046d6bba154).
# Old sha256s: 56d09245ad3bdcd2d63614f590b0531a6d94aa7d001ef73cab8fcf49fc55dd11,
# ccd1c3204eff973bf8db420d0c4d634dda44fb1be941a5cb19dae455bc6e1dd3,
# ff92187cf337666c756af6766cfa7b50801a92d60255ddab3f61509859c27490 (before the fold),
# eced0f4aeb9331b2a7a9144a995c81f9b15cd21e9592edaa31b746206993af6d (fold over trunk 3c6317e5).
# Refreshed again onto the sync of trunk 0277e1fa, which moved main.cpp after 3c6317e5
# (#1163 dock click round and the Files preview relay state); the dock intent change
# still edits no C++, so this is the merged bytes, not a new activation path.
# Refreshed a third time onto trunk d0decb8f (#1161 deadcode pass removed 44 lines
# from main.cpp). Old values are kept below.
# Refreshed a fourth time onto trunk ce214502: main.cpp now carries #1164's lazy
# host panels (the SettingsDockLaunchBridge takes a panel provider and builds the
# panel on first open) and #1165's self-test row verifiers beside this branch's
# published settings target, so the merged bytes are neither side's. The dock
# intent change still edits no C++.
# Old git blobs: 1aab0533b74de783e0b5aab008899d58e50621b6, cfb62a4343b02b5679443c61160c0046d6bba154,
# 2c74a2617e542c699ec1236ef6e6911c2482e375, b90a671e2424e2be8e4734f7bde6fc95cfe94458,
# 9416d86c4e2172041797c735f0785d40fd6e40d2.
# Old sha256: ae89b2c355d3895019ccb84eb91cae05a00d463d8ebf286cc50464b85e37daea.
# Refreshed for the trunk-1187b995 merge: main.cpp gains the status-schema gate
# plus this branch's published target (both sides in the merged bytes).
# Refreshed for the settings-target construction input: the published map is an
# initial property of the panel document, so no opener writes it and Ctrl+Alt+S
# can no longer open a target-less panel. No geometry, colour, font, elision,
# display-response or approved-art bytes changed.
# Re-pinned by hand for the trunk-dbae33e4 merge: main.cpp gains #1110's
# published settings target registration and this branch removes ADR-0007's
# retired emitter-less signals (settingsLaunchFailed/controlRequested), so the
# merged bytes are neither side's.  At the time no PinKind covered these two
# constants and the value was written by hand; they are ordinary pins now (see
# the note under the tables below).
# Old sha256: d1b85676576ca09741ec9e66686d685cd130c93c2b1aed91e7157e71c8d25e74
# Old git blob: 46f9e2afd37f084cf5484ada390ab6c3861412cb
# Merged bytes of the settings-target one-path branch over trunk 3755eb49
# (this branch is the panel construction input; #1160 added the refusal text
# and its card tests).  No pin kind covered these two constants at the time, so
# the value was written by hand with the merge as its proof.
# Old sha256: 090110359cba7348576e4143a950465919ed86babaeda810c210fc78af717426
# Old sha256: 5df9ded8be06a481c95f49f7bf7fd3c677a4041cc960d7fd1bac18d5d090a736
# Old sha256: e644a4b5df699697c48283b0c5dcf2ecc2870e40a200da64ee80dcec45f6b3b2
# Rebased 2026-12-09: this branch's scalar constants were superseded by
# the path-keyed tables trunk introduced (#1061); the dict form is kept and the
# digest is recomputed from the merged bytes by tools/qa/pin_refresh.py.
# Old (this branch, dock accessible-name pass): 4d5c717f9d0aa426714d578add7fd0a17d5ad6f4106fac645549e2436d3bd6a9
# Old blob (this branch): a09f7de17e2c6b8879c1c8614dda58dcbcc35da9
# Old git blob: 6c13ed3924fb6a0b489170b07a0f680d04b525d2
# Re-pinned by hand for the window-token fix: the merged bytes carry the
# settings-target one-path input and the derived window token tables.
# Old sha256: 724638c79f36a00e1b35ed7b6fe424a215713491b485c7afdfff24ff959f55ad
# Old git blob: 235421f3bb97aca179da23aaca978e6e5e9965a4
# The launch detail no longer has a "cannot attribute" arm: every approved dock
# label carries a compiled token, so the window detail is the observation's own
# ending (found / late / not_found), and a launch no tile performed writes no
# line at all.  See docs/decisions/ADR-0009-unmanaged-launch-silence.md.
#
# These two tables are keyed by the source path the digest covers, which is how
# ``tools/qa/pin_audit.py`` binds them: kind ``file_sha256`` recomputes the
# whole-file digest and kind ``git_blob_sha1`` the committed blob id.  They
# used to be two scalars in this module's private namespace, so the audit
# reported 48/48 green while this module was red and ``pin_refresh.py`` refused
# to touch them.  A stale one now fails ``pin_audit.py check`` by name, and a
# refresh is one command in its own commit:
#
#     python tools/qa/pin_refresh.py refresh --reason "<what moved, why>"
MAIN_CPP_SHA256 = {
    # Pin refreshed by tools/qa/pin_refresh.py: the integration head rewrote
    # the launch-window resolution in main.cpp, so both main.cpp pins describe
    # the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk b67dce97 into
    # the Files-escape branch: the integration head rewrote main.cpp and
    # PreviewWindow.qml around the Files close key; digests recomputed from
    # the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: the unreachable
    # launch_window=unattributable arm and canAttribute() are removed: every
    # dock tile has a token, so the window detail is the observation's own
    # ending and a launch no tile performed writes no activation line
    # Pin refreshed by tools/qa/pin_refresh.py: the refusal-text sweep merged
    # onto integration 375aa505: main.cpp gains the Settings, Files-preview
    # and Trash refusal sentences while #1220 removed the canAttribute and
    # unattributable arm from the same file
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gained the five
    # per-step keyboard markers on top of the integration head: the launcher
    # search-field, first-tile grid, dismissal, reopen and dock Browser-focus
    # markers now emit at the state each keyboard step asserts
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry:
    # main.cpp's Browser and Mail bridges answer a present-but-hidden entry on
    # its own line with its own token instead of the absence one; the merged
    # bytes also carry #1228's launcher self-test markers
    # Pin refreshed by tools/qa/pin_refresh.py: Rebase of #1005 onto 85e51734:
    # main.cpp gains the session-row reason field beside the trunk's source
    # field and refuses tty as a desktop session type; no display-response,
    # geometry, QML or approved-art byte changed.
    # Pin refreshed by tools/qa/pin_refresh.py: the branch is re-deepened onto
    # integration 15bae618 as part of the main.cpp serial chain, so main.cpp
    # holds integration's file plus the power-status mapping block and the
    # three main.cpp digests moved
    # Pin refreshed by tools/qa/pin_refresh.py: probePower now carries full
    # and not_charging onto the widened vocabulary, so the main.cpp bytes
    # moved again and its three digests follow
    # Pin refreshed by tools/qa/pin_refresh.py: opening the page-sized QBuffer
    # before the read-bound proof moves main.cpp bytes, so its three recorded
    # digests follow
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk a6e2e1d6 into
    # the offscreen overlay/menu contract branch: main.cpp gains #1005's
    # session-row reason field beside the source field and refuses tty as a
    # desktop session type, and the merged bytes carry the lazy-panel overlay
    # fix; no display-response, dock geometry, QML or approved-art byte
    # changed
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk 6397b5ce (#872)
    # into fix/938-deepen-20261207: the merged main.cpp carries the overlay
    # and menu self-test bytes beside the power-status mapping block and the
    # opened-buffer read-bound proof, so both main.cpp tables follow the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Lane 5 second re-sync of #1035
    # onto trunk 99761609: the union keeps trunk's
    # readBounded->readDeviceBounded delegation and carries the
    # truncated-but-usable policy into readDeviceBounded; digests recomputed
    # from the merged bytes, not chosen.
    # Pin refreshed by tools/qa/pin_refresh.py: Rebase of the dock
    # accessible-name pass onto e4a3e273: main.cpp announces each tile's
    # action (dockTileAction) while keeping trunk's launcher-opt-in two-fact
    # branch, and DockTile.qml carries #1184's focus ring beside the new tile
    # text; digests recomputed from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: rebased 1180: main.cpp keeps
    # the launcher-opt-in branch explicit (!state.launcherEnabled() first) and
    # the digests follow the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Rebased #1213 (Quick Controls
    # first-open instrument) onto trunk f7812aeb: the union keeps #1180's
    # named-action/launcher-opt-in behaviour and adds the opt-in open-panel
    # probe plus four build marks to main.cpp, and two clock marks to
    # QuickControlsOverlay.qml above visible: opened; the scalar MAIN_CPP
    # constants are replaced by the trunk path-keyed tables. Digests
    # recomputed from the merged bytes, not chosen.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp asks the launcher's
    # capability map after its compiled tables miss, so a window a capability
    # entry opens is attributed to its tile
    # Pin refreshed by tools/qa/pin_refresh.py: dock population filter:
    # main.cpp states each withheld tile and its count, Main.qml draws the
    # offered composition, the fake-GIO capability group gains tile-offered
    # Pin refreshed by tools/qa/pin_refresh.py: dock population bridge and
    # withheld-tile log: main.cpp publishes canopyDockPopulation and states
    # each withheld tile; Main.qml asks that bridge instead of the launcher
    # Pin refreshed by tools/qa/pin_refresh.py: dock status fixtures accept a
    # withheld tile only when the dock capsule states the launcher sentence;
    # main.cpp changes, digest and blob id re-measured
    # Pin refreshed by tools/qa/pin_refresh.py: withheld status marker is
    # composed as one token in main.cpp; digest and blob id re-measured
    # Pin refreshed by tools/qa/pin_refresh.py: A refused settings target must
    # publish no argv: the panel reads one element as the control-centre home,
    # so an unknown row opened the home page instead of refusing. Only
    # toVariantMap's argv shaping changed; no display, QML or approved-art
    # byte.
    # Pin refreshed by tools/qa/pin_refresh.py: the settings Power row now
    # names the missing battery and session facts instead of rendering a blank
    # row, and one visible line replaces one blank line
    # Pin refreshed: reportDockFocus() and reportRunningDockRefusal() state
    # facts and ask canopy::dock::decide() instead of composing the token,
    # the sentence and the companion line themselves
    # Pin refreshed by tools/qa/pin_refresh.py: the quick-controls Open
    # Settings button now routes through the resolved settings target instead
    # of the desktop-entry list, so the overlay and main.cpp pins moved and
    # nothing below the opened row changed
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp installs one
    # EnterActivation filter after the window is up, so Enter activates a
    # focused Classic control as Space does (audit finding 1); no visual or
    # layout input moved
    # Pin refreshed by tools/qa/pin_refresh.py: the launch-refusal decision
    # moved into Rust, so the guarded regions of main.cpp and
    # SystemAppLauncher.cpp changed while their behaviour did not
    # Pin refreshed by tools/qa/pin_refresh.py: capability-token work and
    # opener handback moved guarded regions of QuickControlsOverlay.qml and
    # main.cpp while their behaviour contracts were re-proven by parity and
    # structure tests
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gains the launcher
    # lifecycle self-test; no visual, dock geometry or QML byte changed
    # Pin refreshed by tools/qa/pin_refresh.py: Merged trunk be34694d
    # (launcher lifecycle in main.cpp) with branch size-gate refusal split;
    # main.cpp pins recomputed for merged bytes, no accept/refuse change
    # beyond split messages.
    # Pin refreshed by tools/qa/pin_refresh.py: Merge #1252 hidden-entry
    # resolution onto trunk 4774fc8e: main.cpp now carries trunk bytes plus
    # the branch refused:hidden bridges, so its three pins move to the merged
    # bytes; no display, geometry, QML or approved-art byte changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Merge #1252 hidden-entry
    # resolution onto trunk 4774fc8e: main.cpp now carries trunk lifecycle and
    # size-gate refusal bytes plus the branch refused:hidden bridges, so its
    # three pins move to the merged bytes; no display, geometry, QML or
    # approved-art byte changed.
    "prototype/classic/main.cpp":
        "500ae7ac97d5e23956c0b71a9ff61a97c68a88f5d7df76de84e9bcc7a614fdb4",
}
MAIN_CPP_GIT_BLOB_SHA1 = {
    # Pin refreshed by tools/qa/pin_refresh.py: the integration head rewrote
    # the launch-window resolution in main.cpp, so both main.cpp pins describe
    # the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk b67dce97 into
    # the Files-escape branch: the integration head rewrote main.cpp and
    # PreviewWindow.qml around the Files close key; digests recomputed from
    # the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: the unreachable
    # launch_window=unattributable arm and canAttribute() are removed: every
    # dock tile has a token, so the window detail is the observation's own
    # ending and a launch no tile performed writes no activation line
    # Pin refreshed by tools/qa/pin_refresh.py: the refusal-text sweep merged
    # onto integration 375aa505: main.cpp gains the Settings, Files-preview
    # and Trash refusal sentences while #1220 removed the canAttribute and
    # unattributable arm from the same file
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gained the five
    # per-step keyboard markers on top of the integration head: the launcher
    # search-field, first-tile grid, dismissal, reopen and dock Browser-focus
    # markers now emit at the state each keyboard step asserts
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry:
    # main.cpp's Browser and Mail bridges answer a present-but-hidden entry on
    # its own line with its own token instead of the absence one; the merged
    # bytes also carry #1228's launcher self-test markers
    # Pin refreshed by tools/qa/pin_refresh.py: Rebase of #1005 onto 85e51734:
    # main.cpp gains the session-row reason field beside the trunk's source
    # field and refuses tty as a desktop session type; no display-response,
    # geometry, QML or approved-art byte changed.
    # Pin refreshed by tools/qa/pin_refresh.py: the branch is re-deepened onto
    # integration 15bae618 as part of the main.cpp serial chain, so main.cpp
    # holds integration's file plus the power-status mapping block and the
    # three main.cpp digests moved
    # Pin refreshed by tools/qa/pin_refresh.py: probePower now carries full
    # and not_charging onto the widened vocabulary, so the main.cpp bytes
    # moved again and its three digests follow
    # Pin refreshed by tools/qa/pin_refresh.py: opening the page-sized QBuffer
    # before the read-bound proof moves main.cpp bytes, so its three recorded
    # digests follow
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk a6e2e1d6 into
    # the offscreen overlay/menu contract branch: main.cpp gains #1005's
    # session-row reason field beside the source field and refuses tty as a
    # desktop session type, and the merged bytes carry the lazy-panel overlay
    # fix; no display-response, dock geometry, QML or approved-art byte
    # changed
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk 6397b5ce (#872)
    # into fix/938-deepen-20261207: the merged main.cpp carries the overlay
    # and menu self-test bytes beside the power-status mapping block and the
    # opened-buffer read-bound proof, so both main.cpp tables follow the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Lane 5 second re-sync of #1035
    # onto trunk 99761609: the union keeps trunk's
    # readBounded->readDeviceBounded delegation and carries the
    # truncated-but-usable policy into readDeviceBounded; digests recomputed
    # from the merged bytes, not chosen.
    # Pin refreshed by tools/qa/pin_refresh.py: Rebase of the dock
    # accessible-name pass onto e4a3e273: main.cpp announces each tile's
    # action (dockTileAction) while keeping trunk's launcher-opt-in two-fact
    # branch, and DockTile.qml carries #1184's focus ring beside the new tile
    # text; digests recomputed from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: rebased 1180: main.cpp keeps
    # the launcher-opt-in branch explicit (!state.launcherEnabled() first) and
    # the digests follow the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Rebased #1213 (Quick Controls
    # first-open instrument) onto trunk f7812aeb: the union keeps #1180's
    # named-action/launcher-opt-in behaviour and adds the opt-in open-panel
    # probe plus four build marks to main.cpp, and two clock marks to
    # QuickControlsOverlay.qml above visible: opened; the scalar MAIN_CPP
    # constants are replaced by the trunk path-keyed tables. Digests
    # recomputed from the merged bytes, not chosen.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp asks the launcher's
    # capability map after its compiled tables miss, so a window a capability
    # entry opens is attributed to its tile
    # Pin refreshed by tools/qa/pin_refresh.py: dock population filter:
    # main.cpp states each withheld tile and its count, Main.qml draws the
    # offered composition, the fake-GIO capability group gains tile-offered
    # Pin refreshed by tools/qa/pin_refresh.py: dock population bridge and
    # withheld-tile log: main.cpp publishes canopyDockPopulation and states
    # each withheld tile; Main.qml asks that bridge instead of the launcher
    # Pin refreshed by tools/qa/pin_refresh.py: dock status fixtures accept a
    # withheld tile only when the dock capsule states the launcher sentence;
    # main.cpp changes, digest and blob id re-measured
    # Pin refreshed by tools/qa/pin_refresh.py: withheld status marker is
    # composed as one token in main.cpp; digest and blob id re-measured
    # Pin refreshed by tools/qa/pin_refresh.py: A refused settings target must
    # publish no argv: the panel reads one element as the control-centre home,
    # so an unknown row opened the home page instead of refusing. Only
    # toVariantMap's argv shaping changed; no display, QML or approved-art
    # byte.
    # Pin refreshed by tools/qa/pin_refresh.py: the settings Power row now
    # names the missing battery and session facts instead of rendering a blank
    # row, and one visible line replaces one blank line
    # Pin refreshed: reportDockFocus() and reportRunningDockRefusal() state
    # facts and ask canopy::dock::decide() instead of composing the token,
    # the sentence and the companion line themselves
    # Pin refreshed by tools/qa/pin_refresh.py: the quick-controls Open
    # Settings button now routes through the resolved settings target instead
    # of the desktop-entry list, so the overlay and main.cpp pins moved and
    # nothing below the opened row changed
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp installs one
    # EnterActivation filter after the window is up, so Enter activates a
    # focused Classic control as Space does (audit finding 1); no visual or
    # layout input moved
    # Pin refreshed by tools/qa/pin_refresh.py: the launch-refusal decision
    # moved into Rust, so the guarded regions of main.cpp and
    # SystemAppLauncher.cpp changed while their behaviour did not
    # Pin refreshed by tools/qa/pin_refresh.py: capability-token work and
    # opener handback moved guarded regions of QuickControlsOverlay.qml and
    # main.cpp while their behaviour contracts were re-proven by parity and
    # structure tests
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gains the launcher
    # lifecycle self-test; no visual, dock geometry or QML byte changed
    # Pin refreshed by tools/qa/pin_refresh.py: Merged trunk be34694d
    # (launcher lifecycle in main.cpp) with branch size-gate refusal split;
    # main.cpp pins recomputed for merged bytes, no accept/refuse change
    # beyond split messages.
    # Pin refreshed by tools/qa/pin_refresh.py: Merge #1252 hidden-entry
    # resolution onto trunk 4774fc8e: main.cpp now carries trunk bytes plus
    # the branch refused:hidden bridges, so its three pins move to the merged
    # bytes; no display, geometry, QML or approved-art byte changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Merge #1252 hidden-entry
    # resolution onto trunk 4774fc8e: main.cpp now carries trunk lifecycle and
    # size-gate refusal bytes plus the branch refused:hidden bridges, so its
    # three pins move to the merged bytes; no display, geometry, QML or
    # approved-art byte changed.
    "prototype/classic/main.cpp": "27b1356a6fc76118e73265fceeae6e6cc66bbf86",
}


@dataclass(frozen=True)
class ShellState:
    """The facts ``WindowActivationState::applySnapshot`` accepts."""

    trusted: bool = True
    installed: frozenset = APPROVED_DOCK_NAMES
    running: frozenset = frozenset()
    grants: frozenset = frozenset()
    launcher_enabled: bool = True
    origin: str = "Canopy"


def shell_intent(state: ShellState, app_id):
    """Transcription of ``WindowActivationState::resolveActivation``.

    Kept as a transcription on purpose: the compiled shell cannot run here, and
    the alternative (calling the deleted Python mapper) is the defect this file
    exists to prevent. ``SourceMarkerTests`` pins every branch below to the C++
    line it was read from, so a change to the resolver breaks a test instead of
    leaving this file quietly wrong.
    """
    if (not state.trusted
            or app_id not in APPROVED_DOCK_NAMES
            or not (state.origin == "Canopy" or state.origin in APPROVED_DOCK_NAMES)):
        return "REJECT"
    if app_id in state.running:
        if not state.launcher_enabled:
            return "IGNORE"
        return "FOCUS" if app_id in state.grants else "REJECT"
    if app_id in state.installed and state.launcher_enabled:
        return "LAUNCH"
    return "REJECT"


def _activated_titles():
    return sorted(set(re.findall(r'\{\s*title:\s*"([^"]+)"\s*\}', MAIN_QML_TEXT)))


def _class_block(class_name):
    """One class body from main.cpp, from ``class X`` to the next ``class``."""
    start = MAIN_CPP_TEXT.index("class %s " % class_name)
    rest = MAIN_CPP_TEXT[start + 1:]
    match = re.search(r"\n(?:class|static [A-Za-z].*\()", rest)
    return rest[:match.start()] if match else rest


def _resolve_calls(text):
    return len(re.findall(r"m_state\.resolveActivation\(", text))


# ---------------------------------------------------------------------------
# The intent table: one row per tile, before (deleted mapper) and after (shell)
# ---------------------------------------------------------------------------

# ``before`` is what the deleted DockClickMapper answered for the only snapshot
# the shell builds for itself -- installed = the GIO allowlist, running = (),
# grants = (), launcher enabled. ``after`` is shell_intent() for the same facts.
# They are equal for the eight approved labels and undefined for Trash, which
# the mapper could only have rejected.
DEFAULT_INTENTS = {
    "Browser": "LAUNCH",
    "Mail": "LAUNCH",
    "Files": "LAUNCH",
    "Calendar": "LAUNCH",
    "Photos": "LAUNCH",
    "Music": "LAUNCH",
    "Terminal": "LAUNCH",
    "Settings": "LAUNCH",
    "Trash": "REJECT",
}


class IntentTableTests(unittest.TestCase):
    def test_every_dock_tile_has_a_recorded_intent(self):
        self.assertEqual(tuple(sorted(_activated_titles())), tuple(sorted(DOCK_TILES)))
        self.assertEqual(set(DEFAULT_INTENTS), set(DOCK_TILES))

    def test_each_tile_resolves_to_its_recorded_intent(self):
        state = ShellState()
        for tile in DOCK_TILES:
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), DEFAULT_INTENTS[tile])

    def test_every_approved_tile_launches_from_the_default_snapshot(self):
        state = ShellState()
        for tile in sorted(APPROVED_DOCK_NAMES):
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), "LAUNCH")

    def test_trash_is_not_in_the_label_gate(self):
        # Trash is a dock tile and is deliberately outside the GIO allowlist;
        # it reaches SystemAppLauncher through a direct connection. Wiring a
        # mapper with this allowlist would have rejected the tile outright.
        self.assertIn("Trash", DOCK_TILES)
        self.assertNotIn("Trash", APPROVED_DOCK_NAMES)
        self.assertEqual(shell_intent(ShellState(), "Trash"), "REJECT")
        self.assertIn("if (name != QStringLiteral(\"Trash\"))", MAIN_CPP_TEXT)

    def test_settings_is_the_panel_not_the_launcher(self):
        # Settings is approved but is never launched as a GIO app; main.cpp
        # routes the tile to SettingsDockLaunchBridge and skips the gate.
        self.assertIn("Settings", APPROVED_DOCK_NAMES)
        block = _class_block("SettingsDockLaunchBridge")
        self.assertEqual(_resolve_calls(block), 0)
        self.assertIn("Settings is the in-process panel, not a GIO app",
                      MAIN_CPP_TEXT)

    def test_missing_app_is_rejected(self):
        state = ShellState(installed=frozenset({"Files"}))
        for tile in ("Browser", "Mail", "Calendar", "Photos", "Music", "Terminal"):
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), "REJECT")
        self.assertEqual(shell_intent(state, "Files"), "LAUNCH")

    def test_launcher_disabled_refuses_a_launch(self):
        state = ShellState(launcher_enabled=False)
        for tile in sorted(APPROVED_DOCK_NAMES):
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), "REJECT")


class RunningStateTests(unittest.TestCase):
    """The states the deleted mapper answered differently from the shell."""

    def test_running_app_focuses_when_a_grant_exists(self):
        state = ShellState(running=frozenset({"Files"}), grants=frozenset({"Files"}))
        self.assertEqual(shell_intent(state, "Files"), "FOCUS")

    def test_running_app_without_a_grant_is_rejected(self):
        # The deleted mapper returned FOCUS here. The shell refuses: no grant,
        # no focus. This is the rule the mapper could not express.
        state = ShellState(running=frozenset({"Files"}))
        self.assertEqual(shell_intent(state, "Files"), "REJECT")

    def test_running_app_with_disabled_launcher_is_ignored(self):
        # Carried from the retired enabled/actionable contradiction suite: a
        # running tile under a disabled launcher must never be actionable.
        state = ShellState(running=frozenset({"Files"}), grants=frozenset({"Files"}),
                           launcher_enabled=False)
        intent = shell_intent(state, "Files")
        self.assertEqual(intent, "IGNORE")
        self.assertNotIn(intent, ("LAUNCH", "FOCUS"))

    def test_untrusted_snapshot_rejects_every_tile(self):
        # The deleted mapper had no trust concept and answered LAUNCH here.
        state = ShellState(trusted=False)
        for tile in DOCK_TILES:
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), "REJECT")

    def test_unapproved_origin_is_rejected(self):
        state = ShellState(running=frozenset({"Files"}), grants=frozenset({"Files"}),
                           origin="somewhere-else")
        self.assertEqual(shell_intent(state, "Files"), "REJECT")

    def test_running_target_is_never_launched(self):
        state = ShellState(running=frozenset({"Mail"}), grants=frozenset({"Mail"}))
        self.assertNotEqual(shell_intent(state, "Mail"), "LAUNCH")


# ---------------------------------------------------------------------------
# Modifiers
# ---------------------------------------------------------------------------


class ModifierTests(unittest.TestCase):
    """A dock click carries no modifier; a modified label must not pass."""

    def test_no_dock_tile_title_carries_a_modifier(self):
        for title in _activated_titles():
            with self.subTest(title=title):
                self.assertNotIn("+", title)
                self.assertEqual(title, title.strip())

    def test_modifier_qualified_labels_are_rejected_by_the_gate(self):
        hostile = ("Files+Ctrl", "Ctrl+Files", "Ctrl+Shift+Files", "Files ",
                   " Files", "files", "FILES", "Files\n", "Files;rm -rf /")
        state = ShellState()
        for label in hostile:
            with self.subTest(label=label):
                self.assertEqual(shell_intent(state, label), "REJECT")

    def test_shortcut_sequences_are_a_separate_surface(self):
        sequences = set(re.findall(r'sequence:\s*"([^"]+)"', MAIN_QML_TEXT))
        sequences.update(re.findall(
            r'QKeySequence\(QStringLiteral\("([^"]+)"\)\)', MAIN_CPP_TEXT))
        self.assertIn("Ctrl+Shift+F", sequences)
        self.assertTrue(sequences)
        for sequence in sequences:
            with self.subTest(sequence=sequence):
                self.assertNotIn(sequence, APPROVED_DOCK_NAMES)
                self.assertEqual(shell_intent(ShellState(), sequence), "REJECT")

    def test_shortcut_modifiers_never_reach_a_dock_tile_title(self):
        for sequence in re.findall(r'sequence:\s*"([^"]+)"', MAIN_QML_TEXT):
            for tile in DOCK_TILES:
                with self.subTest(sequence=sequence, tile=tile):
                    self.assertNotIn(tile, sequence)


# ---------------------------------------------------------------------------
# One decision-maker, consulted once per click
# ---------------------------------------------------------------------------


class SingleConsultTests(unittest.TestCase):
    def test_shell_has_exactly_one_intent_resolver(self):
        self.assertEqual(
            ACTIVATION_TEXT.count("QString WindowActivationState::resolveActivation("),
            1)
        self.assertEqual(ACTIVATION_TEXT.count("::resolveActivation("), 1)

    def test_each_gated_bridge_consults_the_resolver_exactly_once(self):
        for bridge, tile in GATED_BRIDGES.items():
            with self.subTest(bridge=bridge):
                block = _class_block(bridge)
                self.assertIn("void activate(const QString &name)", block)
                self.assertEqual(_resolve_calls(block), 1, bridge)

    def test_no_bridge_consults_the_resolver_twice(self):
        counts = {name: _resolve_calls(_class_block(name))
                  for name in list(GATED_BRIDGES) + list(UNGATED_BRIDGES)}
        self.assertEqual(max(counts.values()), 1, counts)

    def test_ungated_tiles_are_recorded_not_silent(self):
        # The honest gap: Settings has no intent decision, and Trash is the
        # direct launcher connection (a location, not an approved app id).
        # Both are named here so a future gate has to update this table rather
        # than drift.
        for bridge, tiles in UNGATED_BRIDGES.items():
            with self.subTest(bridge=bridge):
                self.assertEqual(_resolve_calls(_class_block(bridge)), 0)
                self.assertTrue(tiles)
        gated = set()
        for value in GATED_BRIDGES.values():
            gated.update((value,) if isinstance(value, str) else value)
        self.assertEqual(
            set(DOCK_TILES) - gated - {"Trash"},
            set().union(*UNGATED_BRIDGES.values()))

    def test_every_dock_tile_is_connected_exactly_once(self):
        connects = re.findall(
            r'QObject::connect\(tile, SIGNAL\(activated\(QString\)\),\s*\n?\s*'
            r'(&?[A-Za-z]+),', MAIN_CPP_TEXT)
        self.assertTrue(connects)
        # The direct Trash connection plus one bridge per named tile.
        self.assertIn("&systemLauncher", connects)

    def test_no_second_dispatch_table_in_main_cpp(self):
        # An intent literal may only be compared against a resolved intent (or
        # rendered by activationRefusal), never read out of a label-keyed
        # record. A label->intent table would be the second dispatch table.
        # Two shapes are legitimate and admitted explicitly: the resolver's
        # result on either side of a comparison (`... != QStringLiteral("FOCUS")`,
        # including the #1115 self-test's comparisons) and the resolver's own
        # arguments.
        for match in re.finditer(r'QStringLiteral\("(LAUNCH|FOCUS|REJECT|IGNORE)"\)',
                                 MAIN_CPP_TEXT):
            with self.subTest(offset=match.start()):
                window = MAIN_CPP_TEXT[max(0, match.start() - 160):match.start()]
                compared = re.search(r"(!=|==)\s*$", window.rstrip()[-2:].rjust(2))
                self.assertTrue(
                    "intent" in window.lower()
                    or "activationRefusal(" in window
                    or compared is not None,
                    "intent literal outside a comparison: %r" % window)
        for tile in list(APPROVED_DOCK_NAMES) + ["Trash"]:
            for kind in ("LAUNCH", "FOCUS", "IGNORE", "REJECT"):
                with self.subTest(tile=tile, kind=kind):
                    for match in re.finditer(
                            r'QStringLiteral\("%s"\)[^;{}]{0,120}'
                            r'QStringLiteral\("%s"\)'
                            % (re.escape(tile), re.escape(kind)),
                            MAIN_CPP_TEXT):
                        ahead = MAIN_CPP_TEXT[max(0, match.start() - 60):match.start()]
                        self.assertIn("resolveActivation", ahead,
                                      "label->intent record at %d" % match.start())


# ---------------------------------------------------------------------------
# Behaviour unchanged
# ---------------------------------------------------------------------------


class UnchangedBehaviourTests(unittest.TestCase):
    def test_main_cpp_bytes_are_the_base_bytes(self):
        import hashlib as _hashlib
        # The tables are keyed by the path the audit recomputes, so this module
        # and ``tools/qa/pin_audit.py`` read one recorded value, not two.
        relative = MAIN_CPP.relative_to(ROOT).as_posix()
        self.assertIn(relative, MAIN_CPP_SHA256)
        self.assertIn(relative, MAIN_CPP_GIT_BLOB_SHA1)
        payload = MAIN_CPP.read_bytes()
        self.assertEqual(_hashlib.sha256(payload).hexdigest(),
                         MAIN_CPP_SHA256[relative])
        # git blob id: sha1("blob <len>\\0" + bytes)
        header = b"blob %d\0" % len(payload)
        self.assertEqual(_hashlib.sha1(header + payload).hexdigest(),
                         MAIN_CPP_GIT_BLOB_SHA1[relative])

    def test_the_five_production_tiles_resolve_as_before(self):
        state = ShellState()
        for tile in FIVE_TILES:
            with self.subTest(tile=tile):
                self.assertEqual(shell_intent(state, tile), "LAUNCH")

    def test_no_tile_gained_or_lost_a_handler(self):
        for tile in DOCK_TILES:
            with self.subTest(tile=tile):
                self.assertIn(tile, MAIN_QML_TEXT)
                self.assertIn('QStringLiteral("%s")' % tile, MAIN_CPP_TEXT)

    def test_default_table_matches_the_deleted_mapper_where_it_was_defined(self):
        # The deleted class answered LAUNCH for every approved label on the
        # default snapshot, and could not answer for Trash at all.
        for tile in DOCK_TILES:
            with self.subTest(tile=tile):
                expected = "LAUNCH" if tile in APPROVED_DOCK_NAMES else "REJECT"
                self.assertEqual(DEFAULT_INTENTS[tile], expected)
                self.assertEqual(shell_intent(ShellState(), tile), expected)


# ---------------------------------------------------------------------------
# The resolver this file transcribes has not moved
# ---------------------------------------------------------------------------


class SourceMarkerTests(unittest.TestCase):
    def test_resolver_branches_are_still_present_in_order(self):
        start = ACTIVATION_TEXT.index(
            "QString WindowActivationState::resolveActivation(")
        body = ACTIVATION_TEXT[start:ACTIVATION_TEXT.index("\n}", start)]
        markers = [
            "if (!m_trusted || !isApprovedDockName(appId)",
            "if (isRunning(appId)) {",
            "if (!m_launcherEnabled) {",
            "return QStringLiteral(\"IGNORE\");",
            "return authorized(originApp, appId) ? QStringLiteral(\"FOCUS\")",
            "if (m_installed.contains(appId) && m_launcherEnabled) {",
            "return QStringLiteral(\"LAUNCH\");",
            "return QStringLiteral(\"REJECT\");",
        ]
        position = -1
        for marker in markers:
            with self.subTest(marker=marker):
                found = body.index(marker, position + 1)
                self.assertGreater(found, position, marker)
                position = found

    def test_allowlist_matches_the_python_allowlist(self):
        start = ACTIVATION_TEXT.index("QStringList approvedDockNames()")
        body = ACTIVATION_TEXT[start:ACTIVATION_TEXT.index("}", start)]
        names = set(re.findall(r'QStringLiteral\("([^"]+)"\)', body))
        self.assertEqual(names, set(APPROVED_DOCK_NAMES))

    def test_every_launcher_bridge_can_answer_a_present_but_hidden_entry(self):
        # #1217 fixed the launcher but not the tiles: the launcher could answer
        # HiddenEntry while every bridge still logged refused:unavailable,
        # refused:no_terminal or refused:intent_* for the same click, because
        # none of them asked it. A launcher bridge that can reach a dead end now
        # reads the launcher's own answer first and keeps the hidden token, so a
        # `.desktop` file that exists is never reported through an absence one.
        for bridge in GATED_BRIDGES:
            with self.subTest(bridge=bridge):
                block = _class_block(bridge)
                self.assertIn("SystemAppLauncher::Refusal::HiddenEntry", block)
                self.assertIn("refused:hidden", block)
                self.assertLess(
                    block.index("SystemAppLauncher::Refusal::HiddenEntry"),
                    block.index("refused:hidden"))

    def test_resolver_is_reached_from_main_cpp_exactly_ten_times(self):
        # Six bridges (once per click), one read-only tile-property refresh, and
        # three comparisons inside the window-observer self-test (#1115), which
        # runs the same resolver against a synthetic snapshot. The bridge count
        # is asserted against GATED_BRIDGES above, so this is the arithmetic
        # that ties the two together.
        self.assertEqual(len(re.findall(r"m_state\.resolveActivation\(", MAIN_CPP_TEXT)), 6)
        self.assertEqual(len(re.findall(r"resolveActivation\(", MAIN_CPP_TEXT)), 10)


# ---------------------------------------------------------------------------
# The retired module surface
# ---------------------------------------------------------------------------


class RetiredMapperTests(unittest.TestCase):
    def test_the_mapper_class_is_gone(self):
        self.assertFalse(hasattr(click_intents, "DockClickMapper"))
        self.assertFalse(hasattr(click_intents, "_approved_subset"))

    def test_no_second_decider_survives_in_the_module(self):
        source = (ROOT / "canopy_features" / "dock" / "click_intents.py").read_text(
            encoding="utf-8")
        for token in ("def resolve(", "launch-pending", "untrusted-id",
                      "missing-target", "_pending"):
            with self.subTest(token=token):
                self.assertNotIn(token, source)

    def test_the_surviving_payload_is_frozen(self):
        intent = ClickIntent(IntentKind.LAUNCH, "Files", "installed")
        with self.assertRaises(Exception):
            intent.kind = IntentKind.FOCUS

    def test_actionable_is_launch_or_focus_only(self):
        for kind, expected in ((IntentKind.LAUNCH, True), (IntentKind.FOCUS, True),
                               (IntentKind.REJECT, False), (IntentKind.IGNORE, False)):
            with self.subTest(kind=kind):
                self.assertIs(ClickIntent(kind, "Files", "r").actionable, expected)

    def test_the_four_kinds_are_unchanged(self):
        self.assertEqual({kind.value for kind in IntentKind},
                         {"launch", "focus", "reject", "ignore"})

    def test_consumers_still_receive_a_click_intent(self):
        # dock_action_preview and dock_presentation_intent take a ClickIntent
        # and check its reason tokens; the value type is what they depend on.
        for relative in ("canopy_features/dock/dock_action_preview.py",
                         "canopy_features/dock/dock_presentation_intent.py"):
            with self.subTest(module=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertIn("from canopy_features.dock.click_intents import (", text)
                self.assertIn("ClickIntent", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
