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


edit("prototype/classic/SettingsPanel.qml", [(
    """                    var value = view.detail_value
                    if (view.detail_kind === "battery" && boundedPercent(value))
                        return label + " · " + value + "%"
                    return label""",
    """                    var value = view.detail_value
                    if (view.detail_kind === "battery"
                            && typeof value === "number"
                            && value >= 0 && value <= 100
                            && Math.floor(value) === value)
                        return label + " · " + value + "%"
                    return label""",
)])

edit("tests/test_c100_settings_host_status_rows.py", [(
    """    def test_absent_and_unreadable_are_different_sentences(self):
        absent = ('"Unavailable — no host status source is connected"')
        unreadable = ('"Unavailable — host status could not be read"')
        self.assertIn(absent, self.qml)
        self.assertIn(unreadable, self.qml)
        self.assertNotEqual(absent, unreadable)
        block = function_block(self.qml, "hostStateSentence")
        self.assertIn("if (reading.state === hostStateAbsent)", block)
        self.assertIn("if (reading.state === hostStateUnreadable)", block)
        self.assertIn("return hostStatusAbsent", block)
        self.assertIn("return hostStatusUnreadable", block)""",
    """    def test_absent_and_unreadable_are_different_sentences(self):
        # Two different failures, two different words: nothing is registered
        # (absent) versus a registered probe that answered with nothing usable
        # (unreadable). Only the first is a sentence of its own; an unreadable
        # reading names the observation that is missing, the same sentence
        # quick controls builds for the same reading, so the two panels cannot
        # describe one probe two ways. The second word stays the vocabulary's
        # name for the no-usable-reading case (and the unreported fallback).
        absent = ('"Unavailable — no host status source is connected"')
        unreadable = ('"Unavailable — host status could not be read"')
        self.assertIn(absent, self.qml)
        self.assertIn(unreadable, self.qml)
        self.assertNotEqual(absent, unreadable)
        block = function_block(self.qml, "hostStateSentence")
        self.assertIn("if (reading.state === hostStateAbsent)", block)
        self.assertIn("return hostStatusAbsent", block)
        self.assertIn("return hostUnreportedSentence(key)", block)
        fallback = function_block(self.qml, "hostUnreportedSentence")
        self.assertIn("return hostStatusUnreadable", fallback)""",
)])

edit("tests/test_c100_status_contract_consumers.py", [(
    """    def test_settings_reads_host_status_only_for_the_power_row(self):
        settings = load_panels()["settings"]
        self.assertNotIn("trustedView", settings)
        # #1107 (c472cb1b) gave the Power row a real host observation, so this
        # panel now reads the host-status adapter too. The read stays bounded:
        # one key, and the sentence still refuses any token it cannot label.
        self.assertIn("canopyHostStatus", settings)
        self.assertIn('if (key !== "power")', settings)
        self.assertIn("function powerStatusLabel(status)", settings)""",
    """    def test_settings_reads_host_status_through_the_bounded_adapter(self):
        settings = load_panels()["settings"]
        self.assertNotIn("trustedView", settings)
        # #1044 extends the single Power observation (#1107) to the four
        # read-only rows. The read stays bounded: one adapter, one view per
        # key, and the Power token still has to match a label the vocabulary
        # published. No second state source and no control is attached.
        self.assertIn("canopyHostStatus", settings)
        self.assertIn("function hostReading(key)", settings)
        self.assertIn("function powerStatusLabel(status)", settings)
        self.assertIn('view.status_label !== label', settings)""",
)])
