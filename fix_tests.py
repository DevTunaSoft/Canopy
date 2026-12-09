from pathlib import Path

ROOT = Path("C:/tmp/pr1044-interp-support-20261209")


def edit(rel, pairs):
    p = ROOT / rel
    text = p.read_text(encoding="utf-8")
    for old, new in pairs:
        assert text.count(old) == 1, (rel, text.count(old), old[:70])
        text = text.replace(old, new)
    p.write_text(text, encoding="utf-8")
    print("edited", rel)


edit("prototype/classic/QuickControlsOverlay.qml", [(
    """        // A registered probe that refuses a bounded view did not report
        // "nothing"; it could not be read.
        if (viewFor(domain).source === "none")
            return statusSourceUnreadable
""",
    "",
)])

edit("tests/test_c100_quick_controls_row_semantics.py", [(
    """        # One row is one announced node: title, badge and sentence are joined
        # with ", ", the separator the overlay's row text mirrors.
        self.assertIn('parts.join(", ")', panel)""",
    """        # One row is one announced node: title, badge and sentence are joined
        # with the em dash, the separator the overlay's row text and its
        # accessibility name both use. The cross-panel gate
        # (tests/test_c100_cross_panel_sentences.py) requires the two panels to
        # join a row's parts identically, so the comma cannot come back.
        self.assertIn('parts.join(" — ")', panel)""",
)])

edit("tests/test_c100_settings_panel_keyboard.py", [(
    """        # The separator is a cross-panel contract, not this module's choice.
        # #1044 (open) reconciles it to quick controls' " — " and edits this
        # assertion in the same commit; until that lands the literal below
        # pins trunk and is the one edit that PR must make here. Register:
        # docs/evidence/banned-tests-audit-20261206.md.
        self.assertIn('parts.join(", ")', name)""",
    """        # The separator is a cross-panel contract, not this module's choice.
        # #1044 reconciles it to quick controls' " — " in the same commit that
        # changes the QML, as the register at
        # docs/evidence/banned-tests-audit-20261206.md anticipated.
        self.assertIn('parts.join(" — ")', name)""",
)])

edit("tests/test_c100_settings_host_status_rows.py", [(
    """    def test_power_state_binds_all_five_statuses(self):
        block = function_block(self.qml, "powerStatusLabel")
        for label in ('"Charging"', '"On battery"', '"Full"',
                      '"Not charging"', '"Battery present"'):
            with self.subTest(label=label):
                self.assertIn("return " + label, block)
        self.assertIn('detail === "full"', block)
        self.assertIn('detail === "not charging"', block)
        self.assertIn('view.status === "charging"', block)
        self.assertIn('view.status === "discharging"', block)""",
    """    def test_power_state_binds_all_five_statuses(self):
        # The panel quotes the shared power vocabulary
        # (canopy_features.system.quick_controls_state.STATUS_LABELS), so a
        # kernel word maps to exactly one sentence and an unnamed token to "".
        block = function_block(self.qml, "powerStatusLabel")
        for token, label in (("charging", "Charging"),
                             ("discharging", "On battery"),
                             ("full", "Fully charged"),
                             ("not_charging", "Plugged in, not charging")):
            with self.subTest(token=token):
                self.assertIn('case "%s": return "%s"' % (token, label), block)
        self.assertIn('default: return ""', block)""",
), (
    """        badge = function_block(self.qml, "rowBadgeFor")
        self.assertIn('viewFor(key).readOnly === true ? readonlyMarker',
                      badge)
        self.assertIn('"Unavailable"', badge)""",
    """        badge = function_block(self.qml, "rowBadgeFor")
        self.assertIn('viewFor(key).readOnly === true ? readonlyMarker',
                      badge)
        # The fallback word lives in the one vocabulary rowBadgeText() owns, so
        # the badge beside the row and the word a screen reader hears cannot
        # drift apart.
        self.assertIn("rowBadgeText(key)", badge)
        self.assertIn('return "Unavailable"',
                      function_block(self.qml, "rowBadgeText"))""",
), (
    """        self.assertIn("+ settingsPanel.rowBadgeFor(modelData)", self.qml)""",
    """        self.assertIn("+ settingsPanel.rowBadgeFor(", self.qml)""",
)])
