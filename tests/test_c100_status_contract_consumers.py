"""Every fact ``status_contracts`` publishes must have a panel reader.

The contract is a projection: it publishes six facts per domain and one
snapshot fact, and it renders nothing. A fact nobody reads is a row that looks
complete while showing nothing — the residue #1042 and #1044 both reported,
after audio volume detail had to be reconciled between two panels by hand.

This file is the gate. It enumerates the published facts from the live
contract, not from a copied list, and requires each one to be either

* read by a panel, with the exact source anchor proving the read, or
* declared in ``quick_controls_model.GATE_ONLY`` with a one-line reason and the
  gate that consumes it instead.

It also proves the gate fails when the contract gains a field nobody reads, and
it states the sibling risk: a panel gate reading a name the contract does not
publish, which is how the two panels drifted apart.

Lexical by design. This is a source check over QML text, not a render: it
cannot prove a binding evaluates, only that the declared read exists in the
named panel. The panel text is read here and passed into the audit, so the
production module stays free of I/O.
"""
from pathlib import Path
import unittest

from canopy_features.quick_controls import quick_controls_model as model
from canopy_features.quick_controls import status_contracts as contracts

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent

RECORD_FIELDS = ("domain", "status", "status_label", "observed",
                 "detail_kind", "detail_value")
EXPECTED_GATE_NAMES = frozenset({
    "availability", "control", "settings", "domain", "status",
    "status_label", "source", "observed", "detail_kind", "detail_value",
})


def load_panels():
    return {key: (REPO_ROOT / path).read_text(encoding="utf-8")
            for key, path in model.PANELS.items()}


def record(domain, status, kind=None, value=None):
    return contracts.StatusRecord(domain, status, kind, value)


def snapshot(*records, source="host-events"):
    return contracts.StatusSnapshot(source, records)


class PublishedContractTests(unittest.TestCase):
    """The enumeration comes from the contract itself, not a copied list."""

    def test_every_domain_publishes_the_same_six_facts(self):
        published = model.published_fields()
        self.assertEqual(tuple(published), contracts.DOMAINS)
        for domain, fields in published.items():
            with self.subTest(domain=domain):
                self.assertEqual(tuple(fields), RECORD_FIELDS)
                self.assertEqual(len(fields), 6)

    def test_snapshot_publishes_source_and_only_a_container(self):
        snapshot_dict = snapshot(
            record("audio", "unknown"),
            record("network", "unknown"),
            record("power", "unknown"),
        ).to_dict()
        self.assertEqual(tuple(snapshot_dict), ("source", "domains"))
        self.assertEqual(model.published_snapshot_fields(), ("source",))

    def test_every_published_field_is_declared(self):
        published = set()
        for fields in model.published_fields().values():
            published.update(fields)
        published.update(model.published_snapshot_fields())
        self.assertEqual(set(model.FACTS), published)
        self.assertEqual(set(model.GATE_ONLY) - published, set())
        self.assertEqual(set(model.GATE_ONLY) - set(model.FACTS), set())

    def test_declared_contract_audits_clean(self):
        report = model.audit(panel_sources=load_panels())
        self.assertEqual(dict(report["published"]),
                         {"audio": 6, "network": 6, "power": 6})
        self.assertEqual(report["snapshot"], 1)
        self.assertEqual(report["displayed"], 4)
        self.assertEqual(report["gate_only"],
                         ("domain", "source", "status_label"))

    def test_read_accessor_matches_every_published_fact(self):
        value = snapshot(
            record("audio", "muted", "volume", 42),
            record("network", "connected"),
            record("power", "charging"),
        )
        for domain in contracts.DOMAINS:
            entry = value.record(domain)
            raw = entry.to_dict()
            for field in RECORD_FIELDS:
                with self.subTest(domain=domain, field=field):
                    self.assertEqual(model.read(entry, field), raw[field])
        self.assertEqual(model.read(value, "source"), value.to_dict()["source"])

    def test_read_rejects_a_field_the_contract_does_not_publish(self):
        entry = record("audio", "muted", "volume", 42)
        with self.assertRaises(model.UnknownContractField) as caught:
            model.read(entry, "loudness")
        self.assertEqual(caught.exception.field, "loudness")


