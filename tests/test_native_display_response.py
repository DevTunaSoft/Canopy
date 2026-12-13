"""CI-visible mirror of the additive #758 KWin/KScreen successor seam.

SYNTHETIC decision logic only. The merged ``DisplayEvent.changes`` contract is
imported, never duplicated. No Qt import, no compositor, no monitor, no socket,
no polling, no timer, no thread, no compiled consumer and no native-runtime
claim is made here.
"""
import hashlib
import unittest
from pathlib import Path

from canopy_features.dock import display_geometry_contract, display_change_response
from canopy_features.dock.display_change_response import (
    DisplayChangeResponse, DisplayEvent, MAX_CHANGES,
)
from canopy_features.dock.native_display_geometry_mirror import (
    APPROVED, APPROVED_DOCK_GEOMETRY, GeometryContractError,
    assert_approved, geometry_status, merged_dock_bounds_ok,
    parse_theme_geometry,
)
from canopy_features.dock.native_display_response import (
    ALLOWED_SOURCES, NativeDisplayResponse,
)

ROOT = Path(__file__).resolve().parents[1]
# Old (HEAD launch line): the launch detail reports launch_window=pending
# with its 2000 ms bound (or unattributable for a token-less app) instead of
# claiming not_found; superseded by trunk's found/late/not_found vocabulary.
# The 2026-12-11 carry keeps trunk's MERGED_SHA256 table; pin_refresh
# recomputes the digest from the merged bytes in its own commit.
MERGED_SHA256 = {
    "canopy_features/dock/display_change_response.py":
        "99f8dcd2f8ea25cf829dd153fdbce02fe9e611960c42c13ad86d479b4f297856",
    "canopy_features/dock/display_geometry_contract.py":
        "1114a532f7b2173d7482ab7e3b8adf8f815ea8980fb84cae5d3fcc9c749016b2",
    "canopy_features/dock/display_scaling_contract.py":
        "a1b67e2865142b009f760a1243f3d4d1306f10a3d98fa5fa255e0a981ef6010f",
    "canopy_features/quick_controls/native_display_contract.py":
        "921ab64eaea12920d517948985328ccf8ec39e358b7d70b4e00f11c2b0f81f6e",
    # Pin refreshed by tools/qa/pin_refresh.py: Browser dock tile: the adapter
    # now probes canLaunch before claiming an intent rejection and the Browser
    # allowlist names the Ubuntu snap ids.
    # Pin refreshed by tools/qa/pin_refresh.py: the observer publishes a
    # snapshot the state component accepts and the raise is pager-sourced;
    # main.cpp merged with #1141 (browser dock intent)
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp merged with
    # integration 1398c442 (owner-icon bounded read); the accepted-snapshot
    # and pager-sourced raise changes are unchanged
    # Pin refreshed by tools/qa/pin_refresh.py: Merge of the row-semantics
    # trunk with the reader-naming change: main.cpp resolves the probe program
    # through one helper, QuickControlsOverlay.qml names the reader that
    # answered beside the trunk's row badge; no geometry, colour, font, QML
    # art or approved-art bytes change.
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk 1187b995 (status-schema gate) into the #1110 lazy-panel merge;
    # digest recomputed from the merged main.cpp
    # Pin refreshed by tools/qa/pin_refresh.py: #1110 on the #1080+#1067+#1145
    # chain at trunk d329855d: main.cpp carries #1104's bounded probe child
    # plus the settings-target producer, and SettingsPanel gains the
    # resolver-target route with ADR-0007's retired signal removed; no
    # geometry, colour, font, elision, display-response or approved-art bytes
    # changed
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # #1154: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Pin refreshed by tools/qa/pin_refresh.py: merged both sides.  This branch
    # adds the reader's schema gate (main.cpp still parses the status document
    # but gates it on its schema version, and its refusal tokens repaint
    # QuickControlsOverlay.qml); trunk adds the Mail/Photos dock refusals (the
    # launcher allowlist names the Thunderbird snap id and Gwenview, and every
    # app bridge answers through one refusal sentence composed from the
    # launcher's own Refusal enum).  Both changes are in the merged main.cpp, so
    # the digest below is the merged bytes, not either side's.
    # Pin refreshed by tools/qa/pin_refresh.py: unstick merge of trunk
    # 3c6317e5 into #1154: the reader's schema gate and trunk's Mail/Photos
    # refusals both live in main.cpp, so the pin is the sha256 of the merged
    # bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Mail and Photos dock refusals:
    # the launcher allowlist names the Thunderbird snap id and Gwenview, and
    # every app bridge answers through one refusal sentence composed from the
    # launcher's own Refusal enum. No display-response, geometry, QML or
    # approved-art bytes changed.
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk dbae33e4 into the refusal-truth branch: digest recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk ce214502 into #1110: #1110's published target plus #1164's lazy
    # host panels and #1165's self-test row verifiers all edit main.cpp
    # #1110: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # fold #1110 + #1145 onto integration/canopy-plasma6-20261127 at 3c6317e5:
    # main.cpp carries the settings-target producer, the dock intent rewrite
    # and trunk's probe child; neither side's digest describes the merged
    # bytes
    # trunk 4993b453 into the lazy-panel branch: digest recomputed from the
    # merged main.cpp
    # #1164: digest recomputed from the merged bytes of
    # #1162: digest recomputed from the merged bytes of
    # trunk c62f3b49 into the self-test row branch: digest recomputed from the
    # #1165: digest recomputed from the merged bytes of
    # Pin refreshed by tools/qa/pin_refresh.py: fix(classic): the host row
    # self-tests derive their verdict from the row's own fact, so main.cpp
    # gains the two verifiers and the self-test-only fault hook
    # Pin refreshed by tools/qa/pin_refresh.py: unstick merge of trunk
    # 3c6317e5 into #1162: LauncherOverlay.qml and main.cpp carry both this
    # PR's startup clock and trunk's edits, so both pins are the bytes of the
    # merged files (the QML change is a function plus a call-site move — no
    # colour, font, geometry or text moved)
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp builds the two hidden
    # host panels on first open instead of before app.exec(); the file hash
    # pin moves with that approved startup change
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp comment states the
    # measured 25 ms median instead of the loaded-host 19+21 ms figures;
    # behaviour and bytes of the lazy build path are unchanged
    # Pin refreshed by tools/qa/pin_refresh.py: The Files preview relay now
    # reports the observed opened/closed state, so the merged main.cpp bytes
    # moved; no display-response, QML or dock byte changed.
    # trunk 1187b995 (status-schema gate) into the #1110 lazy-panel merge;
    # digest recomputed from the merged main.cpp
    # land #1110: digest recomputed from the merged bytes of
    # #1154: digest recomputed from the merged bytes of
    # land #1154: digest recomputed from the merged bytes of
    # land #1161: digest recomputed from the merged bytes of
    # land #1164: digest recomputed from the merged bytes of
    # land #1162: digest recomputed from the merged bytes of
    # Pin refreshed by tools/qa/pin_refresh.py: host panels built before the
    # approved-art self-test verifies them
    # land #1165: digest recomputed from the merged bytes of
    # merge of trunk c62f3b49 into the self-test row branch: digest recomputed
    # from the merged main.cpp
    # merge of trunk 4993b453 into the lazy-panel branch: digest recomputed
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk 4993b453 into
    # the lazy-panel branch
    # merge of trunk ce214502 into #1110: #1110's published target plus
    # #1164's lazy host panels and #1165's self-test row verifiers all edit
    # main.cpp
    # #1168: digest recomputed from the merged bytes of
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp comment now names
    # host_status_provider.py as the operstate reader; no code, geometry or
    # text changed
    # land #1168: digest recomputed from the merged bytes of
    # merge of trunk 1187b995 (status-schema gate) into the #1110 lazy-panel
    # merge; digest recomputed from the merged main.cpp
    # Pin refreshed by tools/qa/pin_refresh.py: Settings target is an initial
    # property of the panel document: no opener writes it, so Ctrl+Alt+S can
    # no longer open a target-less panel; no visual, geometry or font bytes
    # change
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: the launch line reports
    # launch_window=pending with its 2000 ms bound instead of claiming
    # launch_window=not_found; no QML,
    # geometry, colour, artwork or launcher bytes change
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry adds one
    # arm and one sentence: the four surfaces that render the token
    # (LauncherOverlay, PreviewWindow, SettingsPanel, QuickControlsOverlay)
    # and main.cpp's machine-fact guards changed, so their pinned digests move
    # with them.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp merged: #1193 renamed
    # the launch-window outcomes while this branch added the host-panel
    # warmer; digests recomputed against the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gained the Trash
    # location context property and its compiled click fixture;
    # PreviewWindow.qml gained the row's status line and heading binding. No
    # other measured input moved.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gained the five
    # per-step keyboard markers on top of the integration head
    # Pin refreshed by tools/qa/pin_refresh.py: the launch window now
    # resolves: main.cpp gains the derived observation bound, the
    # found/late/not_found vocabulary and the observer-cadence watcher instead
    # of a permanent pending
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
    # per-step keyboard markers on top of the integration head: the launcher
    # search-field, first-tile grid, dismissal, reopen and dock Browser-focus
    # markers now emit at the state each keyboard step asserts
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed
    # from the merged bytes
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk a6e2e1d6 into the offscreen overlay/menu contract branch: main.cpp
    # gains #1005's session-row reason field beside the source field and
    # refuses tty, and both merged bytes carry the lazy-panel overlay fix; no
    # display-response, dock geometry, QML or approved-art byte changed
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk 85e51734 into
    # the offscreen overlay/menu contract branch adds two self-test dispatch
    # blocks and their helpers to main.cpp; no display-response, dock
    # geometry, QML or approved-art byte changed
    # Pin refreshed by tools/qa/pin_refresh.py: Rebase of #1005 onto 85e51734:
    # main.cpp gains the session-row reason field beside the trunk's source
    # field and refuses tty as a desktop session type; no display-response,
    # geometry, QML or approved-art byte changed.
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge
    # origin/integration/canopy-plasma6-20261127 (6397b5ce) into
    # fix/938-deepen-20261207; the merged main.cpp carries #872's overlay/menu
    # bytes beside the power-status block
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
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk a6e2e1d6 into the offscreen overlay/menu contract branch:
    # main.cpp gains #1005's session-row reason field beside the source field
    # and refuses tty, and both merged bytes carry the lazy-panel overlay fix;
    # no display-response, dock geometry, QML or approved-art byte changed
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge origin/integration/canopy-plasma6-20261127 (6397b5ce) into
    # fix/938-deepen-20261207; the merged main.cpp carries #872's overlay/menu
    # bytes beside the power-status block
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
    # Pin refreshed by tools/qa/pin_refresh.py: a quick-control row's Open
    # Settings now resolves and launches the row's own page through the argv
    # entry, so main.cpp and QuickControlsOverlay.qml gained the resolver slot
    # and the routing; no pixel, geometry, colour or font moved below the
    # panels' visual boundaries
    # Pin refreshed by tools/qa/pin_refresh.py: the quick-controls Open
    # Settings button now routes through the resolved settings target instead
    # of the desktop-entry list, so the overlay and main.cpp pins moved and
    # nothing below the opened row changed
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp installs one
    # EnterActivation filter after the window is up, so Enter activates a
    # focused Classic control as Space does (audit finding 1); no visual or
    # layout input moved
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
    # Pin refreshed by tools/qa/pin_refresh.py: Carry T-CARRY1137: main.cpp
    # carries trunk window layer plus launch-observation gate; digests
    # recomputed from merged bytes
    "prototype/classic/main.cpp":
        # Pin refreshed for the host row self-test fix: both fixtures now derive
        # their verdict from the fact a row reports (a shared fact-derived
        # verifier per panel, a self-test-only fault hook, and a negative
        # control) instead of comparing against a sentence or a census one
        # revision happened to have. No display-response path, resource or
        # approved-visual byte is touched; the edit is confined to the
        # --self-test-* handlers and the helpers they call.
        # Old pin: 593ffd72e4c6ecce4f872951042493dbd0137d0ed6b56ce105233d6b7a672ba7
        # Pin refreshed for disjoint Files backend wiring: one context property
        # is registered next to canopySystemLauncher. No display-response or
        # geometry behavior changed.
        # CLI validation guard added in a disjoint nonvisual change; no
        # display-response, QML or approved-art behavior changed.
        # Test-only pin sync for the disjoint native host-event wiring: main.cpp
        # gains an opt-in include/object/flags; no display, QML or art bytes
        # changed in this PR.
        # Single-instance guard (#825): main.cpp declares the lock before the
        # QML engine; no display, QML, dock geometry or art bytes changed.
        # Settings/Terminal reachability (D3/D4): the action gains a
        # window-scoped dispatcher, the dock Settings intent opens the local
        # panel, and the Terminal intent goes to TerminalBackend. No display,
        # geometry, QML or approved-art byte changed and no new window is
        # created, so the display-response behavior is untouched.
        # Single overlay order: stacking z and the injected focus rank both
        # come from classicOverlayOrder() in main.cpp. No display-response,
        # geometry, QML art or approved-dock byte changed.
        # Refreshed by the integrator for one context property, registered
        # after canopyNotificationSource and before the launcher catalog, so
        # the dock reads an explicitly absent badge view rather than nothing.
        # Dock focus actuation: the FOCUS intent now reaches a foreign-window
        # raiser and the dock bridges take one extra pointer. No display
        # response, geometry, QML or approved-art byte changed.
        # Old pin: d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0
        # Refreshed for the notification panel model: main.cpp registers
        # canopyNotificationPanelModel on the engine root context before
        # Main.qml is loaded, next to the existing source property. This is a
        # disjoint wiring change; no display-response, geometry, QML art or
        # approved-dock byte changed.
        # Old pin: d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0
        # Old pin: 9b1bce7bf4c382118b43066a3d4e14abdb4531c7fa7213b3a37a1ee2e20b2d17
        # Quick-controls pointer affordance: main.cpp gains one QPointer-backed
        # bridge object registered as the canopyQuickControls context property
        # and the Ctrl+Alt+Q shortcut is routed through it. The overlay still
        # opens through its own openControls()/toggleControls(); no
        # display-response, geometry, QML art or approved-dock byte changed.
        # Old pin: d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0
        # Refreshed again for the dock-tile actions merge: main.cpp gains the
        # per-tile host adapters, the queue-and-token dock refusal card, one
        # refusal surface for every tile and the disclosure-queue fixture. No
        # display-response, geometry, QML art or approved-dock byte changed.
        # Old pin: bbb802784b543797d7cf876cdb3491aa96f9ca15ac9ee9485a203ce50c297440
        # Files-dock fixture: the click must flip the window and a closing flip
        # must be followed by an opening one, because the Files window is the
        # desktop's own window and may already be visible when the fixture
        # starts. No display-response, geometry, QML art or dock byte changed.
        # Old pin: 772493e44162bfb351fa7ffa9df2f4289ce45db3790547e5fdf494a365144a6c
        # Then e48c2bae, for the Files toggle fixture. Now the Browser catalogue
        # fallback is gone: a missing browser is a refusal on the dock card, not
        # a substituted destination, because refusals gained a surface. No
        # display-response, geometry, QML art or dock byte changed.
        # Old pin: e48c2baeadd908c3abd84c0e167740aa601c13529c704c9749091db5b6c5c470
        # Merged with the dock-tile-actions trunk: the notification panel model
        # registration (#1122) and the dock refusal surface (#1114) are now in
        # the same main.cpp. No display-response, geometry, QML art or
        # approved-dock byte changed by either half.
        # Old pin: dfbcf5040823d5601887686557f9546e3b4129b68bb5efc75f0dacbf4b02aa87
        # Merged with the dock-tile-actions trunk; the focus input and the
        # refusal card are now in the same main.cpp. No display-response,
        # geometry, QML art or approved-dock byte changed.
        # Ported the FOCUS outcome onto that merged surface: reportDockFocus()
        # raises the tile's own live window and logs `focused` through
        # logDockActivated(), refusals go to DockDisclosure, and the two ungated
        # app adapters now test liveness before launching. No display-response,
        # geometry, QML art or approved-dock byte changed.
        # Old pin: 9abcf4dc45b1b5bda4b141d5444a7070e042e6e884e960c50a87164618718da5
                # Merged with the power-vocabulary branch: this file now carries the
        # focus outcome AND the four-state power probe, and the pin is the
        # sha256 of the merged prototype/classic/main.cpp.
        # Old pin: 0e792fa299a2ec76ab3d63b9978968d0796fea927e62b93bf3c595942218c330
        # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge
        # of trunk 1187b995 (status-schema gate) into the #1110 lazy-panel
        # merge; digest recomputed from the merged main.cpp
        # #1038: readBoundedOwnerIcon replaces both pre-read st_size refusals
        # with one bounded read, and absent / unsafe / too-large get three
        # distinct sentences. Refusal path only; no display, geometry, QML or
        # approved-art bytes changed.
        # Merged with the browser-dock-intent trunk (#1141): the Browser
        # catalogue gained the snap desktop ids in SystemAppLauncher.cpp, so
        # main.cpp carries the #1038 refusal split and that trunk's main.cpp
        # unchanged elsewhere. No display, geometry, QML or approved-art bytes
        # changed by either half.
        # Old pin: 49bcf4bf46ed78a6d021d888848515e96992f60160278ead3789e4a4220812b9
        # Settings argv entry: main.cpp gains one allowlisted launch entry
        # (SettingsTargetLaunch), its pure guard and its context property. No
        # display-response, geometry, QML art or approved-dock byte changed.
        # Old pin: d1b3f461dbf494f83511e75b1fbb8c30bfef24f4958db1674ee4b0dbc2a49aa0
        # Settings target producer: main.cpp gains the resolver table, its
        # QVariantMap adapter and the canopySettingsTarget context property,
        # registered before engine.load() and before the panel is created. No
        # Old pin: 18637489a81d1623525389849913439e382b03b035e8a4ac5c02f2423c3d8753
        # Merged with the settings-target chain (#1063/#1098/#1110): main.cpp
        # now also carries the settings-target producer (the DOMAIN_TARGETS
        # mirror, its QVariantMap adapter and the canopySettingsTarget context
        # property registered before engine.load()). No display-response,
        # geometry, QML art or approved-dock byte changed by either half.
        # Old pin: a49ff5e5cef7ad710d8ead8ff9d1e20ab5c9eb2e955fe022de36e703eefff958
        # Merged again with trunk b3963d43 (#1115 window observer, #1135
        # subprocess timeouts, #1012 quick-controls rows). main.cpp carries
        # both halves; the pin is the sha256 of the merged file.
        # Old pin (settings branch): 3be44b4aa0a308e9c9c7562b7a69de75e028bc224dc896da5e00714f86ea6c9f
        # Old pin (trunk): 56d09245ad3bdcd2d63614f590b0531a6d94aa7d001ef73cab8fcf49fc55dd11
        # Trunk added #1104's one bounded `canopy-status probe` child after
        # this branch's base, so the merged main.cpp is neither side's
        # bytes: the probe child, the settings-target producer and the
        # #1038 refusal split all coexist. No display-response, geometry,
        # QML art or approved-dock byte changed by any half.
        # Old pin (branch head ac33a6f3): ff92187cf337666c756af6766cfa7b50801a92d60255ddab3f61509859c27490
        # Old pin (trunk 3c6317e5): 593ffd72e4c6ecce4f872951042493dbd0137d0ed6b56ce105233d6b7a672ba7
        # Old pin (HEAD): eced0f4aeb9331b2a7a9144a995c81f9b15cd21e9592edaa31b746206993af6d
        # Old pin (HEAD): 458390d55f228480afa1064848004a21f07c7578c38f24d9ca1d9360ec8a6ae1
        # Old pin (0277e1fa): 3f226236977343f10c47bfe5a78969ea89b4b47c129506ea6ba5755e94139c75
        # Dead-code removal: a stale static forward declaration, an unread
        # network-fallback reader and three unreferenced accessors left the
        # file. No display-response, geometry, QML or approved-art byte moved.
        # Old pin: 593ffd72e4c6ecce4f872951042493dbd0137d0ed6b56ce105233d6b7a672ba7
        # Old pin (HEAD): c935ab889fd2d997377bd2b05906eeada4c8268383603a28ddd356ea2d0faee2
        # Old pin (origin/integration/canopy-plasma6-20261127): 3f226236977343f10c47bfe5a78969ea89b4b47c129506ea6ba5755e94139c75
        # Old pin (HEAD): 1c57c893a1614e808edc200939f87cd748c869ad81d2afffb46e861e93fd4559
        # Old pin (HEAD): 7c4befa684d15fbfbf7fd7bd1ea254a048113234800b57dd4aac0f5802641dd4
        # Old pin (d0decb8f): 9932a80ee29bacb994fe661e7ec4e7ec1d01b8bbdc3eed729879c11124e2cb7c
        # Old pin (HEAD): 87eff38e53b92394cdbc1ed6649408971751d885f2042dc3ef6700b1e5595051
        # Old pin (origin/integration/canopy-plasma6-20261127): 9932a80ee29bacb994fe661e7ec4e7ec1d01b8bbdc3eed729879c11124e2cb7c
        # Old pin (HEAD): df4429ae868d80ddb0c10d2de59eaaf5b82b81761656fe3c8456c9ccb7f468d2
        # Old pin (origin/integration/canopy-plasma6-20261127): a3299a247d31b32bc7c1a168cf1eaf7928c42a14a9f0539a7488e7ecf21191aa
        # Old pin (HEAD): cc2636a2c63004d6f2e3eb2674cd2aa975edf3ad6ac59b86b020b60bedd72623
        # Old pin (HEAD): c13b63ad09bf1c138a3356570130df508472003846a1a6f351ac8100021ebd80
        # Old pin (HEAD): 916eb0da52bfcadcb691191f77028d324b8e342456d69b8bb25bb069a49d0752
        # Old pin (origin/integration/canopy-plasma6-20261127): 768b06611c85bcfa4aa8829c62ec3354f93a1cdbf59e9e4e86c8d458c0d16f76
        # Old pin (HEAD): ae89b2c355d3895019ccb84eb91cae05a00d463d8ebf286cc50464b85e37daea
        # Old pin (origin/integration/canopy-plasma6-20261127): 9036dda9150e9df2bb9f1746b5abdcdce69e55dd0fde39f05348706a427f2214
        # Old pin (HEAD): 60687e8333a4183d0c4baa1efad98d67b2fd94cdd3f2eb009876d9eda90a51a7
        # Old pin (HEAD): b049f107cfa84bd06569cd663cfac40ecf8593dfce2cdb71573d80c55a882300
        # Old pin (origin/integration/canopy-plasma6-20261127): fd2889b976624478665a13b02b1753e1ac13c7273582b2d723ac7afed738fd0b
        # Old pin (HEAD): 57b24ca0fecfa2edd70afe620a42282a0c23140ee26a309dcb31bf6c7a39133c
        # Old pin (origin/integration/canopy-plasma6-20261127): bd212323bf35287465082a56f0b75efa18ec609c73f5e371d105b8a1b30d30b6
        # Merged bytes: settings-target one-path construction input over trunk
        # 3755eb49 (#1160 refusal text + card tests).
        # Old pin: 090110359cba7348576e4143a950465919ed86babaeda810c210fc78af717426
        # Old pin (HEAD): c15716b88beab11bc2f0bcfac00deb926fb27bf46fc0d7db93eaaf48b960503f
        # Old pin (origin/integration/canopy-plasma6-20261127): d1b85676576ca09741ec9e66686d685cd130c93c2b1aed91e7157e71c8d25e74
# Rebased 2026-12-09: dock accessible-name pass kept beside the window-token
# fix; digest recomputed from the merged bytes by tools/qa/pin_refresh.py.
# Old pin (dock accessible-name pass): 4d5c717f9d0aa426714d578add7fd0a17d5ad6f4106fac645549e2436d3bd6a9
        # Old pin (window-token fix): e644a4b5df699697c48283b0c5dcf2ecc2870e40a200da64ee80dcec45f6b3b2
        # The window-token fix adds derived WM_CLASS/executable tokens and an
        # Elisa window to the compiled observer fixture; the settings-target
        # one-path input from trunk 0f1827ca is already in these bytes.
        # Old pin (HEAD): 00303d1e9c1f1d6d868178266d1a549b428e7c335e3c4795fb9a54ee81f06269
        # Old pin (origin/integration/canopy-plasma6-20261127): 27a2a8696b400099c98aba1d92062059cac1b96bf1aa3cf873211d3707d3fdc0
        # Old pin (this branch): 5f707b42b85eef145f5c22a3384a7f604e5cc0f2a6173c6966881dbcd278e64e
        # Old pin (trunk a6e2e1d6): 3d396b7bd82e64b56a5272a5879aaea702fc35a9c3e1933c7cf5c504e6a0962b
        # Old pin (HEAD): 06688619899de0e09a0831862760e21447601c6c3ce77efc894ca09ed0a80717
        # Old pin (origin/integration/canopy-plasma6-20261127): e7129673d1c58718024299da5e19b3092befc157193a15751507c28245cafffa
        # Old pin (before the activation fold moved to canopy::dock::decide):
        # 0ee9fa1a23c96ae04ef1ff2b27e2981ef5218985cd0319441b6a3041c9eeb0d8
        # Old pin (before the launch refusal moved to canopy_launch_plan):
        # a95737e8c6aedb0ed868e1d8e435d7d345a2410d37db55e906f4a6705cfe54be
        # The launch-refusal decision left SystemAppLauncher.cpp for
        # rust/canopy-launch; main.cpp now asks the launcher for the sentence
        # instead of composing it, which is the whole of this digest's change.
        "060fbf4e574c9f52d4387faf62463f846de962bc7c8a9b497306e26f1a6fa40a",
    "tests/test_native_display_contract.py":
        "440118874a8c53a8817d2f161101b97d5e717b1eb1a1e9b6c0f4cd3e15e24432",
    "scratch/native_host_wiring/canonical_vectors.json":
        "0898e5748a54238244561e176300ee52d564ce8baae88dd704683adebc424d97",
    "docs/NATIVE_DISPLAY_RESPONSE.md":
        "ad44c3db448ded7285eba16e9a38106ca7e3702ad715aa0dfa269a922c343b31",
}
APPROVED_QML = """\
import QtQuick
Item {
    readonly property int barHeight: 32
    readonly property int dockSize: 96
    readonly property int dockPadding: 14
    readonly property int dockSpacing: 7
}
"""


