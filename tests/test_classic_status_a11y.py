'PE-060 / QA005-004: offline gate for dynamic status accessibility.\n\nThe five Classic status labels must expose their rendered text as the\naccessible name, use Accessible.AlertMessage (role 8, NOT Accessible.Alert,\nwhich is an Event enum of value 2), ignore an empty status node, and announce\neach new non-empty status exactly once through a Qt-version-guarded path.\n\nThis gate is STATIC / SYNTHETIC. It reads checked-in sources, never compiles\nQt, never launches a screen reader and makes no Mint or AT-SPI claim.\nA byte-level projection proves that no rendered text, geometry, colour, font,\nasset or component-order input changed.\n'; from __future__ import annotations
from tests.pr876_assert_support import eqs, eqs3, ins, ins3, trues, trues2

import hashlib; import re; import unittest; from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; CLASSIC = ROOT / "prototype" / "classic"; MAIN_CPP = CLASSIC / "main.cpp"

# (filename, objectName, QML label id)
STATUS_LABELS = (
    ("PreviewWindow.qml", "canopyFileManagerStatus", "fileManagerStatusLabel"),
    ("LauncherOverlay.qml", "canopyLauncherStatus", "footer"),
    ("QuickControlsOverlay.qml", "canopyQuickControlsMessage", "message"),
    ("SettingsPanel.qml", "canopySettingsMessage", "message"),
    ("NotificationCenter.qml", "canopyNotificationDisclosure", "disclosure"),
)