class DisplayReaderTests(unittest.TestCase):
    """Every non-excepted fact names a panel, an anchor and a visible effect."""

    def test_every_displayed_fact_names_one_panel_and_two_sentences(self):
        published = model.published_fields()
        for fields in published.values():
            for field in fields:
                if field in model.GATE_ONLY:
                    continue
                fact = model.FACTS[field]
                with self.subTest(field=field):
                    self.assertTrue(fact.readers)
                    for reader in fact.readers:
                        self.assertIn(reader.panel, model.PANELS)
                        self.assertTrue(reader.anchor)
                    self.assertTrue(fact.present.strip())
                    self.assertTrue(fact.absent.strip())
                    self.assertNotEqual(fact.present, fact.absent)

    def test_display_reader_anchors_exist_in_the_panel_they_name(self):
        panels = load_panels()
        for field, fact in model.FACTS.items():
            for reader in fact.readers:
                with self.subTest(field=field, panel=reader.panel):
                    self.assertIn(reader.anchor, panels[reader.panel])

    def test_displayed_facts_have_a_reader_today(self):
        panels = load_panels()
        for domain, fields in model.published_fields().items():
            for field in fields:
                if field in model.GATE_ONLY:
                    continue
                with self.subTest(domain=domain, field=field):
                    self.assertTrue(model.FACTS[field].readers)

    def test_status_is_displayed_through_the_token_label(self):
        fact = model.FACTS["status"]
        self.assertEqual([(r.panel, r.anchor) for r in fact.readers],
                         [("quick_controls",
                           "var label = labelForStatus(view.status)"),
                          ("settings",
                           "var label = powerStatusLabel(view.status)")])
        self.assertIn("unknown", fact.absent)


class AudioVolumeWorkedExampleTests(unittest.TestCase):
    """The field #1044 had to reconcile by hand, end to end."""

    def test_audio_volume_detail_is_read_by_kind_and_value(self):
        panels = load_panels()
        quick = panels["quick_controls"]
        self.assertEqual(model.FACTS["detail_kind"].readers[0].anchor,
                         "var kind = view.detail_kind")
        self.assertEqual(model.FACTS["detail_value"].readers[0].anchor,
                         "var value = view.detail_value")
        # The reader anchors sit in the sentence builder that renders the
        # volume clause, so the declared read is the one that reaches the row.
        body = model.gate_body(quick, "observedSentence")
        self.assertIn('kind === "volume" ? " · Volume "', body)
        self.assertIn('return label + prefix + value + "%"', body)
        self.assertIn("var kind = view.detail_kind", body)
        self.assertIn("var value = view.detail_value", body)

    def test_present_volume_changes_the_sentence_and_absent_does_not(self):
        with_volume = record("audio", "muted", "volume", 42)
        without = record("audio", "muted")
        self.assertEqual(model.read(with_volume, "detail_kind"), "volume")
        self.assertEqual(model.read(with_volume, "detail_value"), 42)
        self.assertIsNone(model.read(without, "detail_kind"))
        self.assertIsNone(model.read(without, "detail_value"))
        self.assertEqual(model.read(with_volume, "status"), "muted")
        self.assertEqual(model.read(without, "status"), "muted")

    def test_volume_zero_is_not_a_mute_fact(self):
        entry = record("audio", "unmuted", "volume", 0)
        self.assertTrue(model.read(entry, "observed"))
        self.assertEqual(model.read(entry, "status"), "unmuted")
        self.assertEqual(model.read(entry, "detail_value"), 0)

    def test_both_panels_read_the_detail_after_the_power_row(self):
        readers = {reader.panel
                   for field in ("detail_kind", "detail_value")
                   for reader in model.FACTS[field].readers}
        self.assertEqual(readers, {"quick_controls", "settings"})
        settings = load_panels()["settings"]
        self.assertIn("view.detail_kind", settings)
        self.assertIn("view.detail_value", settings)


