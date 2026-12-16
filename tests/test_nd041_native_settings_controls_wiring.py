'ND-041: behavioural wiring of merged pure contracts into Classic panels.\n\nStatic, source-level gates for the two owned QML panels. They prove that the\nregistered host controllers are consumed through a bounded, fail-closed view\ngate, that no polling/transport/second service is introduced, and that the\nrendered visual half of both panels is byte-identical to the integration tip.\n\nSYNTHETIC / NOT_RUN: no Qt compilation, desktop session, native device read or\nMint acceptance is claimed here.\n'; from __future__ import annotations
from tests.pr876_assert_support import eqs, eqs3, ins, ins3, trues, trues2

import hashlib; import unittest; from pathlib import Path

from canopy_features.accessibility import reduced_motion_contract; from canopy_features.settings.persisted_preferences import KEYS; from canopy_features.system.quick_controls_state import DISCLOSURES, STATUS_LABELS; from tests.qml_source_support import code_without_comment_lines, function_block, normalized

ROOT = Path(__file__).resolve().parents[1]; CLASSIC = ROOT / "prototype" / "classic"; SETTINGS = CLASSIC / "SettingsPanel.qml"; OVERLAY = CLASSIC / "QuickControlsOverlay.qml"

# SHA-256 of every byte from the first `visible: opened` line to EOF for the
# owned QML blobs at PR head 395cced2c2be3bf91e7b9f113754d26638b43287
# (unchanged by the remediation commit). The only byte delta from the base
# pins (38f1cf15… / 257e00bb…) is `Accessible.*` name/description lines added
# below the boundary by the owned a11y change; no geometry, colour, font,
# object name, label or component-order line changed. The complementary
# rendered-input projection (all `Accessible.*` lines removed) stays byte
# frozen and is pinned by tests/test_classic_status_a11y.py and by
# scratch/native_a11y_qml/verify_owned_a11y_qml.py. Test-only sync; no
# visual source was edited here.
RENDERED_VISUAL_SHA256 = {
    # Pin refreshed for the power vocabulary: the no-options badge now reads
    # rowBadgeFor(modelData), so a Row that carries a real host observation
    # says "Read-only" instead of "Unavailable". Geometry, colours, fonts and
    # component order are unchanged.
    # Old pin: adde7e81b3ef5f5ed5a49836c840a4ea9e2bce3699aea20c886a1e3e0b55b6c7
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: merge of
    # trunk dbae33e4 into the refusal-truth branch: digest recomputed from the
    # merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Refusal sentences in the
    # pinned QML panels and main.cpp now derive from the launcher's own
    # Refusal answer; only user-visible failure text and its comments changed,
    # no geometry, colour or layout.
    # Refreshed for the row-shape fix: see tests/test_classic_status_a11y.py;
    # the rendered half's one delta is the Appearance row's choices replaced by
    # its badge and the choice announcement naming its own row.
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # merge of trunk dbae33e4 into the refusal-truth branch: digest recomputed
    # from the merged bytes
    # Pin conflict comments merged by tools/qa/pin_merge_resolve.py: union
    # merge of trunk host-status rows and the branch theme helpers; digests
    # recomputed from merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: Theme apply rebased onto
    # e4a3e273: SettingsPanel.qml gains the Appearance row and Theme tokens
    # while keeping trunk's keyboard, row announcement and power row;
    # Theme.qml adds the light/dark palettes and reduced-motion router
    # Pin refreshed by tools/qa/pin_refresh.py: #752's five Accessible.name
    # additions on SettingsPanel.qml and the union merge with trunk change the
    # two rendered-visual digests; no colour, geometry, font, elision or
    # component order moved
    # Pin resolved from a merge conflict by tools/qa/pin_merge_resolve.py:
    # union merge of trunk host-status rows and the branch theme helpers;
    # digests recomputed from merged bytes
    # Pin refreshed by tools/qa/pin_refresh.py: T-CDX12 small-window scroll
    # guards changed only rendered scroll-affordance source in three QML
    # files; no approved artwork, colour, font, elision, pinned copy or
    # geometry token moved
    "SettingsPanel.qml":
        # Merged 2026-12-09 (#752 rebased): five Accessible.name additions on
        # SettingsPanel.qml (subheading, row title, option button, unavailable
        # button, Open system Settings button). No colour, geometry, font,
        # elision or component order moved.
        # Old pin (HEAD, pre-merge): e5520ba7705c453014148cc98d36f3a71e725f65f68150b644adca6d2dc2c1c5
        # Merged with the post-#1114 trunk: the no-options badge now reads
        # rowBadgeFor(modelData) through rowBadgeText(), so a Row that carries a
        # real host observation says "Read-only" instead of "Unavailable" and
        # the visible word cannot drift from the announced one. Geometry,
        # colours, fonts and component order are unchanged.
        # Old pin (branch, power vocabulary):
        # 220c1ffd0d0da28b3a1720c02e19ebbfd898bb2cb75a2ef048843c0efc83cad8
        # Old pin (trunk, keyboard/focus-ring half):
        # 213f35d2638fe52b03baaa435c5f1f78cbf069af4f12378e5011aaa6a2e8607b
        # Old pin (HEAD): b82c5e666d03ab33a5a9992d0ee067a20879187d2b3fc34fbdf36deeb1519555
        # Old pin (origin/integration/canopy-plasma6-20261127): fdaca09c3ed3422363edf1ad86ac89481338ab3c92fc42e3dd048095f3fcd795
        # Pin refreshed for the cross-panel sentence reconciliation (#1044)
        # merged with #752's secondary-label names: the settings row's status
        # line no longer repeats the badge word, the sound row carries its
        # bounded volume detail, and the row title stays `Accessible.ignored`
        # because the row already announces its composed name. No colour,
        # geometry, font, object name or component order changed.
        # Old pin (HEAD): b4990c524f8de56917c64acbdbe8e9c9513bb641152af5e21d533f4144e26ba1
        # Old pin (origin/integration/canopy-plasma6-20261127): 13db6f0f08021e0de7c90f869fe48a667598490d7b9d77316afd805e3c57239f
        # RC32 repair: ScrollBar track no longer binds a second panelSurface
        # token; it uses focusTheme.controlSurface. Digest recomputed from
        # the repaired bytes; no row art, copy, geometry or font moved.
        # Old: db5136f441a58a37b07b8ae68c26bf9c6aaf316cb76a5890bcc3c843fe773631
        "9e913d42913da362f6b06629e651f2098d3f430d913b3d61a1cb4faaa46cdb8d",
    # Pin refreshed by tools/qa/pin_refresh.py: dead-QML sweep removed four
    # unused ids and one write-only property; no colour, geometry, font,
    # elision or visible string moved
    # Old pin (HEAD, pre-merge): 19349a4fdd952bc9a83d24ea644e5ea84dbd512ad9f2be1f76074c67dddcda0c
    # Pin refreshed by tools/qa/pin_refresh.py: #752's five Accessible.name
    # additions on SettingsPanel.qml and the union merge with trunk change the
    # two rendered-visual digests; no colour, geometry, font, elision or
    # component order moved
    # Pin refreshed by tools/qa/pin_refresh.py: QuickControlsOverlay.qml: #752
    # removes the duplicate Accessible.name/description on the per-domain
    # title and host-status labels; no colour, geometry, font, elision or
    # visible string moved
    # Pin refreshed by tools/qa/pin_refresh.py: QuickControlsOverlay.qml: #752
    # removes the duplicate Accessible.name/description on the per-domain
    # title, host-status and button content labels; no colour, geometry, font,
    # elision or visible string moved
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
        # Same reconciliation, quick-controls half, merged with #752's
        # removal of the duplicate per-domain names: the row's status line
        # names the missing observation and the composed accessible name is
        # joined with the em dash. Rendered text only.
        # RC32 repair: the new scroll affordance uses theme tokens instead of
        # three component-local colour literals; digest recomputed from the
        # repaired bytes; no row art, copy, geometry or font moved.
        # Old: 0ddad0119a8f0c532158ca3ce90ab0344fc073ab510e5e692a1042dea49a7c72
        # Old pin (HEAD): 1faf5e2be8176a1f847f57cc266d834a4c76fc9005e77258c12f2b02251f4a99
        # Old pin (origin/integration/canopy-plasma6-20261127): eeb6e0153891021b90147ef2fcc63ac0bdb91518d18ef262e6efff648765d543
        "dc7651ed27897263659375320709fd4e6a427b279a94b6017b56a329ac093f2d",
}