# SHA-256 of the visual projection (every Accessible.* line and the
# A11Y-ANNOUNCE block removed) of the current blobs. ND-041 added only
# tests/test_nd041_native_settings_controls_wiring.py. The PR #732 fix
# added four fail-closed disclosure strings to disclosureForReason above
# that boundary; at that time the pin change was test-only and no rendered
# visual input changed.
# Agent55 regenerated ONLY the PreviewWindow.qml key from the actual edited
# file bytes (visual_projection defined below): the Home status label now
# reports the eight rendered sampleFolders tiles instead of the real
# directory entry count, freeing enough width for the full recovery hint at
# 1200x750 and 760x500. Old pin:
# 741091d6324db4193b2c4300c438a502631ed550604c271405e9d2e56d2eaeec
BASE_VISUAL_PROJECTION_SHA256 = {
    # Pin refreshed for a non-visual Files change: the ordered file-manager
    # probe adds properties/functions and an Accessible.description only. No
    # colour, geometry, font, elision or visible string changed.
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: merged panels after #1174's
    # dead-QML sweep: four unused ids and one write-only property removed from
    # PreviewWindow/LauncherOverlay/QuickControlsOverlay; no colour, geometry,
    # font, elision or visible string moved
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry adds one
    # arm and one sentence: the four surfaces that render the token
    # (LauncherOverlay, PreviewWindow, SettingsPanel, QuickControlsOverlay)
    # and main.cpp's machine-fact guards changed, so their pinned digests move
    # with them.
    # Pin refreshed by tools/qa/pin_refresh.py: main.cpp gained the Trash
    # location context property and its compiled click fixture;
    # PreviewWindow.qml gained the row's status line and heading binding. No
    # other measured input moved.
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk b67dce97 into
    # the Files-escape branch: the integration head rewrote main.cpp and
    # PreviewWindow.qml around the Files close key; digests recomputed from
    # the merged bytes
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: T-CDX12 small-window scroll
    # guards changed only rendered scroll-affordance source in three QML
    # files; no approved artwork, colour, font, elision, pinned copy or
    # geometry token moved
    "PreviewWindow.qml":
    # Pin refreshed by tools/qa/pin_refresh.py: dead-QML sweep removed four
    # unused ids and one write-only property; no colour, geometry, font,
    # elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: #1145 on the #1080+#1067 chain
    # at trunk d329855d: the merged panels carry ADR-0007's retired
    # emitter-less signals and the carriers' meta[overlayId] = { open: true };
    # no colour, geometry, font, elision, asset or visible string changed
        # Old pin (origin/integration/canopy-plasma6-20261127): 1fc3c95ec53bc0b1a7a4978c771ec998f0000b425a8f4f219e9ea0d5364826bb
        # Old pin (HEAD): c4b112833ca0a84e4b83d1f16721fa714f3e5ccfaf510642127bac1d9573974b
        # Old pin (origin/integration/canopy-plasma6-20261127): 779fbf4d1464f76f1f01d18522d9ef61d952bec7e87419341557fc1f32d5506b
        "8c0fe3facb4f9f5a89a79bf37e289c7e6da5805ef6de0c388ca03cabe918e131",
    # Pin refreshed by tools/qa/pin_refresh.py: the launcher now carries both
    # changes -- #1080's overlayStackEvent declaration and open/close emits,
    # and #1067's topmostOverlay() reading stack.owner with the carrier's
    # write-only priority field deleted. No colour, geometry, font, elision,
    # asset or visible string changed
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk dbae33e4 into the refusal-truth branch: digest recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
    # Pin refreshed by tools/qa/pin_refresh.py: unstick merge of trunk
    # 3c6317e5 into #1162: LauncherOverlay.qml and main.cpp carry both this
    # PR's startup clock and trunk's edits, so both pins are the bytes of the
    # merged files (the QML change is a function plus a call-site move — no
    # colour, font, geometry or text moved)
    # Pin refreshed by tools/qa/pin_refresh.py: A11Y dock/panel audit:
    # NotificationCenter gains a tab stop and focus ring for Dismiss all,
    # LauncherOverlay only a comment; no other rendered input changed
    # Pin resolved by hand for the trunk ce214502 merge (#1110's published
    # target plus #1164's lazy host panels and #1165's self-test row
    # verifiers): LauncherOverlay.qml is trunk's bytes -- this branch never
    # edited it -- so this is the projection of the merged file, which is
    # trunk's a8cd2703 value, not the branch's pre-merge fe1313a9.
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: dead-QML sweep removed four
    # unused ids and one write-only property; no colour, geometry, font,
    # elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: merged panels after #1174's
    # dead-QML sweep: four unused ids and one write-only property removed from
    # PreviewWindow/LauncherOverlay/QuickControlsOverlay; no colour, geometry,
    # font, elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry adds one
    # arm and one sentence: the four surfaces that render the token
    # (LauncherOverlay, PreviewWindow, SettingsPanel, QuickControlsOverlay)
    # and main.cpp's machine-fact guards changed, so their pinned digests move
    # with them.
    # Pin refreshed by tools/qa/pin_refresh.py: LauncherOverlay.qml gained the
    # search ranking tier helper and its comments; no colour, geometry, font,
    # elision, visible string or tile order at rest changed, so the projection
    # moved on comment and expression lines only
    # Pin refreshed by tools/qa/pin_refresh.py: Stage 2 source commit moved
    # main.cpp bytes and the LauncherOverlay search branch; digests are
    # recomputed from the committed head, and the projected QML half changed
    # only in the nonvisual search-order branch.
    "LauncherOverlay.qml":
        # Pin refreshed by QA-c100-qrc for the resolvable-icon change: the
        # launcher tile URL now goes through bundledIconUrl(), which can only
        # emit a name the bundle ships (or no URL at all). Colour, geometry,
        # fonts, elision and every visible string are unchanged; the one
        # rendered delta is a catalogue entry that previously drew nothing now
        # drawing the existing approved settings.svg. Old pin:
        # 3b527ccdc97a3e1e3ca8e4746ae127f0ba015144bc44896908fb752e55702eef
        # Old pin (HEAD): 55bb016a432e45ae381e10d4cf8013e7a4c2b6eb3ff3102021fd5d250cce883a
        # Old pin (origin/integration/canopy-plasma6-20261127): fe1313a9fc556fd91f38c5b7be89710ab14407db63eaf361f4daf563faf906b3
        # Old pin (#1110 before this merge): 79c6aef27ec7114d086eb61b79c399265065fbee4e3c2015903f42667deb1ab4
        # Old pin (HEAD): 3f1e017698a8e4dbb3f3028d3c9912feb0d46a5ee1562b6d2122d22c39ca89eb
        # Old pin (origin/integration/canopy-plasma6-20261127): a8cd27030dfcad4b2e4b1286c6ed04e26e6ab1488356d8d57f777a85b413600b
        # Old pin (before the search ranking): ded6f9477e94e71cdbe844db474e6db907049d0d47de7d74804fb0e10ec4552e
        # Old pin (trunk before the #871 merge): e6bcf9dbc34c863baef3aac40753e1d217c46478ba907423f3bb0b512a71de57
        # PR #871 launch wiring rebuilt onto trunk; every trunk assertion stays.
        # Digest recomputed from the merged LauncherOverlay.qml with this
        # module's own visual_projection() (no colour, font, geometry,
        # elision or visible string moved).
        "e82d7dcbf1e381f1adcd98210b7cd8fb8e5013279bc98b633f9fea045c604999",
    # Pin refreshed by tools/qa/pin_refresh.py: #1067 rebased onto #1080 on
    # trunk d329855d: topmostOverlay() reads stack.owner and the carriers
    # write meta[overlayId] = { open: true }; no colour, geometry, font,
    # elision, asset or visible string changed
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk dbae33e4 into the refusal-truth branch: digest recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
    # Pin refreshed by tools/qa/pin_refresh.py: the reader's schema gate
    # rewrote main.cpp and its refusal tokens repainted
    # QuickControlsOverlay.qml; both digests are recomputed from disk
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1154: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: dead-QML sweep removed four
    # unused ids and one write-only property; no colour, geometry, font,
    # elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: merged panels after #1174's
    # dead-QML sweep: four unused ids and one write-only property removed from
    # PreviewWindow/LauncherOverlay/QuickControlsOverlay; no colour, geometry,
    # font, elision or visible string moved
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry adds one
    # arm and one sentence: the four surfaces that render the token
    # (LauncherOverlay, PreviewWindow, SettingsPanel, QuickControlsOverlay)
    # and main.cpp's machine-fact guards changed, so their pinned digests move
    # with them.
    # Pin refreshed by tools/qa/pin_refresh.py: refusal-text sweep: main.cpp
    # sentences and QuickControlsOverlay probe sentence changed; no visual or
    # layout byte changed
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk 4bb3cfe7 into the hidden-entry arm: digests recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Rebased #1213 (Quick Controls
    # first-open instrument) onto trunk f7812aeb: the union keeps #1180's
    # named-action/launcher-opt-in behaviour and adds the opt-in open-panel
    # probe plus four build marks to main.cpp, and two clock marks to
    # QuickControlsOverlay.qml above visible: opened; the scalar MAIN_CPP
    # constants are replaced by the trunk path-keyed tables. Digests
    # recomputed from the merged bytes, not chosen.
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1213: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Pin refreshed by tools/qa/pin_refresh.py: merge of trunk a4edc667 into
    # the cross-panel sentence branch: digests recomputed from the merged
    # bytes of the overlay and main.cpp
    # Pin refreshed by tools/qa/pin_refresh.py: a quick-control row's Open
    # Settings now resolves and launches the row's own page through the argv
    # entry, so main.cpp and QuickControlsOverlay.qml gained the resolver slot
    # and the routing; no pixel, geometry, colour or font moved below the
    # panels' visual boundaries
    # Pin refreshed by tools/qa/pin_refresh.py: two QML overlays changed to
    # trap Tab and Shift+Tab; the pins record their bytes
    # Pin refreshed by tools/qa/pin_refresh.py: capability-token work and
    # opener handback moved guarded regions of QuickControlsOverlay.qml and
    # main.cpp while their behaviour contracts were re-proven by parity and
    # structure tests
    # Pin refreshed by tools/qa/pin_refresh.py: capability-token work and
    # opener handback moved guarded regions of QuickControlsOverlay.qml and
    # main.cpp while their behaviour contracts were re-proven by parity and
    # structure tests
    # Pin refreshed by tools/qa/pin_refresh.py: Merge trunk 4ae4a005 into
    # quick-controls keyboard branch: recompute QuickControlsOverlay pins from
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: overlay row id renamed from
    # the swept dead name to qcRow; pins recomputed from merged bytes
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # #1398: keyboard cycle handlers merged onto trunk #1394 scroll guards;
    # digest from merged QML bytes
    # Pin refreshed by tools/qa/pin_refresh.py: T-RC26 added Tab/Shift+Tab
    # cycle handlers and their comments to the QuickControlsOverlay row and
    # disclosure; projected and rendered halves differ only by those
    # non-visual lines, verified by unified diff against HEAD
    # Pin refreshed by tools/qa/pin_refresh.py: T-CDX12 small-window scroll
    # guards changed only rendered scroll-affordance source in three QML
    # files; no approved artwork, colour, font, elision, pinned copy or
    # geometry token moved
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1398: keyboard cycle handlers merged onto trunk #1394 scroll
    # guards; digest from merged QML bytes
    "QuickControlsOverlay.qml":
        # Pin refreshed for the power vocabulary: labelForStatus() names the
        # fifth kernel state ("Fully charged", "Plugged in, not charging") and
        # knownStatus() accepts both.
        # Refreshed on the post-#1107 trunk for the row-semantics split: an
        # observed host status now paints "Read-only" instead of "UNAVAILABLE",
        # and a row with nothing observed names the missing observation. That
        # moves two visible strings (the row badge and its status line).
        # Refreshed again by ADR-0007 for a non-visual deletion: the
        # controlRequested/settingsLaunchFailed declarations and their three
        # emission calls are removed. No label, colour, geometry or font moved.
        # Old pin: 1034d8f077fe3c0e30529d7ab429227601f7dd3def07f024a1c0527818276876
        # Old pin (trunk): 65cdc36a8ee5d26213ef32daa9dbc083e12b56f603cc8a69cb5eaf5753430f9d
        # Old pin (branch): 00229078834fb1510df18c9ac6dc72bca29eff7daddaa63d5e9982c80d4c3ca1
        # Old pin (trunk): 573697da259877e44aa2e408834432822ad5b6eb457bfeae0b23e04eda168391
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
        # Old pin (trunk, #1165 row-shape fix): 573697da259877e44aa2e408834432822ad5b6eb457bfeae0b23e04eda168391
        # Old pin (trunk, #1165 row-shape fix, other side): 7edf8d1b447bcfdb5da19a18b86e53eb37d59a4becb6a95b8ab609eb2dd1ce26
        # Old pin (#1110, after the ce214502 merge): 090db54dba38e04f72d66b9459e0382d5d6c09755fc8946987e9c537b9e0da37
        # Old pin (trunk 1187b995, status-schema gate): 98a608a4548ee0ca4b259307232160c1dc25c39edfd537f0c938dde1499e4c42
        # Resolved by hand for the 1187b995 merge: trunk repaints the schema
        # refusal tokens in this file (the vocabulary gains probe-schema-*) and
        # this branch removes ADR-0007's retired controlRequested/
        # settingsLaunchFailed signals. Both are in the merged file, so the
        # digest is the projection of the merged bytes.
    # Pin refreshed by tools/qa/pin_refresh.py: #1145 on the #1080+#1067 chain
    # at trunk d329855d: the merged panels carry ADR-0007's retired
    # emitter-less signals and the carriers' meta[overlayId] = { open: true };
    # no colour, geometry, font, elision, asset or visible string changed
    # Pin refreshed by tools/qa/pin_refresh.py: #1110 on the #1080+#1067+#1145
    # chain at trunk d329855d: main.cpp carries #1104's bounded probe child
    # plus the settings-target producer, and SettingsPanel gains the
    # resolver-target route with ADR-0007's retired signal removed; no
    # geometry, colour, font, elision, display-response or approved-art bytes
    # changed
    # Refreshed by tools/qa/pin_refresh.py: fix(classic): the Appearance
    # row draws its placeholder badge instead of three unsettable choices, and
    # a choice announces its own row's title
        # Old pin (HEAD): a6c8ecbf6efed8fde075c875f14abbaa95bce9a399beea411f1abd4156187d26
        # Old pin (origin/integration/canopy-plasma6-20261127): 7f4b01e18538dd5b2d1d24d830a4a1d0669585bf10ca4221607fe88ec37bf728
        # Old pin (HEAD): 8b1497e1396f5e33f5a5883ac3f1894ed4013ccb4ecaa8049b30240da2a2229a
        # Old pin (origin/integration/canopy-plasma6-20261127): e9a85fb41c6bc75126a8e75cb79540fa27353daa034b660de19bde27598f2171
        # Pin refreshed by hand for this merge: this branch splits the session
        # row into type, seat and lock statements, on top of trunk's
        # unreported-status vocabulary. No colour, geometry, font, elision or
        # layout moved; the projection is of the merged bytes.
        # Old pin (trunk 0945e5b5): baeaabdc28f6bab6d8391d1079becce42d6e164479aa5581cdd909403ca0e9af
        # Old pin (branch): b7bcf960a01dd6e62e25af7d2834248e5fb158a9b5f3826dfa03db2c0ee0ef24
        # Old pin (HEAD): 6780dd39cd67a0b9ce38a4d580e7d2cf5c41ac337a991947457fcb67c6cde978
        # Old pin (origin/integration/canopy-plasma6-20261127): d3b539fa12dcff1159625ddc9a2e629c029d0c69fe444e98414c2d40481bd3b9
        # RC32 repair: scroll affordance colours moved to theme tokens; the
        # projection digest is recomputed from the repaired QML bytes.
        # Old: 1b84051312bf5e77e0e6f2c62b7fc732d751095efc999219d1b94ebd86977bd4
        # Old pin (HEAD): 46af6c01f07d1e0371f88dfdcc215de5de15c6270a78e567cb0af728b2327083
        # Old pin (origin/integration/canopy-plasma6-20261127): 8508305bbd13d559d9fafe00ab161396e4a8221c9a22ae657673eadbec8751b8
        "3b268ec4be1ca99e51576d6977f32a28261f900dcedbd1ea492a18159133e70b",
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: SettingsPanel.qml: #1110's
    # route wins the openSystemSettings guard, so the panel carries trunk's
    # entry sentence and a comment recording which side won; no geometry,
    # colour, font, elision or visible string outside the handler changed
    # Pin refreshed by tools/qa/pin_refresh.py: SettingsPanel.qml: merged
    # panel carries #1110's entry guard and handler sentences with this
    # branch's derived description; the conflict comment records which side
    # won and no geometry, colour, font or elision moved
    # Pin refreshed by tools/qa/pin_refresh.py: ghost-pin removal:
    # SettingsPanel.qml drops the emitted-only preferenceSaveFailed signal and
    # its one emission; no colour, geometry, font, elision or visible string
    # and no other pinned byte moved
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal::HiddenEntry adds one
    # arm and one sentence: the four surfaces that render the token
    # (LauncherOverlay, PreviewWindow, SettingsPanel, QuickControlsOverlay)
    # and main.cpp's machine-fact guards changed, so their pinned digests move
    # with them.
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: union
    # merge of trunk host-status rows and the branch theme helpers; digests
    # recomputed from merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Theme apply rebased onto
    # e4a3e273: SettingsPanel.qml gains the Appearance row and Theme tokens
    # while keeping trunk's keyboard, row announcement and power row;
    # Theme.qml adds the light/dark palettes and reduced-motion router
    # Pin refreshed by tools/qa/pin_refresh.py: theme-apply rebase: the
    # guarded theme reload on open moves the SettingsPanel visual projection
    # Pin refreshed by tools/qa/pin_refresh.py: SettingsPanel.qml regains the
    # closing brace the c423eed8 trunk merge dropped from notifyThemeChanged;
    # the projection is line based, so restoring a non-visual line moves it
    # without any colour, token or geometry change
    # Pin refreshed by tools/qa/pin_refresh.py: the settings session row
    # states its three facts separately over merged bytes, so one visible line
    # becomes three; no colour, geometry, font or elision moved
    # Pin refreshed by tools/qa/pin_refresh.py: the settings Power row renders
    # its unobserved sentence where it rendered nothing, and the in-process
    # session probe reports the row unobserved when it read no session fact;
    # one visible line appears and one blank line goes, no colour, geometry,
    # font or elision moved
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # union merge of trunk host-status rows and the branch theme helpers;
    # digests recomputed from merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: T-CDX12 small-window scroll
    # guards changed only rendered scroll-affordance source in three QML
    # files; no approved artwork, colour, font, elision, pinned copy or
    # geometry token moved
    "SettingsPanel.qml":
        # Same non-visual overlay-order change on the trunk; rendered half
        # identical (trunk pin 24a0a7478e452794fcf59e294005e2685a7dbf205de26b6aa1c0972c29509127).
        # Pin refreshed for the same vocabulary on top of it: the panel gained
        # the shared powerStatusLabel()/hostStateSentence() and the Power row's
        # badge now names "Read-only" for an observed state. Rendered text
        # changes for a full or not-charging battery; layout, colour and fonts
        # do not. Merged with the post-#1114 trunk, so the row also carries the
        # focus rings and the one composed accessible name; no geometry,
        # colour, font or elision changed.
        # Old pin: c9f98b14aeb3f1449155c35e3b8343aac85d0af68057ccf7b3d9125efb942c98
        # Old pin: 24a0a7478e452794fcf59e294005e2685a7dbf205de26b6aa1c0972c29509127
        # Merged with the settings-target chain (#1063/#1098/#1110): the panel
        # gains the resolver-target reader (settingsTargetState), the page label
        # and the one Open Settings route through canopySettingsTargetLauncher;
        # this trunk's five-state power vocabulary and host sentence are kept
        # unchanged. The only new rendered strings are the route's own status
        # lines; geometry, colour, font and elision do not change.
        # Refreshed for the row-shape fix (#1165): the Appearance row declares a
        # value vocabulary (system/light/dark) the injected bridge cannot set,
        # so the row now draws the placeholder badge it already had instead of
        # three permanently-disabled choices; a choice also announces its own
        # row's title rather than a fixed "reduced motion". No row, column,
        # colour, font, elision or component moved; the one rendered delta is a
        # control group replaced by the badge, and one disclosure sentence that
        # now comes from the bridge instead of the no-store fallback.
        # Old pin (branch): f2a52be5ec1a47059ad7529e06de5a67fad2295d3ef3df36386dc5b856952c4b
        # Old pin (branch, before #1145/ADR-0007): b444dfd63e59c6dc9ddc90c3bad9ad6812e541c625070969a20e9fb500d6130a
        # Old pin (branch, before #1114): dd5d60fa7eed579b1d13b5a61f5b8e66384485f6d1cf071b827c894c9a19fcb9
        # Old pin (trunk): 115235d9729ffa5375060482d6760fe36684a2e390856a0aa4c46b559620b517
        # Old pin (trunk, before the row-shape fix): 6497ebad9a51fe357ee0ae8511bbefc2147a121e1e3ee16a472599c79b28c497
        # Recomputed for this merge: neither side's digest describes the merged
        # bytes (#1110's route plus #1165's badge replace one control group).
        # Old pin (HEAD): fb700e7596a4f36aaea6ac4df4387cbfdf600aee012e905a3105ce73bf7e4c7b
        # Old pin (origin/integration/canopy-plasma6-20261127): d145719df5857bccbb8291db1708b813f862745435787bdbcb6a89c62b03917c
        # Same reconciliation on the settings half: the status line drops the
        # repeated "Read-only — " prefix and the sound row appends its bounded
        # volume detail. Rendered text only; geometry, colours, fonts and the
        # row delegate are unchanged.
        # Old pin (HEAD): 9acef264deee2a95267c8718b5e77a6e3436c671aa74cb6920a8f5ac4f819957
        # Old pin (origin/integration/canopy-plasma6-20261127): d5addf55b4078ac90079a1bac4d21b43e31630f6e141d92733cce06ef1cdabea
        # RC32 repair: the duplicate panelSurface binding became the
        # controlSurface token; projection digest recomputed from repaired
        # bytes. No row art, copy, geometry or font moved.
        # Old: ca68bd13e37be3c8feadac7780e5026c0d266b7add911ff36e926dcf0df0ab8a
        "c8093ecdc2612136c823db20ee36a15f119a5b4d9b083d1c14867a02c7fde806",
    # Refreshed by the integrator for the model-driven centre: the panel now
    # draws the rows its model renders, so the caption, the two empty states
    # and the badge count come from the model rather than from an embedded JS
    # store. Geometry, colours, fonts and the row delegate are unchanged.
    # Old pin: 9b6dd5579b9c04583ef06ec30dd95e5075ee1e74027245dd391cf161055d27be
    # Refreshed for the composition of the closed-arrival buffer and the
    # producer/content split. Two visible changes, both intended: the empty
    # state for a connected source with nothing buffered reads
    # "No notifications — nothing is waiting" / "Nothing is waiting — no
    # notifications are buffered", and the sender label appends the arrival
    # time ("Slack · 5:06 PM", the top-bar clock's "h:mm AP" pattern). The
    # model's view bound is now the buffer's row bound (maxBufferedRows) so a
    # buffered row is not rejected for being older than one host read. No
    # geometry, colour, font, elision or delegate input changed;
    # LayoutFreezeTests still pins every geometry and colour literal.
    # Old pins: fed7d453778af4ea44146afbcf6342728db51d487cadb94b9d8455c6dbd439a9
    # (before the buffer), 5d3182102884092c96e138e86c98c850fa2d13d3337f1ed7110
    # 256badf4b1251 (the split alone, before the buffer's empty-state text),
    # 4e2b99cd58476dd8b6a5214f7b98fc2d868d9d991d1717704c1a9a3018d84c0a (the
    # two PRs merely merged, before the shape-preserving projection).
    # Refreshed for the keyboard contract: each row and its dismiss action are
    # tab stops and each carries an outline ring bound to activeFocus, drawn
    # with the shared focusTheme.accent token (transparent fill, border.width
    # 2, margins -2). The merge also adds the opener/shell handback steps.
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1110: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # No existing geometry, colour, font, elision or delegate input changed;
    # the three visible row labels gained Accessible.ignored only (stripped
    # from this projection), and LayoutFreezeTests still pins every layout
    # literal. The projection covers the new rings, so their bytes are pinned.
    # Old pin: a294074950407e7dbb70fd13ecc8010c7d129756455b7b2bc356fb335942048c
    # Pin refreshed by tools/qa/pin_refresh.py: the merged NotificationCentre
    # carries both #1144's keyboard contract (row and dismiss tab stops, focus
    # rings, handoff events) and ADR-0007's deleted unemitted declarations, so
    # neither side's recorded projection describes the merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: #1145 on the #1080+#1067 chain
    # at trunk d329855d: the merged panels carry ADR-0007's retired
    # emitter-less signals and the carriers' meta[overlayId] = { open: true };
    # no colour, geometry, font, elision, asset or visible string changed
        # Old pin (pre-ADR-0007): a294074950407e7dbb70fd13ecc8010c7d129756455b7b2bc356fb335942048c
        # Refreshed for a non-visual deletion (ADR-0007): the never emitted
        # notificationSelected declaration is removed. The row delegate, empty
        # states, caption and badge are unchanged.
        # Old pin (trunk, keyboard contract): 71f806d7996b7440e1e6f3b2d2a6725c50bb6d878dda1f6543d9695c916648bd
        # Each record above describes one side only. The merged panel carries
        # the ADR-0007 deletion and #1144's keyboard contract together, so
        # neither side's digest describes these bytes; the refresh commit that
        # follows this merge records the old and the new value.
    # The notification centre also carries #1080's overlay event signal, which
    # #1144 landed here as the same declaration, so there is one shape, not
    # two. No existing geometry, colour, font, elision or delegate input
    # changed; the three visible row labels gained Accessible.ignored only
    # (stripped from this projection), and LayoutFreezeTests still pins every
    # layout literal. The projection covers the new rings, so their bytes are
    # pinned.
    # Old pins: a294074950407e7dbb70fd13ecc8010c7d129756455b7b2bc356fb335942048c
    # (before the keyboard contract), c66dcef76493060206fc64b14e451dd646a95f8f32e40a867b462d06a8b1f9e4
    # (#1080's signal alone, before the keyboard contract and the handback)
    # Pin refreshed by tools/qa/pin_refresh.py: #1067 rebased onto #1080:
    # topmostOverlay() reads stack.owner and the carriers write
    # meta[overlayId] = { open: true }; no colour, geometry, font, elision,
    # asset or visible string changed
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1161: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Dead-signal removal: notificationSelected() was declared, never
    # emitted and never handled, so its declaration is gone. Nothing a
    # reader sees moved; the projection moved because one dead line left.
    # Old pin: d86c7598ebfbb8ca98b54c7bd6adb4df2f760db9e5d6a4897c317531207099dd
    # Pin refreshed by tools/qa/pin_refresh.py: A11Y dock/panel audit:
    # NotificationCenter gains a tab stop and focus ring for Dismiss all,
    # LauncherOverlay only a comment; no other rendered input changed
        # Old pin (HEAD): 6d2032c2c61220736a0e607ea1b598c3a444f88ca10ece9bbad800e7431514e5
        # Old pin (origin/integration/canopy-plasma6-20261127): 06476cd09d0d53fb3f275a1bb7d9f3e1e1e3d98ebe2acb88c60170bdb3a7ebc6
    # Pin refreshed by tools/qa/pin_refresh.py: dead-QML sweep removed four
    # unused ids and one write-only property; no colour, geometry, font,
    # elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: the session-bus probe is folded
    # into the trunk's panel-model centre: the empty state now names the bus
    # reason and the service reading feeds the same panel model. Colour,
    # geometry, font, elision and every host-event string are unchanged; the
    # projection moved because board properties and functions were added.
    # Old pin: d047bcef07ae331fbb8d2fad7292e57123b5a12cf7849b9de8b71465047a99a2
    # Pin refreshed by tools/qa/pin_refresh.py: NotificationCenter.qml accepts
    # the Qt list shape its sources return: one helper function and three call
    # sites normalise QVariantList sequences into JS arrays. No colour,
    # geometry, font, elision or visible string changed; the projection covers
    # every non-Accessible line, so the code change moves the digest.
    # Pin refreshed by tools/qa/pin_refresh.py: Restored the notification
    # live-update Connections block and its Qt 6 note: two Connections
    # targets, no colour, geometry, font, elision or visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: the notification row delegate
    # declares its required index; no colour, geometry, font, elision or
    # visible string changed
    # Pin refreshed by tools/qa/pin_refresh.py: the notification centre's
    # caption is no longer drawn for the all-dismissed state, so the same
    # sentence is drawn once; no colour, geometry, font, radius, spacing or
    # visible string changed
    # Pin refreshed by tools/qa/pin_refresh.py: two QML overlays changed to
    # trap Tab and Shift+Tab; the pins record their bytes
    "NotificationCenter.qml":
        "5714b013b09ee2aa89df879204921553a515de089c13b0789d7f72e95634ec9e",
}