class GateOnlyDeclarationTests(unittest.TestCase):
    """The declared unread list stays small and every entry is justified."""

    def test_gate_only_list_is_small(self):
        self.assertLessEqual(len(model.GATE_ONLY), 3)

    def test_every_gate_only_entry_is_published_and_justified(self):
        published = {}
        for domain, fields in model.published_fields().items():
            for field in fields:
                published.setdefault(field, []).append(domain)
        for field in model.published_snapshot_fields():
            published.setdefault(field, []).append("snapshot")
        panels = load_panels()
        for field, exception in model.GATE_ONLY.items():
            with self.subTest(field=field):
                self.assertIn(field, published)
                self.assertTrue(exception.reason.strip())
                self.assertLessEqual(len(exception.reason),
                                     model.MAX_REASON_CHARS)
                self.assertIn(exception.gate.anchor, panels[exception.gate.panel])
                self.assertFalse(model.FACTS[field].readers)

    def test_gate_only_entry_without_a_reason_is_rejected(self):
        declared = {**model.GATE_ONLY, "status_label": model.GateOnly(
            reason="   ", gate=model.GATE_ONLY["status_label"].gate)}
        with self.assertRaises(model.UnjustifiedException) as caught:
            model.audit(panel_sources=load_panels(), exceptions=declared)
        self.assertEqual(caught.exception.field, "status_label")

    def test_gate_only_entry_for_an_unpublished_field_is_rejected(self):
        declared = {**model.GATE_ONLY, "loudness": model.GateOnly(
            reason="synthetic field nobody publishes",
            gate=model.Reader("quick_controls", "supplied.domain !== domain"))}
        with self.assertRaises(model.StaleException) as caught:
            model.audit(panel_sources=load_panels(), exceptions=declared)
        self.assertEqual(caught.exception.field, "loudness")

    def test_gate_only_entry_may_not_also_claim_a_display_reader(self):
        declared = {**model.GATE_ONLY, "status": model.GateOnly(
            reason="contradiction: status is displayed",
            gate=model.GATE_ONLY["status_label"].gate)}
        with self.assertRaises(model.StaleException) as caught:
            model.audit(panel_sources=load_panels(), exceptions=declared)
        self.assertEqual(caught.exception.field, "status")

    def test_gate_only_anchor_must_exist_in_the_named_panel(self):
        declared = {**model.GATE_ONLY, "status_label": model.GateOnly(
            reason=model.GATE_ONLY["status_label"].reason,
            gate=model.Reader("quick_controls",
                              "supplied.status_label === supplied.status"))}
        with self.assertRaises(model.MissingReaderAnchor) as caught:
            model.audit(panel_sources=load_panels(), exceptions=declared)
        self.assertEqual(caught.exception.field, "status_label")


class SyntheticContractFieldTests(unittest.TestCase):
    """Prove the gate notices a field nobody reads, and only a reader saves it."""

    def test_a_contract_field_without_a_reader_fails_by_name(self):
        original = contracts.StatusRecord.to_dict

        def with_extra_field(entry):
            data = dict(original(entry))
            data["loudness"] = 0
            return data

        contracts.StatusRecord.to_dict = with_extra_field
        try:
            with self.assertRaises(model.UnreadContractField) as caught:
                model.audit(panel_sources=load_panels())
        finally:
            contracts.StatusRecord.to_dict = original
        self.assertEqual(caught.exception.field, "loudness")
        self.assertEqual(caught.exception.domains,
                         tuple(contracts.DOMAINS))
        self.assertIn("loudness", str(caught.exception))
        self.assertIn("audio", str(caught.exception))

    def test_the_same_field_passes_once_a_reader_is_declared(self):
        original = contracts.StatusRecord.to_dict

        def with_extra_field(entry):
            data = dict(original(entry))
            data["loudness"] = 0
            return data

        anchor = "supplied.loudness !== 0"
        panels = load_panels()
        panels["quick_controls"] = panels["quick_controls"].replace(
            'if (!supplied || typeof supplied !== "object"',
            f"if ({anchor} || !supplied || typeof supplied !== \"object\"", 1)
        facts = {**model.FACTS, "loudness": model.Fact(
            field="loudness", scope=model.RECORD,
            readers=(model.Reader("quick_controls", anchor),),
            present="a synthetic clause is rendered",
            absent="the synthetic clause is dropped")}
        contracts.StatusRecord.to_dict = with_extra_field
        try:
            report = model.audit(panel_sources=panels, facts=facts)
        finally:
            contracts.StatusRecord.to_dict = original
        self.assertEqual(dict(report["published"]),
                         {"audio": 7, "network": 7, "power": 7})

    def test_removing_the_only_reader_fails_by_name(self):
        facts = dict(model.FACTS)
        facts["detail_value"] = model.Fact(
            field="detail_value", scope=model.RECORD, readers=(),
            present="a value is shown", absent="no value is shown")
        with self.assertRaises(model.UnreadContractField) as caught:
            model.audit(panel_sources=load_panels(), facts=facts)
        self.assertEqual(caught.exception.field, "detail_value")
        self.assertEqual(caught.exception.domains, tuple(contracts.DOMAINS))

    def test_a_model_field_the_contract_does_not_publish_is_rejected(self):
        facts = {**model.FACTS, "brightness": model.Fact(
            field="brightness", scope=model.RECORD,
            readers=(model.Reader("quick_controls",
                                  "var kind = view.detail_kind"),),
            present="stale", absent="stale")}
        with self.assertRaises(model.UnknownContractField) as caught:
            model.audit(panel_sources=load_panels(), facts=facts)
        self.assertEqual(caught.exception.field, "brightness")


