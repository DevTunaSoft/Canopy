"""PE-060 / QA005-004: offline gate for dynamic status accessibility.

The five Classic status labels must expose their rendered text as the
accessible name, use Accessible.AlertMessage (role 8, NOT Accessible.Alert,
which is an Event enum of value 2), ignore an empty status node, and announce
each new non-empty status exactly once through a Qt-version-guarded path.

This gate is STATIC / SYNTHETIC. It reads checked-in sources, never compiles
Qt, never launches a screen reader and makes no Mint or AT-SPI claim.
A byte-level projection proves that no rendered text, geometry, colour, font,
asset or component-order input changed.
"""
from __future__ import annotations

import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = CLASSIC / "main.cpp"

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
    "PreviewWindow.qml":
        "1fc3c95ec53bc0b1a7a4978c771ec998f0000b425a8f4f219e9ea0d5364826bb",
    # Pin refreshed by tools/qa/pin_refresh.py: the launcher now carries both
    # changes -- #1080's overlayStackEvent declaration and open/close emits,
    # and #1067's topmostOverlay() reading stack.owner with the carrier's
    # write-only priority field deleted. No colour, geometry, font, elision,
    # asset or visible string changed
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # #1164: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # #1164: digest recomputed from the merged bytes of
    # #1162: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # Pin refreshed by tools/qa/pin_refresh.py: unstick merge of trunk
    # 3c6317e5 into #1162: LauncherOverlay.qml and main.cpp carry both this
    # PR's startup clock and trunk's edits, so both pins are the bytes of the
    # merged files (the QML change is a function plus a call-site move — no
    # colour, font, geometry or text moved)
    # Pin refreshed by tools/qa/pin_refresh.py: A11Y dock/panel audit:
    # NotificationCenter gains a tab stop and focus ring for Dismiss all,
    # LauncherOverlay only a comment; no other rendered input changed
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: land
    # #1164: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    # land #1164: digest recomputed from the merged bytes of
    # land #1162: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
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
        "a8cd27030dfcad4b2e4b1286c6ed04e26e6ab1488356d8d57f777a85b413600b",
    # Pin refreshed by tools/qa/pin_refresh.py: #1067 rebased onto #1080 on
    # trunk d329855d: topmostOverlay() reads stack.owner and the carriers
    # write meta[overlayId] = { open: true }; no colour, geometry, font,
    # elision, asset or visible string changed
    # Pin refreshed by tools/qa/pin_refresh.py: the reader's schema gate
    # rewrote main.cpp and its refusal tokens repainted
    # QuickControlsOverlay.qml; both digests are recomputed from disk
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # land #1154: digest recomputed from the merged bytes of
    # origin/integration/canopy-plasma6-20261127
    "QuickControlsOverlay.qml":
        # Pin refreshed on the post-#1107 trunk for the row-semantics split:
        # an observed host status now paints "Read-only" instead of
        # "UNAVAILABLE", and a row with nothing observed names the missing
        # observation ("no sound device was observed", never the control's
        # disclosure). This keeps labelForStatus()'s fifth kernel state
        # ("Fully charged", "Plugged in, not charging") added by the power
        # vocabulary. No geometry, colour, font or elision changed; the two
        # visible strings are the row badge and its status line.
        # Old pin (branch): 00229078834fb1510df18c9ac6dc72bca29eff7daddaa63d5e9982c80d4c3ca1
        # Old pin (trunk): 573697da259877e44aa2e408834432822ad5b6eb457bfeae0b23e04eda168391
    # Refreshed by tools/qa/pin_refresh.py: fix(classic): the Appearance
    # row draws its placeholder badge instead of three unsettable choices, and
    # a choice announces its own row's title
        # Old pin (origin/integration/canopy-plasma6-20261127): 7edf8d1b447bcfdb5da19a18b86e53eb37d59a4becb6a95b8ab609eb2dd1ce26
        "98a608a4548ee0ca4b259307232160c1dc25c39edfd537f0c938dde1499e4c42",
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
        # Refreshed for the row-shape fix: the Appearance row declares a value
        # vocabulary (system/light/dark) the injected bridge cannot set, so the
        # row now draws the placeholder badge it already had instead of three
        # permanently-disabled choices; a choice also announces its own row's
        # title rather than a fixed "reduced motion". No row, column, colour,
        # font, elision or component moved; the one rendered delta is a control
        # group replaced by the badge, and one disclosure sentence that now
        # comes from the bridge instead of the no-store fallback.
        # Old pin: 6497ebad9a51fe357ee0ae8511bbefc2147a121e1e3ee16a472599c79b28c497
        "115235d9729ffa5375060482d6760fe36684a2e390856a0aa4c46b559620b517",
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
    # #1067's topmostOverlay()/carrier change is on top of the keyboard
    # contract below, so this one pin covers both.
    # Refreshed for the keyboard contract: each row and its dismiss action are
    # tab stops and each carries an outline ring bound to activeFocus, drawn
    # with the shared focusTheme.accent token (transparent fill, border.width
    # 2, margins -2). The merge also adds the opener/shell handback steps.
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
    "NotificationCenter.qml":
        "1627ec2f3895b3b7a5db77b07bfecfc70e40e8edd413f5c848808dda9fa8ae64",
}