from tests.subtest_tables_support import assert_one_rows, assert_rows
def _kscreen(*outputs):
    return {"source": "kscreen.configChanged", "outputs": list(outputs)}


def _out(connector, width=1920, height=1080, scale=1.0, primary=False):
    return {"connector": connector, "width": width, "height": height,
            "scale": scale, "primary": primary}


class NativePayloadTests(unittest.TestCase):
    def test_kscreen_snapshot_is_relayout_resolution_changed(self):
        adapter = NativeDisplayResponse()
        plan = adapter.handle_native_change(_kscreen(_out("eDP-1", primary=True)))
        assert_rows(self, (
            ("line 507", self.assertEqual, lambda: (plan.kind, plan.reason, plan.size), lambda: ('relayout', 'resolution_changed', (1200, 750))),
            ("line 509", self.assertEqual, lambda: adapter.last_changes, lambda: (('connect', 'eDP-1'),)),
            ("line 510", self.assertIsInstance, lambda: adapter.response, lambda: DisplayChangeResponse),
        ))

    def test_duplicate_snapshot_is_no_op_unchanged(self):
        adapter = NativeDisplayResponse()
        payload = _kscreen(_out("eDP-1", primary=True))
        self.assertEqual(adapter.handle_native_change(payload).kind, "relayout")
        seen = []
        adapter.response.subscribe(seen.append)
        repeat = adapter.handle_native_change(payload)
        assert_rows(self, (
            ("line 519", self.assertEqual, lambda: (repeat.kind, repeat.reason), lambda: ('no_op', 'unchanged')),
            ("line 520", self.assertEqual, lambda: seen, lambda: []),
            ("line 521", self.assertEqual, lambda: adapter.last_changes, lambda: (('connect', 'eDP-1'),)),
        ))

    def test_secondary_attach_and_detach_use_changes(self):
        adapter = NativeDisplayResponse()
        primary = _out("eDP-1", primary=True)
        secondary = _out("HDMI-1")
        adapter.handle_native_change(_kscreen(primary))
        attached = adapter.handle_native_change(_kscreen(primary, secondary))
        assert_rows(self, (
            ("line 529", self.assertEqual, lambda: (attached.kind, attached.reason), lambda: ('relayout', 'connect')),
            ("line 530", self.assertEqual, lambda: adapter.last_changes, lambda: (('connect', 'HDMI-1'),)),
        ))
        detached = adapter.handle_native_change(_kscreen(primary))
        assert_rows(self, (
            ("line 532", self.assertEqual, lambda: (detached.kind, detached.reason), lambda: ('relayout', 'disconnect')),
            ("line 534", self.assertEqual, lambda: adapter.last_changes, lambda: (('disconnect', 'HDMI-1'),)),
        ))

    def test_primary_detach_with_survivor_is_relayout_disconnect(self):
        adapter = NativeDisplayResponse()
        adapter.handle_native_change(_kscreen(
            _out("eDP-1", primary=True), _out("HDMI-1", 2560, 1440)))
        plan = adapter.handle_native_change(_kscreen(
            _out("HDMI-1", 2560, 1440, primary=True)))
        assert_rows(self, (
            ("line 542", self.assertEqual, lambda: (plan.kind, plan.reason), lambda: ('relayout', 'disconnect')),
            ("line 543", self.assertEqual, lambda: adapter.last_changes, lambda: (('disconnect', 'eDP-1'), ('primary_changed', 'HDMI-1'))),
            ("line 545", self.assertEqual, lambda: plan.size, lambda: (1200, 750)),
        ))

    def test_last_monitor_removal_is_suspend_no_display(self):
        adapter = NativeDisplayResponse()
        adapter.handle_native_change(_kscreen(_out("eDP-1", primary=True)))
        plan = adapter.handle_native_change(_kscreen())
        assert_rows(self, (
            ("line 551", self.assertEqual, lambda: (plan.kind, plan.reason), lambda: ('suspend', 'no_display')),
            ("line 552", self.assertEqual, lambda: adapter.last_changes, lambda: (('disconnect', 'eDP-1'),)),
            ("line 553", self.assertEqual, lambda: plan.size, lambda: (1200, 750)),
        ))

    def test_qt_dpi_delegates_to_merged_dpi_handler(self):
        adapter = NativeDisplayResponse()
        payload = {"source": "qt.logicalDpiChanged", "connector": "eDP-1",
                   "width": 1920, "height": 1080, "scale": 1.5}
        plan = adapter.handle_native_change(payload)
        assert_rows(self, (
            ("line 560", self.assertEqual, lambda: (plan.kind, plan.reason), lambda: ('relayout', 'logical_dpi_changed')),
            ("line 562", self.assertEqual, lambda: plan.size, lambda: (1200, 720)),
            ("line 563", self.assertEqual, lambda: adapter.last_changes, lambda: ()),
        ))
        repeat = adapter.handle_native_change(payload)
        self.assertEqual((repeat.kind, repeat.reason), ("no_op", "unchanged"))

    def test_scale_only_change_stays_logical_size_unchanged(self):
        adapter = NativeDisplayResponse()
        adapter.handle_native_change(_kscreen(_out("eDP-1", primary=True)))
        plan = adapter.handle_native_change(_kscreen(
            _out("eDP-1", 3840, 2160, scale=2.0, primary=True)))
        assert_rows(self, (
            ("line 572", self.assertEqual, lambda: (plan.kind, plan.reason), lambda: ('no_op', 'logical_size_unchanged')),
            ("line 574", self.assertEqual, lambda: plan.size, lambda: (1200, 750)),
            ("line 575", self.assertEqual, lambda: adapter.last_changes, lambda: ()),
        ))

    def test_malformed_payloads_are_hold_invalid_event(self):
        hostile = (
            None, True, 42, "kscreen.configChanged", object(),
            {"source": frozenset({"kscreen.configChanged"})},
            {"source": "xrandr.poll", "outputs": []},
            {"source": "kscreen.configChanged", "outputs": "eDP-1"},
            {"source": "kscreen.configChanged", "outputs": [
                {"connector": "../eDP-1", "width": 1920, "height": 1080,
                 "scale": 1.0, "primary": True}]},
            {"source": "kscreen.configChanged", "outputs": [
                _out("eDP-1", primary=True), _out("eDP-1")]},
            {"source": "kscreen.configChanged", "outputs": [
                _out("eDP-1", width=True, primary=True)]},
            {"source": "qt.logicalDpiChanged", "connector": "eDP-1",
             "width": 1920, "height": 1080, "scale": 5.0},
            {"source": "kwin.screensChanged", "screens": ["eDP-1"],
             "primary": "HDMI-1", "width": 1920, "height": 1080},
        )
        for payload in hostile:
            with self.subTest(payload=repr(payload)[:70]):
                adapter = NativeDisplayResponse()
                adapter.handle_native_change(_kscreen(_out("eDP-1", primary=True)))
                remembered = tuple(record.connector
                                   for record in (adapter._previous or ()))
                plan = adapter.handle_native_change(payload)
                self.assertEqual((plan.kind, plan.reason),
                                 ("hold", "invalid_event"))
                self.assertEqual(plan.size, (1200, 750))
                self.assertEqual(adapter.last_changes, ())
                self.assertEqual(
                    tuple(record.connector
                          for record in (adapter._previous or ())),
                    remembered)

    def test_changes_bounded_to_sixteen_pairs(self):
        adapter = NativeDisplayResponse()
        outputs = [_out("DP-%d" % index, primary=(index == 1))
                   for index in range(1, 17)]
        plan = adapter.handle_native_change(_kscreen(*outputs))
        assert_rows(self, (
            ("line 616", self.assertEqual, lambda: plan.kind, lambda: 'relayout'),
            ("line 617", self.assertEqual, lambda: len(adapter.last_changes), lambda: MAX_CHANGES),
        ))
        oversized = outputs + [_out("DP-17")]
        self.assertEqual(adapter.handle_native_change(
            _kscreen(*oversized)).reason, "invalid_event")
        merged = DisplayEvent("resolution_changed", changes=(
            ("connect", "DP-%d" % index) for index in range(17)))
        self.assertEqual(DisplayChangeResponse().handle(merged).reason,
                         "invalid_event")

    def test_merged_display_modules_byte_identical_at_tip(self):
        for relative, digest in MERGED_SHA256.items():
            with self.subTest(path=relative):
                actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
                self.assertEqual(actual, digest)
        assert_rows(self, (
            ("line 631", self.assertIs, lambda: display_change_response.DisplayEvent, lambda: DisplayEvent),
            ("line 632", self.assertIs, lambda: display_change_response.DisplayChangeResponse, lambda: DisplayChangeResponse),
            ("line 634", self.assertEqual, lambda: ALLOWED_SOURCES, lambda: frozenset({'kscreen.configChanged', 'kwin.screensChanged', 'qt.logicalDpiChanged'})),
        ))