class SiblingRiskTests(unittest.TestCase):
    """A panel can read a name the contract never publishes.

    That is how the two panels drifted: the shell view carries
    ``availability``/``control``/``settings``, and a panel that reads a status
    name outside the contract sees a row the contract cannot describe.
    """

    def test_quick_controls_gate_names_are_all_accounted_for(self):
        panels = load_panels()
        live = model.gate_names(panels["quick_controls"], "trustedView")
        self.assertEqual(live, EXPECTED_GATE_NAMES)
        allowed = set(model.published_fields()["audio"])
        allowed |= set(model.published_snapshot_fields())
        allowed |= set(model.PANEL_ONLY["quick_controls"])
        self.assertEqual(live - allowed, frozenset())
        self.assertEqual(model.PANEL_ONLY["quick_controls"].keys(),
                         {"availability", "control", "settings"})

    def test_panel_only_entries_carry_a_reason_and_are_live(self):
        panels = load_panels()
        live = model.gate_names(panels["quick_controls"], "trustedView")
        for name, reason in model.PANEL_ONLY["quick_controls"].items():
            with self.subTest(name=name):
                self.assertIn(name, live)
                self.assertTrue(reason.strip())
                self.assertLessEqual(len(reason), model.MAX_REASON_CHARS)

    def test_a_panel_gate_reading_an_unpublished_field_is_named(self):
        panels = load_panels()
        panels["quick_controls"] = panels["quick_controls"].replace(
            'if (!supplied || typeof supplied !== "object"',
            "if (supplied.brightness !== 0"
            ' || !supplied || typeof supplied !== "object"', 1)
        with self.assertRaises(model.UnpublishedPanelField) as caught:
            model.audit(panel_sources=panels)
        self.assertEqual(caught.exception.panel, "quick_controls")
        self.assertEqual(caught.exception.field, "brightness")

    def test_settings_reads_host_status_through_the_bounded_adapter(self):
        settings = load_panels()["settings"]
        self.assertNotIn("trustedView", settings)
        # #1044 extends the single Power observation (#1107) to the four
        # read-only rows. The read stays bounded: one adapter, one view per
        # key, and the Power token still has to match a label the vocabulary
        # published. No second state source and no control is attached.
        self.assertIn("canopyHostStatus", settings)
        self.assertIn("function hostReading(key)", settings)
        self.assertIn("function powerStatusLabel(status)", settings)
        self.assertIn('view.status_label !== label', settings)

    def test_missing_panel_source_is_rejected(self):
        panels = load_panels()
        del panels["settings"]
        with self.assertRaises(model.MissingPanel) as caught:
            model.audit(panel_sources=panels)
        self.assertEqual(caught.exception.panel, "settings")


if __name__ == "__main__":
    unittest.main()