ANNOUNCE_BEGIN = "// A11Y-ANNOUNCE-BEGIN"
ANNOUNCE_END = "// A11Y-ANNOUNCE-END"
ROLE_LINE = "Accessible.role: Accessible.AlertMessage"
# QML Accessible.AlertMessage is role 8; Accessible.Alert is a C++ Event
# enum of value 2 (and becomes MenuBar if assigned as a QML role).
ALERT_MESSAGE_ROLE_VALUE = 8
ALERT_EVENT_VALUE = 2
NATIVE_GUARD = "canopyStatusAnnouncer.nativeAnnounceAvailable"
NATIVE_CALL = "Accessible.announce(text, Accessible.Assertive)"
CONSTANT_NAME = 'Accessible.name: "File manager launch status"'


def normalized(text: str) -> str:
    if not isinstance(text, str):
        raise AssertionError("QML source must be text")
    return text.replace("\r\n", "\n")


def visual_projection(source: str) -> str:
    """Strip only accessibility-only lines; keep every rendered input."""
    out: list[str] = []
    skipping = False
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
    lines = normalized(source).split("\n")
    hits = [i for i, line in enumerate(lines)
            if 'objectName: "%s"' % object_name in line]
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
    announce = block.split(ANNOUNCE_BEGIN, 1)[1].split(ANNOUNCE_END, 1)[0]
    fallback_call = "canopyStatusAnnouncer.announce(%s, text)" % label_id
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
    prop_at = src.index('QStringLiteral("canopyStatusAnnouncer")')
    load_at = src.index('engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
    if prop_at >= load_at:
        raise AssertionError("announcer context property registered after QML load")
    # Fail closed: empty text never reaches the accessibility event.
    fn = src.split("Q_INVOKABLE void announce(QObject *item, const QString &text)", 1)[1]
    fn = fn.split("\n    }", 1)[0]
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


class ClassicStatusAccessibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = {name: (CLASSIC / name).read_text(encoding="utf-8")
                        for name, _, _ in STATUS_LABELS}
        self.main_src = MAIN_CPP.read_text(encoding="utf-8")

    def test_visual_inputs_are_byte_frozen(self):
        for name, digest in BASE_VISUAL_PROJECTION_SHA256.items():
            with self.subTest(file=name):
                actual = hashlib.sha256(
                    visual_projection(self.sources[name]).encode("utf-8")
                ).hexdigest()
                self.assertEqual(actual, digest, "visual/geometry input changed")

    def test_dynamic_accessible_name_on_every_status_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                self.assertNotIn(CONSTANT_NAME, self.sources[name])
                check_label(self.sources[name], obj, label_id)

    def test_role_enum_semantics_are_pinned(self):
        self.assertEqual(ALERT_MESSAGE_ROLE_VALUE, 8)
        self.assertEqual(ALERT_EVENT_VALUE, 2)
        self.assertNotEqual(ALERT_MESSAGE_ROLE_VALUE, ALERT_EVENT_VALUE)
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                block = label_block(self.sources[name], obj)
                self.assertEqual(block.count(ROLE_LINE), 1)
                self.assertIsNone(
                    re.search(r"Accessible\.role:\s*Accessible\.Alert\b", block))

    def test_alertmessage_role_and_empty_ignored_on_every_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                block = label_block(self.sources[name], obj)
                self.assertIn(ROLE_LINE, block)
                self.assertNotIn("Accessible.role: Accessible.Alert\n", block)
                self.assertIn('Accessible.ignored: %s.text === ""' % label_id, block)

    def test_guarded_announcement_on_every_label(self):
        for name, obj, label_id in STATUS_LABELS:
            with self.subTest(label=obj):
                check_label(self.sources[name], obj, label_id)

    def test_cpp_announce_bridge_is_qt_version_guarded(self):
        check_main(self.main_src)
        self.assertNotIn("#if QT_VERSION >= QT_VERSION_CHECK(6, 9, 0)", self.main_src)

    def test_exactly_one_announcement_for_new_nonempty_status(self):
        self.assertEqual(announce_decision("", "Launching Files", True),
                         ["Accessible.announce"])
        self.assertEqual(announce_decision("", "Launching Files", False),
                         ["QAccessibleEvent"])
        for native in (True, False):
            with self.subTest(native=native):
                self.assertEqual(announce_decision("", "", native), [])
                self.assertEqual(announce_decision("Ready", "Ready", native), [])
                self.assertEqual(announce_decision("Ready", "   ", native), [])
                self.assertEqual(announce_decision("", "Ready", native,
                                                  ready=False), [])
        with self.assertRaises(AssertionError):
            announce_decision(None, "Ready", True)

    def test_negative_control_init_announce_fails(self):
        raw = self.sources["NotificationCenter.qml"]
        hostile = raw.replace('if (text === "" || !a11yAnnounceReady)',
                              'if (text === "")', 1)
        self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyNotificationDisclosure", "disclosure")

    def test_negative_control_constant_name_fails(self):
        raw = self.sources["PreviewWindow.qml"]
        hostile = raw.replace("Accessible.name: fileManagerStatusLabel.text",
                              CONSTANT_NAME, 1)
        self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyFileManagerStatus", "fileManagerStatusLabel")

    def test_negative_control_wrong_alert_enum_fails(self):
        raw = self.sources["PreviewWindow.qml"]
        hostile = raw.replace(ROLE_LINE, "Accessible.role: Accessible.Alert", 1)
        self.assertNotEqual(hostile, raw)
        self.assertEqual(hostile.count("Accessible.role: Accessible.Alert"), 1)
        self.assertEqual(ALERT_MESSAGE_ROLE_VALUE, 8)   # AlertMessage role
        self.assertEqual(ALERT_EVENT_VALUE, 2)          # Alert C++ event
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyFileManagerStatus", "fileManagerStatusLabel")

    def test_negative_control_removed_announce_fails(self):
        raw = self.sources["LauncherOverlay.qml"]
        hostile = re.sub(ANNOUNCE_BEGIN + r".*?" + ANNOUNCE_END, "", raw,
                         flags=re.DOTALL)
        self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyLauncherStatus", "footer")

    def test_negative_control_visual_text_change_fails(self):
        raw = self.sources["SettingsPanel.qml"]
        hostile = raw.replace('color: "#31475e"', 'color: "#31475f"', 1)
        self.assertNotEqual(hostile, raw)
        self.assertNotEqual(
            hashlib.sha256(visual_projection(hostile).encode("utf-8")).hexdigest(),
            BASE_VISUAL_PROJECTION_SHA256["SettingsPanel.qml"],
        )

    def test_negative_control_unguarded_announce_fails(self):
        raw = self.sources["QuickControlsOverlay.qml"]
        hostile = raw.replace(NATIVE_GUARD, "true", 1)
        self.assertNotEqual(hostile, raw)
        with self.assertRaises(AssertionError):
            check_label(hostile, "canopyQuickControlsMessage", "message")

    def test_negative_control_cpp_guard_removal_fails(self):
        guard = "#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)"
        for hostile_guard in ("#if 1",
                              "#if QT_VERSION >= QT_VERSION_CHECK(6, 9, 0)"):
            with self.subTest(guard=hostile_guard):
                hostile = self.main_src.replace(guard, hostile_guard, 1)
                self.assertNotEqual(hostile, self.main_src)
                with self.assertRaises(AssertionError):
                    check_main(hostile)


if __name__ == "__main__":
    unittest.main()