class NativeGeometryMirrorTests(unittest.TestCase):
    def test_approved_fingerprint_is_stable(self):
        assert_rows(self, (
            ("line 641", self.assertEqual, lambda: APPROVED_DOCK_GEOMETRY, lambda: (32, 96, 14, 7)),
            ("line 642", self.assertEqual, lambda: APPROVED.fingerprint(), lambda: hashlib.sha256(b'32/96/14/7').hexdigest()),
            ("line 644", self.assertIs, lambda: assert_approved(APPROVED), lambda: APPROVED),
        ))

    def test_strict_caller_qml_parsing_is_read_only(self):
        status = geometry_status(APPROVED_QML)
        self.assertTrue(status.matches_approved)
        assert_rows(self, (
            ("line 649", self.assertEqual, lambda: status.observed, lambda: (32, 96, 14, 7)),
            ("line 650", self.assertEqual, lambda: status.source_chars, lambda: len(APPROVED_QML)),
        ))
        divergent = APPROVED_QML.replace("dockSize: 96", "dockSize: 88")
        self.assertFalse(geometry_status(divergent).matches_approved)
        self.assertEqual(APPROVED_QML.count("dockSize: 96"), 1)
        for text in (None, True, 42,
                     APPROVED_QML + "\nreadonly property int dockSize: 96\n",
                     APPROVED_QML.replace("dockSpacing: 7", "dockSpacing: -1"),
                     "x" * 2_000_001):
            with self.subTest(text=repr(text)[:45]):
                with self.assertRaises(GeometryContractError):
                    parse_theme_geometry(text)

    def test_merged_dock_bounds_delegation(self):
        assert_one_rows(self, (
            ("line 663", self.assertTrue, lambda: merged_dock_bounds_ok(1200, 750)),
            ("line 664", self.assertFalse, lambda: merged_dock_bounds_ok(0, 0)),
        ))
        self.assertIs(
            __import__("canopy_features.dock.native_display_geometry_mirror",
                       fromlist=["validate_dock_bounds"]).validate_dock_bounds,
            display_geometry_contract.validate_dock_bounds)


if __name__ == "__main__":
    unittest.main()
