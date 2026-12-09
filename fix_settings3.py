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


edit("prototype/classic/QuickControlsOverlay.qml", [])  # no-op, keeps editor honest

edit("prototype/classic/SettingsPanel.qml", [(
    """            var adapter = hostStatusAdapter()
            if (adapter !== null) {
                var powerView = null
                try {
                    powerView = adapter.view("power")
                } catch (error) {
                    return ""
                }
                if (powerView && typeof powerView === "object"
                        && powerView.domain === "power") {
                    var state = powerStatusLabel(powerView.status)
                    if (state === "" || powerView.status_label !== state)
                        return ""
                    if (boundedPercent(powerView.detail_value))
                        state += " · " + powerView.detail_value + "%"
                    return state
                }
            }""",
    """            var adapter = hostStatusAdapter()
            if (adapter !== null) {
                var view = null
                try {
                    view = adapter.view("power")
                } catch (error) {
                    return ""
                }
                if (view && typeof view === "object"
                        && view.domain === "power") {
                    var label = powerStatusLabel(view.status)
                    if (label === "" || view.status_label !== label)
                        return ""
                    var value = view.detail_value
                    if (view.detail_kind === "battery" && boundedPercent(value))
                        return label + " · " + value + "%"
                    return label
                }
            }""",
)])

edit("tests/test_c100_state_reachability_wiring.py", [(
    """    def test_the_four_settings_sentences_have_no_reader_here(self):
        for state, sentence in SETTINGS_SENTENCES.items():
            with self.subTest(state=state):
                self.assertNotIn(
                    sentence, PANEL,
                    "the sentence for %r now exists in the panel; reachability "
                    "must be proven, not assumed" % state)""",
    """    def test_the_four_settings_sentences_now_have_a_reader(self):
        # #1044 lands the read-only rows, so each sentence exists in the panel
        # *and* the function that returns it exists. Existence alone is not
        # reachability: tests/test_c100_cross_panel_sentences.py drives
        # hostStateSentence() for every domain and every no-status cause and
        # compares the result with the quick-controls panel, which is the
        # driver whose assertion is false with the state off.
        self.assertTrue(panel_has_status_sentence(),
                        "the four sentences need the function that returns them")
        for state, sentence in SETTINGS_SENTENCES.items():
            with self.subTest(state=state):
                self.assertIn(
                    sentence, PANEL,
                    "the sentence for %r is missing from the panel that now "
                    "renders the read-only rows" % state)""",
)])