ANNOUNCE_BEGIN = "// A11Y-ANNOUNCE-BEGIN"; ANNOUNCE_END = "// A11Y-ANNOUNCE-END"; ROLE_LINE = "Accessible.role: Accessible.AlertMessage"
# QML Accessible.AlertMessage is role 8; Accessible.Alert is a C++ Event
# enum of value 2 (and becomes MenuBar if assigned as a QML role).
ALERT_MESSAGE_ROLE_VALUE = 8; ALERT_EVENT_VALUE = 2; NATIVE_GUARD = "canopyStatusAnnouncer.nativeAnnounceAvailable"; NATIVE_CALL = "Accessible.announce(text, Accessible.Assertive)"; CONSTANT_NAME = 'Accessible.name: "File manager launch status"'


def normalized(text: str) -> str:
    if not isinstance(text, str):
        raise AssertionError("QML source must be text")
    return text.replace("\r\n", "\n")


def visual_projection(source: str) -> str:
    """Strip only accessibility-only lines; keep every rendered input."""; out: list[str] = []; skipping = False
    for line in normalized(source).split("\n"):
        if ANNOUNCE_BEGIN in line:
            skipping = True
            continue
        if ANNOUNCE_END in line:
            skipping = False
            continue
        if skipping or "Accessible." in line:
            continue
        out.append(line)
    return "\n".join(out)