FORBIDDEN = (
    "Timer {", "setInterval", "setTimeout", "Qt.createQmlObject",
    "LocalStorage", "NetworkRequest", "XmlHttp", "Qt.openUrlExternally",
    "QProcess", "Process {", "socket", "dbus", "systemd", "pkexec", "sudo ",
)


def rendered_visual_half(source: str) -> str:
    lines = normalized(source).split("\n")
    for index, line in enumerate(lines):
        if line.strip() == "visible: opened":
            return "\n".join(lines[index:])
    raise AssertionError("no rendered visual boundary")


class RenderedVisualLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = normalized(SETTINGS.read_text(encoding="utf-8")); cls.overlay = normalized(OVERLAY.read_text(encoding="utf-8"))

    def test_rendered_halves_are_byte_identical_to_base_tip(self):
        for name, source in (("SettingsPanel.qml", self.settings),
                             ("QuickControlsOverlay.qml", self.overlay)):
            with self.subTest(file=name):
                digest = hashlib.sha256(rendered_visual_half(source).encode('utf-8')).hexdigest(); self.assertEqual(digest, RENDERED_VISUAL_SHA256[name])

    def test_only_state_binding_lives_above_visual_boundary(self):
        for name, source in (("SettingsPanel.qml", self.settings),
                             ("QuickControlsOverlay.qml", self.overlay)):
            with self.subTest(file=name):
                self.assertIn("visible: opened", source)


class SettingsWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qml = normalized(SETTINGS.read_text(encoding="utf-8"))

    def test_registered_context_controller_is_a_read_only_fallback(self):
        for marker in (
                "property var controller: null",
                "function trustedController(candidate)",
                "function preferencesController()",
                'typeof canopySettingsPreferences !== "undefined"',
                "var adapter = preferencesController()",
                "preferencesController().setPreference(key, value)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.qml)
        # The injected controller stays first; no second store is constructed.
        self.assertLess(self.qml.index("var injected = trustedController(controller)"),
                        self.qml.index('typeof canopySettingsPreferences'))

    def test_trusted_view_is_bounded_and_fail_closed(self):
        for marker in (
                "try {", "} catch (error) {", "supplied.title.length <= 64",
                "supplied.value.length <= 16",
                "supplied.disclosure.length <= 128",
                "supplied.source.length <= 64",
                "supplied.value === \"\"",
                "return fallbackView(key)",
                '"Unavailable — no persisted preference store"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.qml)

    def test_key_order_and_value_domain_come_from_merged_contracts(self):
        ins(self, (lambda: 'readonly property var keys: [\n        ' + ', '.join(('"%s"' % key for key in list(KEYS)[:4])), lambda: self.qml)); eqs(self, (lambda: list(KEYS), lambda: ['reduced_motion', 'network', 'audio', 'power', 'session', 'shell_pack', 'notifications', 'theme'])); block = function_block(self.qml, 'allowedValues')
        for value in reduced_motion_contract.PREFERENCES:
            self.assertIn('"%s"' % value, block)
        self.assertIn('key === "reduced_motion"', block)

    def test_no_polling_transport_or_privileged_write(self):
        for forbidden in FORBIDDEN:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code_without_comment_lines(self.qml))


class QuickControlsWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qml = normalized(OVERLAY.read_text(encoding="utf-8"))

    def test_registered_host_state_is_a_read_only_fallback(self):
        for marker in (
                "property var hostState: null",
                "property var controller: null",
                "property var actionBridge: null",
                "function trustedAdapter(candidate)",
                "var supplied = trustedView(domain, hostState)",
                'typeof canopyHostState !== "undefined"',
                "supplied = trustedView(domain, canopyHostState)",
                "supplied = trustedView(domain, controller)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.qml)
        self.assertLess(self.qml.index('var supplied = trustedView(domain, hostState)'), self.qml.index('trustedView(domain, canopyHostState)')); self.assertLess(self.qml.index('trustedView(domain, canopyHostState)'), self.qml.index('trustedView(domain, controller)'))

    def test_view_gate_validates_the_whole_merged_view_contract(self):
        for marker in (
                "supplied.domain !== domain",
                "knownStatus(domain, supplied.status)",
                "supplied.status_label !== labelForStatus(supplied.status)",
                "typeof supplied.source !== \"string\"",
                "/^[a-z0-9_.:-]*$/.test(supplied.source)",
                "typeof supplied.observed !== \"boolean\"",
                'supplied.availability !== "AVAILABLE"',
                "!trustedDecision(supplied.control)",
                "!trustedDecision(supplied.settings)",
                "trustedDecision(decision)",
                "return fallbackView(domain)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.qml)

    def test_fixed_labels_and_disclosures_match_the_pure_contract(self):
        labels = function_block(self.qml, "labelForStatus")
        for label in STATUS_LABELS.values():
            with self.subTest(label=label):
                self.assertIn('return "%s"' % label, labels)
        disclosures = function_block(self.qml, "disclosureForReason")
        for disclosure in DISCLOSURES.values():
            with self.subTest(disclosure=disclosure):
                self.assertIn(disclosure, disclosures)

    def test_no_polling_transport_or_privileged_action_change(self):
        for forbidden in FORBIDDEN:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code_without_comment_lines(self.qml))
        actions = function_block(self.qml, "actionFor")
        for action in ("toggle_wifi", "toggle_mute", "suspend", "lock"):
            self.assertIn('return "%s"' % action, actions)
        self.assertIn("return !!(view.control && view.control.allowed\n"
                      "                  && actionBridge && typeof actionBridge.request",
                      self.qml)


if __name__ == "__main__":
    unittest.main()