def label_block(source: str, object_name: str) -> str:
    lines = normalized(source).split('\n'); hits = [i for i, line in enumerate(lines) if 'objectName: "%s"' % object_name in line]
    if len(hits) != 1:
        raise AssertionError("%s found %d times" % (object_name, len(hits)))
    start = None
    for i in range(hits[0], -1, -1):
        if re.search(r"\bLabel\s*\{", lines[i]):
            start = i
            break
    if start is None:
        raise AssertionError("no Label start for " + object_name)
    depth = 0
    for i in range(start, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0 and i > start:
            return "\n".join(lines[start:i + 1])
    raise AssertionError("unbalanced Label block for " + object_name)


def check_label(source: str, object_name: str, label_id: str) -> None:
    block = label_block(source, object_name)
    if CONSTANT_NAME in block:
        raise AssertionError("constant accessible name in " + object_name)
    if "Accessible.name: %s.text" % label_id not in block \
            and "Accessible.name: text" not in block:
        raise AssertionError("name is not bound to rendered text: " + object_name)
    if ROLE_LINE not in block:
        raise AssertionError("missing Accessible.AlertMessage role: " + object_name)
    # Accessible.Alert is an Event enum (2), not a Role; assigning it to role
    # silently yields MenuBar (2) on host Qt 6.12.
    if re.search(r"Accessible\.role:\s*Accessible\.Alert\b", block):
        raise AssertionError("wrong Alert enum used as role: " + object_name)
    if "Accessible.ignored: %s.text === \"\"" % label_id not in block \
            and 'Accessible.ignored: text === ""' not in block:
        raise AssertionError("empty status node is not ignored: " + object_name)
    if ANNOUNCE_BEGIN not in block or ANNOUNCE_END not in block:
        raise AssertionError("no guarded announce block: " + object_name)
    announce = block.split(ANNOUNCE_BEGIN, 1)[1].split(ANNOUNCE_END, 1)[0]; fallback_call = "canopyStatusAnnouncer.announce(%s, text)" % label_id
    for required in ("onTextChanged:", 'text === ""', "!a11yAnnounceReady",
                     "Component.onCompleted: a11yAnnounceReady = true",
                     NATIVE_GUARD, NATIVE_CALL, fallback_call):
        if required not in announce:
            raise AssertionError("announce block lost %r in %s"
                                 % (required, object_name))


def check_main(source: str) -> None:
    src = normalized(source)
    for required in (
        "#include <QAccessible>",
        "class StatusAnnounceBridge final : public QObject",
        "Q_PROPERTY(bool nativeAnnounceAvailable READ nativeAnnounceAvailable CONSTANT)",
        "#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)",
        "Q_INVOKABLE void announce(QObject *item, const QString &text)",
        "QAccessibleEvent event(item, QAccessible::Alert)",
        "QAccessible::updateAccessibility",
        "QAccessible::Alert",
        'QStringLiteral("canopyStatusAnnouncer")',
        'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))',
    ):
        if required not in src:
            raise AssertionError("main.cpp lost %r" % required)
    if "setMessage(" in src:
        raise AssertionError("QAccessibleEvent has no setMessage API")
    # The compile-time guard must select exactly one available flag value.
    guarded = src.split("#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)", 1)[1]
    true_branch, rest = guarded.split("#else", 1)
    false_branch = rest.split("#endif", 1)[0]
    if "return true;" not in true_branch or "return false;" not in false_branch:
        raise AssertionError("Qt version guard does not select the announce path")
    prop_at = src.index('QStringLiteral("canopyStatusAnnouncer")'); load_at = src.index('engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
    if prop_at >= load_at:
        raise AssertionError("announcer context property registered after QML load")
    # Fail closed: empty text never reaches the accessibility event.
    fn = src.split("Q_INVOKABLE void announce(QObject *item, const QString &text)", 1)[1]; fn = fn.split("\n    }", 1)[0]
    if 'trimmed.isEmpty()' not in fn or 'return;' not in fn:
        raise AssertionError("announce bridge does not fail closed on empty text")


def announce_decision(previous: str, new: str, native_available: bool,
                      ready: bool = True) -> list[str]:
    """Python mirror of the guarded QML/C++ announcement contract.

    Empty text (ignored node), initialization, no-op updates and an unready
    component announce nothing; a new non-empty status emits exactly one.
    """
    if type(previous) is not str or type(new) is not str:
        raise AssertionError("status text must be str")
    if not ready or new.strip() == "" or new == previous:
        return []
    return ["Accessible.announce" if native_available else "QAccessibleEvent"]


def each_case(case, rows):
    """One subTest per original test method; every assertion stays in a row."""
    for label, checks in rows:
        with case.subTest(label):
            for check in checks:
                check(case)


def must_fail(case, check, *args):
    """The negative controls' shared fail-closed shape."""
    with case.assertRaises(AssertionError):
        check(*args)


class ClassicStatusAccessibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = {name: (CLASSIC / name).read_text(encoding='utf-8') for name, _, _ in STATUS_LABELS}; self.main_src = MAIN_CPP.read_text(encoding='utf-8')

    def test_visual_inputs_are_byte_frozen(self):
        for name, digest in BASE_VISUAL_PROJECTION_SHA256.items():
            with self.subTest(file=name):
                actual = hashlib.sha256(visual_projection(self.sources[name]).encode('utf-8')).hexdigest(); self.assertEqual(actual, digest, 'visual/geometry input changed')

    def test_dynamic_accessible_name_on_every_status_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                self.assertNotIn(CONSTANT_NAME, self.sources[name]); check_label(self.sources[name], obj, label_id)

    def test_role_enum_semantics_are_pinned(self):
        self.assertEqual(ALERT_MESSAGE_ROLE_VALUE, 8); self.assertEqual(ALERT_EVENT_VALUE, 2); self.assertNotEqual(ALERT_MESSAGE_ROLE_VALUE, ALERT_EVENT_VALUE)
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                block = label_block(self.sources[name], obj); self.assertEqual(block.count(ROLE_LINE), 1)
                self.assertIsNone(
                    re.search(r"Accessible\.role:\s*Accessible\.Alert\b", block))

    def test_alertmessage_role_and_empty_ignored_on_every_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                block = label_block(self.sources[name], obj); self.assertIn(ROLE_LINE, block); self.assertNotIn("Accessible.role: Accessible.Alert\n", block); self.assertIn('Accessible.ignored: %s.text === ""' % label_id, block)

    def test_guarded_announcement_on_every_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                check_label(self.sources[name], obj, label_id)

    def test_cpp_announce_bridge_is_qt_version_guarded(self):
        check_main(self.main_src)
        self.assertNotIn("#if QT_VERSION >= QT_VERSION_CHECK(6, 9, 0)", self.main_src)

    def test_exactly_one_announcement_for_new_nonempty_status(self):
        eqs(self, (lambda: announce_decision('', 'Launching Files', True), lambda: ['Accessible.announce'])); eqs(self, (lambda: announce_decision('', 'Launching Files', False), lambda: ['QAccessibleEvent']))
        for native in (True, False):
            with self.subTest(native=native):
                self.assertEqual(announce_decision("", "", native), []); self.assertEqual(announce_decision("Ready", "Ready", native), []); self.assertEqual(announce_decision("Ready", "   ", native), [])
                self.assertEqual(announce_decision("", "Ready", native,
                                                  ready=False), [])
        with self.assertRaises(AssertionError):
            announce_decision(None, "Ready", True)

    def test_negative_control_init_announce_fails(self):
        raw = self.sources['NotificationCenter.qml']; hostile = raw.replace('if (text === "" || !a11yAnnounceReady)', 'if (text === "")', 1); self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyNotificationDisclosure", "disclosure")

    def test_negative_control_constant_name_fails(self):
        raw = self.sources['PreviewWindow.qml']; hostile = raw.replace('Accessible.name: fileManagerStatusLabel.text', CONSTANT_NAME, 1); self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyFileManagerStatus", "fileManagerStatusLabel")

    def test_negative_control_wrong_alert_enum_fails(self):
        raw = self.sources["PreviewWindow.qml"]; hostile = raw.replace(ROLE_LINE, "Accessible.role: Accessible.Alert", 1); self.assertNotEqual(hostile, raw); self.assertEqual(hostile.count("Accessible.role: Accessible.Alert"), 1)
        self.assertEqual(ALERT_MESSAGE_ROLE_VALUE, 8)   # AlertMessage role
        self.assertEqual(ALERT_EVENT_VALUE, 2)          # Alert C++ event
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyFileManagerStatus", "fileManagerStatusLabel")

    def test_negative_control_removed_announce_fails(self):
        raw = self.sources['LauncherOverlay.qml']; hostile = re.sub(ANNOUNCE_BEGIN + '.*?' + ANNOUNCE_END, '', raw, flags=re.DOTALL); self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyLauncherStatus", "footer")

    def test_negative_control_visual_text_change_fails(self):
        raw = self.sources["SettingsPanel.qml"]
        # The panel is token-only after the theme work, so the probe moves a
        # token reference instead of a literal that no longer exists.
        hostile = raw.replace('color: focusTheme.messageText', 'color: focusTheme.muted', 1); self.assertNotEqual(hostile, raw); self.assertNotEqual(hashlib.sha256(visual_projection(hostile).encode('utf-8')).hexdigest(), BASE_VISUAL_PROJECTION_SHA256['SettingsPanel.qml'])

    def test_negative_control_unguarded_announce_fails(self):
        raw = self.sources["QuickControlsOverlay.qml"]; hostile = raw.replace(NATIVE_GUARD, "true", 1); self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyQuickControlsMessage", "message")

    def test_negative_control_cpp_guard_removal_fails(self):
        guard = "#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)"
        for hostile_guard in ("#if 1",
                              "#if QT_VERSION >= QT_VERSION_CHECK(6, 9, 0)"):
            with self.subTest(guard=hostile_guard):
                hostile = self.main_src.replace(guard, hostile_guard, 1); self.assertNotEqual(hostile, self.main_src)
                with self.assertRaises(AssertionError):
                    check_main(hostile)


if __name__ == "__main__":
    unittest.main()
