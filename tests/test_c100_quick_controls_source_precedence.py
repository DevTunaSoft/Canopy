"""SYNTHETIC contract tests for quick-controls host-status source precedence.

Two producers answer the same four domains. The Python provider
(``canopy_features.quick_controls.host_status_provider``,
``canopy.quick-controls.host-status.v1``) is what the compiled shell reads
today. The Rust binary ``rust/canopy-status`` (``...-v2``) with its Python
adapter is the second producer. Nothing in the tree yet decides which source
wins, so this module states the rule and pins it before anyone wires it.

The rule (see :data:`PRECEDENCE_RULE`):

1. One source per document, never per field.
2. The document names its source; the source is not inferred.
3. A source that is unavailable yields no document, never a partial one.
4. ``canopy-status`` (v2) outranks ``host-status-provider`` (v1) when both
   produced a document, because v2 is a total superset of v1's facts.
5. The winner is used whole; a domain absent from the winner is unavailable
   and is never filled from the loser.

These tests never run the Rust binary, read ``/proc``/``/sys``, the real
environment, a clock or a network. The v1 document is produced by calling the
real provider against a temporary fixture tree. The v2 document is the pinned
wire fixture for the schema in ``rust/canopy-status/src/model.rs``; when
``rust_status_adapter.py`` is present (it is on this trunk) the tests also
parse the fixture through it. A fabricated third source proves the rule is
general and not fitted to exactly two producers.
"""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
import re
import sys
import tempfile
from types import MappingProxyType
import unittest

from canopy_features.quick_controls import host_status_provider as provider
from tests.subtest_tables_support import assert_rows, assert_one_rows

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------------------
# Source identity. A document carries exactly one of these tokens.
# ---------------------------------------------------------------------------
SOURCE_PROVIDER = "host-status-provider"
SOURCE_RUST = "canopy-status"
SOURCE_REPLAY = "canopy-status-replay"      # fabricated third source

SCHEMA_V1 = "canopy.quick-controls.host-status.v1"
SCHEMA_V2 = "canopy.quick-controls.host-status.v2"
SCHEMA_V3 = "canopy.quick-controls.host-status.v3"

SCHEMAS = MappingProxyType({
    SOURCE_PROVIDER: SCHEMA_V1,
    SOURCE_RUST: SCHEMA_V2,
    SOURCE_REPLAY: SCHEMA_V3,   # fabricated, test-only
})

# ---------------------------------------------------------------------------
# The contract vocabulary.
# ---------------------------------------------------------------------------
CONTRACT_DOMAINS = ("network", "audio", "power", "session")
STATES = ("present", "absent", "unreadable", "unrecognised", "truncated")
PRESENT, ABSENT, UNREADABLE, UNRECOGNISED, TRUNCATED = STATES

# Mirrors Reason::state in rust/canopy-status/src/model.rs. A top-level reason
# cannot disagree with its state; notes are secondary and are not paired.
REASON_STATES = MappingProxyType({
    "ok": frozenset({PRESENT}),
    "file-absent": frozenset({ABSENT}),
    "file-unreadable": frozenset({UNREADABLE}),
    "file-too-large": frozenset({TRUNCATED}),
    "malformed-content": frozenset({UNRECOGNISED}),
    "not-regular-file": frozenset({UNREADABLE}),
    "out-of-range": frozenset({UNRECOGNISED}),
    "no-audio-cards": frozenset({ABSENT}),
    "no-battery": frozenset({ABSENT}),
    "no-default-sink": frozenset({UNREADABLE}),
    "no-lock-signal": frozenset({UNREADABLE}),
    "session-unset": frozenset({ABSENT}),
    "seat-unset": frozenset({UNREADABLE}),
    "unrecognised-status": frozenset({UNRECOGNISED}),
})
REASONS = frozenset(REASON_STATES)

# v1 reasons with no v2 counterpart. They need a state when a v1 reading is
# adapted, and they are pinned as a difference: a document that carries one
# is refused by the shared vocabulary until both producers speak it.
# The session-domain gaps ride in `notes` on a present reading, so a v2
# document carrying one as a top-level reason is refused, while the v1
# provider may report them (and `value-too-long`) as named gaps.
V1_ONLY_REASON_STATES = MappingProxyType({
    "value-too-long": frozenset({UNRECOGNISED}),
    "scope-unset": frozenset({UNREADABLE}),
    "control-characters": frozenset({UNRECOGNISED}),
    "non-ascii": frozenset({UNRECOGNISED}),
})
V1_ONLY_REASONS = frozenset(V1_ONLY_REASON_STATES)
# The union, used only to derive a state for whatever v1 reports.
V1_REASON_STATES = MappingProxyType({**REASON_STATES, **V1_ONLY_REASON_STATES})


# The factual keys a total document carries for every domain, present or not.
# An absent fact is null; a key is never omitted.
FACT_KEYS = MappingProxyType({
    "network": ("connected", "interface", "signal"),
    "audio": ("card_index", "card_name", "default_sink"),
    "power": ("percent", "status", "device", "detail"),
    "session": ("session_type", "seat", "desktop", "remote", "locked", "detail"),
})
STRUCTURAL_KEYS = frozenset({"domain", "state", "reason", "notes"})

# v1 emits "" where the contract requires null. This is the whole sentinel
# list, and translating it is the only repair the contract permits.
SENTINEL_KEYS = frozenset({("network", "interface"),
                           ("session", "session_type"),
                           ("session", "seat")})

# v2 adds one reason; the battery vocabulary differs by the held-charge
# spelling (v1 `not_charging`, v2 `not-charging`), pinned rather than inferred.
# `seat-unset` is shared now: the v1 provider gained the session-domain
# gaps, so only `unrecognised-status` remains v2-only as a top-level reason.
V2_ONLY_REASONS = frozenset({"unrecognised-status"})
V2_ONLY_POWER_STATUSES = frozenset({"not-charging"})
V1_ONLY_POWER_STATUSES = frozenset({"not_charging"})
V2_POWER_STATUSES = ("charging", "discharging", "full", "not-charging",
                     "unknown")
V1_POWER_STATUSES = ("charging", "discharging", "full", "not_charging",
                     "unknown")

# ---------------------------------------------------------------------------
# The precedence rule, as text a future wiring must follow.
# ---------------------------------------------------------------------------
PRECEDENCE = (SOURCE_RUST, SOURCE_PROVIDER)

PRECEDENCE_RULE = (
    "one-source-per-document: a document carries exactly one source token; "
    "fields from different sources never share a document.",
    "a-document-names-its-source: the source token is part of the document, "
    "not inferred from a schema, a path or a field value.",
    "no-document-when-unavailable: a source that cannot answer yields no "
    "document at all, never a partial document.",
    "canopy-status-outranks-host-status-provider: v2 wins when both produced "
    "a document, because it is a total superset of v1's facts.",
    "the-winner-is-used-whole: a domain absent from the winner is "
    "unavailable and is never filled from the loser.",
)

# Which source is authoritative for each recorded disagreement, and why. Every
# value is the same source: authority is not split field by field.
AUTHORITY = MappingProxyType({
    "network.interface": SOURCE_RUST,
    "power.status": SOURCE_RUST,
    "session.session_type": SOURCE_RUST,
    "session.seat": SOURCE_RUST,
})

AUTHORITY_REASONS = MappingProxyType({
    "power.status": (
        "v1 and v2 report the same five observations, but v1 spells the "
        "held-charge token 'not_charging' and v2 spells it 'not-charging'; "
        "the contract pins v2's spelling, so only v2 is authoritative "
        "without a per-consumer translation."),
    "session.session_type": (
        "v1 names 'not applicable' with the explicit token 'unspecified'; "
        "the contract requires null, and v2 never infers 'tty' from an "
        "absent type."),
    "network.interface": (
        "v1 encodes 'not applicable' as the empty string; v2 uses null."),
    "session.seat": (
        "v1 carries the seat only as the empty string when the environment "
        "supplied none; the contract forbids inferring one, and v2 carries "
        "the seat name."),
})


class ContractError(ValueError):
    """A document, source token or selection broke the stated contract."""


def _fail(code, detail=""):
    raise ContractError(code if not detail else code + ":" + detail)


# ---------------------------------------------------------------------------
# Document validation. A document exists only if it is total and single-source.
# ---------------------------------------------------------------------------
def _no_empty_strings(value, where):
    if isinstance(value, str):
        if value == "":
            _fail("empty-string", where)
        return
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int):
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _no_empty_strings(item, "%s[%d]" % (where, index))
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _no_empty_strings(item, "%s.%s" % (where, key))
        return
    _fail("wrong-type", where)


def _entry(domain, raw):
    if not isinstance(raw, dict):
        _fail("wrong-type", "domains." + domain)
    expected = STRUCTURAL_KEYS | set(FACT_KEYS[domain])
    extra = set(raw) - expected
    if extra:
        # A new field is a contract change, exactly like a new domain.
        _fail("unlisted-field", domain + "." + sorted(extra)[0])
    missing = expected - set(raw)
    if missing:
        _fail("missing-field", domain + "." + sorted(missing)[0])

    state = raw["state"]
    reason = raw["reason"]
    notes = raw["notes"]
    # A domain self-identifies in the v2 wire schema; a document that names
    # the wrong domain is refused rather than filed under the key it sits in.
    if raw["domain"] != domain:
        _fail("domain-mismatch", "%s != %r" % (domain, raw["domain"]))
    if type(state) is not str or state not in STATES:
        _fail("unknown-state", "%s=%r" % (domain, state))
    if type(reason) is not str or reason not in REASONS:
        _fail("unknown-reason", "%s=%r" % (domain, reason))
    if state not in REASON_STATES[reason]:
        # `truncated` in one document and `absent` in the other is the exact
        # accident this pairing forbids.
        _fail("state-reason-mismatch", "%s:%s/%s" % (domain, state, reason))
    if type(notes) not in (tuple, list):
        _fail("wrong-type", domain + ".notes")
    if len(notes) > 12:
        _fail("notes-not-bounded", domain)
    seen = set()
    for index, note in enumerate(notes):
        # Notes ride on a present reading, so a v1-only session gap is a
        # legal note even though it is refused as a top-level reason.
        if type(note) is not str or note not in (REASONS | V1_ONLY_REASONS):
            _fail("unknown-reason", "%s.notes[%d]" % (domain, index))
        if note in seen:
            _fail("duplicate-note", "%s.notes[%d]" % (domain, index))
        seen.add(note)

    facts = {key: raw[key] for key in FACT_KEYS[domain]}
    if state != PRESENT:
        # A non-present domain is total too: every fact is null, never a
        # leftover value or a missing key.
        for key, value in facts.items():
            if value is not None:
                _fail("fact-on-unavailable-domain", domain + "." + key)
    _no_empty_strings(facts, "domains." + domain)
    clean = {"domain": domain, "state": state, "reason": reason,
             "notes": tuple(notes)}
    clean.update(facts)
    return clean


def document(source, domains):
    """Build one document or raise a named :class:`ContractError`."""
    return Document(source, SCHEMAS.get(source), domains)


@dataclass(frozen=True)
class Document:
    """One validated, total, single-source document."""

    source: str
    schema: str
    domains: MappingProxyType

    def __post_init__(self):
        if type(self.source) is not str:
            _fail("source-not-single", type(self.source).__name__)
        if self.source not in SCHEMAS:
            _fail("unknown-source", self.source)
        if self.schema != SCHEMAS[self.source]:
            _fail("source-schema-mismatch",
                  "%s/%r" % (self.source, self.schema))
        if not isinstance(self.domains, dict):
            _fail("wrong-type", "domains")
        if set(self.domains) != set(CONTRACT_DOMAINS):
            unknown = sorted(set(self.domains) - set(CONTRACT_DOMAINS))
            missing = sorted(set(CONTRACT_DOMAINS) - set(self.domains))
            _fail("domain-set-mismatch",
                  "unknown=%r missing=%r" % (unknown, missing))
        clean = {domain: _entry(domain, self.domains[domain])
                 for domain in CONTRACT_DOMAINS}
        object.__setattr__(self, "domains", MappingProxyType(clean))

    def state(self, domain):
        return self.domains[domain]["state"]

    def fact(self, domain, key):
        return self.domains[domain][key]

    def to_dict(self):
        return {
            "source": self.source,
            "schema": self.schema,
            "domains": {domain: dict(self.domains[domain])
                        for domain in CONTRACT_DOMAINS},
        }

    def to_json_bytes(self):
        return json.dumps(self.to_dict(), sort_keys=True,
                          separators=(",", ":")).encode("ascii")


def select_document(candidates, *, precedence=PRECEDENCE):
    """Return the winning document whole, or raise when none exists.

    ``None`` stands for "this source produced no document"; it is never
    padded. There is deliberately no merge helper anywhere in this module.
    """
    live = []
    for candidate in candidates:
        if candidate is None:
            continue
        if type(candidate) is not Document:
            _fail("wrong-type", "candidate")
        live.append(candidate)
    if not live:
        _fail("no-document", "every source was unavailable")
    if len(set(precedence)) != len(precedence):
        _fail("ambiguous-precedence", repr(precedence))
    rank = {source: index for index, source in enumerate(precedence)}
    for candidate in live:
        if candidate.source not in rank:
            _fail("unranked-source", candidate.source)
    return sorted(live, key=lambda item: rank[item.source])[0]


# ---------------------------------------------------------------------------
# v1: the real Python provider, adapted at the document boundary.
# ---------------------------------------------------------------------------
def raw_provider_document(status):
    """The provider's facts as-is, before the contract repairs anything.

    Kept separate so the tests can prove exactly what v1 emits: missing fact
    keys on unavailable domains and ``""`` where the contract wants null.
    """
    domains = {}
    for domain in CONTRACT_DOMAINS:
        reading = getattr(status, domain)
        if reading.available:
            entry = {"domain": domain, "state": PRESENT, "reason": "ok",
                     "notes": list(reading.notes)}
            for key, value in reading.value.to_dict().items():
                entry[key] = value
        else:
            entry = {"domain": domain,
                     "state": next(iter(V1_REASON_STATES[reading.reason])),
                     "reason": reading.reason,
                     "notes": list(reading.notes)}
        domains[domain] = entry
    return {
        "source": SOURCE_PROVIDER,
        "schema": SCHEMA_V1,
        "domains": domains,
    }


def provider_document(status):
    """Translate a v1 snapshot into one conforming document.

    The translation is source-wide and mechanical: a known ``""`` sentinel
    becomes null, and a fact missing from an unavailable domain is declared
    null. No value is borrowed from another source and no state is invented.
    """
    raw = raw_provider_document(status)
    domains = {}
    for domain in CONTRACT_DOMAINS:
        entry = dict(raw["domains"][domain])
        for key in FACT_KEYS[domain]:
            if key not in entry:
                entry[key] = None
            elif entry[key] == "" and (domain, key) in SENTINEL_KEYS:
                entry[key] = None
        domains[domain] = entry
    return document(SOURCE_PROVIDER, domains)


# ---------------------------------------------------------------------------
# v2: the pinned wire fixture (schema in rust/canopy-status/src/model.rs).
# ---------------------------------------------------------------------------
def v2_domains():
    return {
        "network": {
            "domain": "network",
            "state": PRESENT, "reason": "ok", "notes": [],
            "connected": True, "interface": "wlan0", "signal": "route",
        },
        "audio": {
            "domain": "audio",
            "state": PRESENT, "reason": "ok", "notes": ["no-default-sink"],
            "card_index": 0, "card_name": "PCH", "default_sink": None,
        },
        "power": {
            "domain": "power",
            "state": PRESENT, "reason": "ok", "notes": [],
            "percent": 100, "status": "full", "device": "BAT0",
            "detail": "Full",
        },
        "session": {
            "domain": "session",
            "state": PRESENT, "reason": "ok", "notes": ["session-unset"],
            "session_type": None, "seat": "seat0", "desktop": "X-Cinnamon",
            "remote": None, "locked": None, "detail": "seat0, unknown, unknown",
        },
    }


def rust_document(**overrides):
    domains = v2_domains()
    for domain, values in overrides.items():
        domains[domain] = dict(domains[domain], **values)
    return document(SOURCE_RUST, domains)


def replay_document(**overrides):
    """A fabricated third source: same contract, distinct values."""
    domains = v2_domains()
    domains["network"].update({"interface": "replay0"})
    domains["audio"].update({"card_name": "Replay"})
    domains["power"].update({"percent": 42})
    domains["session"].update({"seat": "seat9", "session_type": "x11"})
    for domain, values in overrides.items():
        domains[domain] = dict(domains[domain], **values)
    return document(SOURCE_REPLAY, domains)


# ---------------------------------------------------------------------------
# Real provider fixtures. The provider only ever reads this temporary tree.
# ---------------------------------------------------------------------------
ROUTE_HEADER = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask"
                "\tMTU\tWindow\tIRTT\n")
ROUTE_CONNECTED = ROUTE_HEADER + (
    "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")
ROUTE_NO_DEFAULT = ROUTE_HEADER + (
    "eth0\t0000A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
CARDS_PRESENT = (
    " 0 [PCH              ]: HDA-Intel - HDA Intel PCH\n"
    "                      HDA Intel PCH at 0xf7f10000 irq 32\n")


class _ProviderFixture(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("ascii"))
        return str(path)

    def battery(self, capacity="100\n", status="Full\n", device="BAT0"):
        self.write("sys/power_supply/%s/type" % device, "Battery\n")
        if capacity is not None:
            self.write("sys/power_supply/%s/capacity" % device, capacity)
        if status is not None:
            self.write("sys/power_supply/%s/status" % device, status)

    def paths(self, route=ROUTE_CONNECTED, power=True, **overrides):
        if power:
            self.battery()
        defaults = dict(
            proc_route=self.write("proc/net/route", route),
            sys_class_net=str(self.root / "sys" / "class" / "net"),
            proc_asound_cards=self.write("proc/asound/cards", CARDS_PRESENT),
            sys_power_supply=str(self.root / "sys" / "power_supply"),
            default_sink=None,
            lock_signal=None,
        )
        defaults.update(overrides)
        return provider.HostPaths(**defaults)

    def status(self, *, route=ROUTE_CONNECTED, environ=None, power=True,
               **overrides):
        if environ is None:
            environ = {"XDG_CURRENT_DESKTOP": "X-Cinnamon"}
        return provider.probe(
            environ=environ, paths=self.paths(route=route, power=power,
                                              **overrides))


class PrecedenceRuleTests(unittest.TestCase):
    def test_the_rule_is_written_down_in_five_parts(self):
        assert_rows(self, (
            ('len(PRECEDENCE_RULE)', self.assertEqual, lambda: len(PRECEDENCE_RULE), lambda: 5),
            ('PRECEDENCE_RULE[0].split(":")[0]', self.assertEqual, lambda: PRECEDENCE_RULE[0].split(":")[0], lambda: "one-source-per-document"),
            ('PRECEDENCE_RULE[1].split(":")[0]', self.assertEqual, lambda: PRECEDENCE_RULE[1].split(":")[0], lambda: "a-document-names-its-source"),
            ('PRECEDENCE_RULE[2].split(":")[0]', self.assertEqual, lambda: PRECEDENCE_RULE[2].split(":")[0], lambda: "no-document-when-unavailable"),
            ('PRECEDENCE_RULE[4].split(":")[0]', self.assertEqual, lambda: PRECEDENCE_RULE[4].split(":")[0], lambda: "the-winner-is-used-whole"),
        ))

    def test_precedence_is_a_total_order_with_one_winner_per_position(self):
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: PRECEDENCE, lambda: (SOURCE_RUST, SOURCE_PROVIDER)),
            ('assertEqual#2', self.assertEqual, lambda: len(set(PRECEDENCE)), lambda: len(PRECEDENCE)),
        ))

    def test_authority_is_never_split_between_sources(self):
        self.assertEqual(set(AUTHORITY.values()), {SOURCE_RUST})
        for key, reason in AUTHORITY_REASONS.items():
            self.assertIn(key, AUTHORITY)
            self.assertTrue(reason.strip())

    def test_document_names_exactly_one_source(self):
        good = rust_document()
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: good.source, lambda: SOURCE_RUST),
            ('assertEqual#2', self.assertEqual, lambda: good.to_dict()['source'], lambda: SOURCE_RUST),
        ))
        with self.assertRaises(ContractError) as caught:
            Document([SOURCE_RUST], SCHEMA_V2, v2_domains())
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "source-not-single")
        with self.assertRaises(ContractError) as caught:
            Document("host-status-typo", SCHEMA_V1, v2_domains())
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "unknown-source")

    def test_a_schema_must_belong_to_the_source_that_names_it(self):
        assert_rows(self, (
            ('len(set(SCHEMAS.values()))', self.assertEqual, lambda: len(set(SCHEMAS.values())), lambda: len(SCHEMAS)),
            ('SCHEMAS[SOURCE_RUST]', self.assertEqual, lambda: SCHEMAS[SOURCE_RUST], lambda: SCHEMA_V2),
            ('SCHEMAS[SOURCE_PROVIDER]', self.assertEqual, lambda: SCHEMAS[SOURCE_PROVIDER], lambda: SCHEMA_V1),
        ))
        with self.assertRaises(ContractError) as caught:
            Document(SOURCE_RUST, SCHEMA_V1, v2_domains())
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "source-schema-mismatch")

    def test_an_unavailable_source_yields_no_document(self):
        with self.assertRaises(ContractError) as caught:
            select_document([None, None])
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "no-document")

    def test_a_partial_document_is_rejected_not_padded(self):
        domains = v2_domains()
        del domains["session"]
        with self.assertRaises(ContractError) as caught:
            document(SOURCE_RUST, domains)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: caught.exception.args[0].split(':')[0], lambda: 'domain-set-mismatch'),
            ('assertEqual#2', self.assertEqual, lambda: caught.exception.args[0], lambda: "domain-set-mismatch:unknown=[] missing=['session']"),
        ))


class AgreementTests(_ProviderFixture):
    def test_both_documents_carry_the_same_domain_set(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        assert_rows(self, (
            ('tuple(v1.domains)', self.assertEqual, lambda: tuple(v1.domains), lambda: CONTRACT_DOMAINS),
            ('tuple(v2.domains)', self.assertEqual, lambda: tuple(v2.domains), lambda: CONTRACT_DOMAINS),
            ('set(v1.domains)', self.assertEqual, lambda: set(v1.domains), lambda: set(v2.domains)),
            ('len(CONTRACT_DOMAINS)', self.assertEqual, lambda: len(CONTRACT_DOMAINS), lambda: 4),
        ))

    def test_both_documents_share_one_closed_state_vocabulary(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        assert_rows(self, (
            ('assertLessEqual#1', self.assertLessEqual, lambda: {v1.state(d) for d in CONTRACT_DOMAINS}, lambda: set(STATES)),
            ('assertLessEqual#2', self.assertLessEqual, lambda: {v2.state(d) for d in CONTRACT_DOMAINS}, lambda: set(STATES)),
        ))
        # Every v1 reason maps into the same state vocabulary.
        reachable = {state for reason in (provider.REASONS | {"ok"})
                     for state in V1_REASON_STATES[reason]}
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: reachable, lambda: set(STATES)),
            ('assertLessEqual#2', self.assertLessEqual, lambda: provider.REASONS - V1_ONLY_REASONS, lambda: REASONS),
            ('assertEqual#3', self.assertEqual, lambda: REASONS - (provider.REASONS | {'ok'}), lambda: V2_ONLY_REASONS),
            ('assertEqual#4', self.assertEqual, lambda: provider.REASONS - REASONS, lambda: set(V1_ONLY_REASONS)),
        ))

    def test_both_documents_use_null_and_never_an_empty_string(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        for doc in (v1, v2):
            for domain in CONTRACT_DOMAINS:
                for key in FACT_KEYS[domain]:
                    self.assertIsNot(doc.fact(domain, key), "",
                                     "%s.%s" % (domain, key))
        # The raw provider still emits ""; only the document translation fixes
        # it, and it does so for the whole document, not one field at a time.
        raw = raw_provider_document(self.status())
        self.assertEqual(raw["domains"]["session"]["seat"], "")
        domains = copy.deepcopy(raw["domains"])
        with self.assertRaises(ContractError) as caught:
            document(SOURCE_PROVIDER, domains)
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: 'empty-string:domains.session.seat', lambda: caught.exception.args[0]),
            ('assertEqual#2', self.assertEqual, lambda: v1.fact('session', 'session_type'), lambda: 'unspecified'),
        ))

    def test_truncated_is_stated_in_both_documents_not_accidental(self):
        # v1 carries truncation only as an unavailable reason...
        for index in range(65):
            (self.root / "sys" / "power_supply" / ("dev%02d" % index)).mkdir(
                parents=True, exist_ok=True)
        v1 = provider_document(self.status(power=False))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: v1.state('power'), lambda: TRUNCATED),
            ('assertEqual#2', self.assertEqual, lambda: v1.domains['power']['reason'], lambda: 'file-too-large'),
        ))
        # ...while v2 has a first-class state for the same fact.
        v2 = rust_document(power={
            "state": TRUNCATED, "reason": "file-too-large",
            "percent": None, "status": None, "device": None, "detail": None,
        })
        assert_rows(self, (
            ('v2.state("power")', self.assertEqual, lambda: v2.state("power"), lambda: TRUNCATED),
            ('v1.state("power")', self.assertEqual, lambda: v1.state("power"), lambda: v2.state("power")),
            ('TRUNCATED', self.assertEqual, lambda: TRUNCATED, lambda: STATES[4]),
        ))

    def test_v2_only_reasons_and_battery_tokens_are_pinned(self):
        assert_rows(self, (
            ('REASONS - provider.REASONS', self.assertEqual, lambda: REASONS - provider.REASONS, lambda: V2_ONLY_REASONS | {"ok"}),
            ('set(V2_POWER_STATUSES) - set(provider.POWER_STATUSES)', self.assertEqual, lambda: set(V2_POWER_STATUSES) - set(provider.POWER_STATUSES), lambda: V2_ONLY_POWER_STATUSES),
            ('set(provider.POWER_STATUSES) - set(V2_POWER_STATUSES)', self.assertEqual, lambda: set(provider.POWER_STATUSES) - set(V2_POWER_STATUSES), lambda: V1_ONLY_POWER_STATUSES),
            ('set(provider.POWER_STATUSES)', self.assertEqual, lambda: set(provider.POWER_STATUSES), lambda: set(V1_POWER_STATUSES)),
            ('V2_POWER_STATUSES', self.assertEqual, lambda: V2_POWER_STATUSES, lambda: (
            "charging", "discharging", "full", "not-charging", "unknown")),
        ))

    def test_both_documents_agree_on_the_facts_they_share(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        shared = (
            ("network", "connected"), ("network", "signal"),
            ("audio", "card_index"), ("audio", "card_name"),
            ("audio", "default_sink"),
            ("power", "percent"), ("power", "device"), ("power", "detail"),
            ("session", "desktop"), ("session", "locked"),
        )
        for domain, key in shared:
            self.assertEqual(v1.fact(domain, key), v2.fact(domain, key),
                             "%s.%s" % (domain, key))


class DisagreementTests(_ProviderFixture):
    """Each recorded disagreement names both concrete values it compared."""

    def test_power_full_agrees_and_the_held_charge_token_is_spelled_apart(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        # The kernel's Full is now stated plainly by both producers.
        assert_rows(self, (
            ('v1.fact("power", "status")', self.assertEqual, lambda: v1.fact("power", "status"), lambda: "full"),
            ('v2.fact("power", "status")', self.assertEqual, lambda: v2.fact("power", "status"), lambda: "full"),
            ('v1.fact("power", "detail")', self.assertEqual, lambda: v1.fact("power", "detail"), lambda: "Full"),
        ))
        # The remaining power disagreement is the token spelling.
        self.battery(status="Not charging\n")
        held = provider.probe(
            environ={"XDG_CURRENT_DESKTOP": "X-Cinnamon"},
            paths=self.paths(power=False))
        assert_rows(self, (
            ('provider_document(held).fact("power", "status")', self.assertEqual, lambda: provider_document(held).fact("power", "status"), lambda: "not_charging"),
            ('rust_document(power={"status": "not-charging"})\n            .fact("power", "status")', self.assertEqual, lambda: rust_document(power={"status": "not-charging"})
            .fact("power", "status"), lambda: "not-charging"),
            ('AUTHORITY["power.status"]', self.assertEqual, lambda: AUTHORITY["power.status"], lambda: SOURCE_RUST),
            ('"not-charging"', self.assertIn, lambda: "not-charging", lambda: AUTHORITY_REASONS["power.status"]),
        ))

    def test_unset_session_type_is_unspecified_in_v1_and_null_in_v2(self):
        status = self.status(environ={"XDG_CURRENT_DESKTOP": "X-Cinnamon"})
        raw = raw_provider_document(status)
        v1_raw = raw["domains"]["session"]["session_type"]
        v2_value = rust_document().fact("session", "session_type")
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: v1_raw, lambda: 'unspecified'),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: v2_value),
        ))
        assert_rows(self, (
            ('repr(v1_raw)', self.assertEqual, lambda: repr(v1_raw), lambda: "'unspecified'"),
            ('repr(v2_value)', self.assertEqual, lambda: repr(v2_value), lambda: "None"),
            ('AUTHORITY["session.session_type"]', self.assertEqual, lambda: AUTHORITY["session.session_type"], lambda: SOURCE_RUST),
        ))

    def test_disconnected_interface_is_empty_in_v1_and_null_in_v2(self):
        v1 = provider_document(self.status(route=ROUTE_NO_DEFAULT))
        v2 = rust_document(network={
            "connected": False, "interface": None, "signal": "route",
        })
        assert_rows(self, (
            ('v1.fact("network", "connected")', self.assertIs, lambda: v1.fact("network", "connected"), lambda: False),
            ('v2.fact("network", "connected")', self.assertIs, lambda: v2.fact("network", "connected"), lambda: False),
            ('v1.fact("network", "interface")', self.assertEqual, lambda: v1.fact("network", "interface"), lambda: None),
        ))
        raw = raw_provider_document(self.status(route=ROUTE_NO_DEFAULT))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: raw['domains']['network']['interface'], lambda: ''),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: v2.fact('network', 'interface')),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: AUTHORITY['network.interface'], lambda: SOURCE_RUST),
        ))

    def test_seat_is_empty_in_v1_and_named_in_v2(self):
        status = self.status()
        raw = raw_provider_document(status)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: raw['domains']['session']['seat'], lambda: ''),
            ('assertEqual#2', self.assertEqual, lambda: rust_document().fact('session', 'seat'), lambda: 'seat0'),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: provider_document(status).fact('session', 'seat')),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: AUTHORITY['session.seat'], lambda: SOURCE_RUST),
            ('assertIn#2', self.assertIn, lambda: 'empty string', lambda: AUTHORITY_REASONS['session.seat']),
        ))


class SelectionTests(_ProviderFixture):
    def test_v2_wins_wholesale_and_no_field_comes_from_v1(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        winner = select_document([v1, None, v2])
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: winner, lambda: v2),
            ('assertEqual#2', self.assertEqual, lambda: winner.source, lambda: SOURCE_RUST),
        ))
        for domain in CONTRACT_DOMAINS:
            self.assertDictEqual(dict(winner.domains[domain]),
                                 dict(v2.domains[domain]))

    def test_v1_is_used_only_when_v2_yielded_no_document(self):
        v1 = provider_document(self.status())
        winner = select_document([v1, None])
        assert_rows(self, (
            ('winner', self.assertIs, lambda: winner, lambda: v1),
            ('winner.source', self.assertEqual, lambda: winner.source, lambda: SOURCE_PROVIDER),
            ('winner.schema', self.assertEqual, lambda: winner.schema, lambda: SCHEMA_V1),
        ))
        with self.assertRaises(ContractError):
            select_document([None, None])

    def test_document_selection_is_independent_of_candidate_order(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: select_document([v1, v2]), lambda: v2),
            ('assertIs#2', self.assertIs, lambda: select_document([v2, v1]), lambda: v2),
        ))

    def test_a_missing_domain_in_the_winner_is_not_filled_from_the_loser(self):
        v2 = rust_document(power={
            "state": ABSENT, "reason": "no-battery",
            "percent": None, "status": None, "device": None, "detail": None,
        })
        v1 = provider_document(self.status())
        winner = select_document([v1, v2])
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: winner.state('power'), lambda: ABSENT),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: winner.fact('power', 'percent')),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: v1.state('power'), lambda: PRESENT),
            ('assertEqual#2', self.assertEqual, lambda: v1.fact('power', 'percent'), lambda: 100),
        ))


class FabricatedThirdSourceTests(_ProviderFixture):
    """The rule is about documents, not about the number two."""

    def test_a_third_source_can_win_wholly_under_the_same_rule(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        v3 = replay_document()
        precedence = (SOURCE_REPLAY, SOURCE_RUST, SOURCE_PROVIDER)
        winner = select_document([v1, v2, v3], precedence=precedence)
        assert_rows(self, (
            ('winner', self.assertIs, lambda: winner, lambda: v3),
            ('winner.source', self.assertEqual, lambda: winner.source, lambda: SOURCE_REPLAY),
            ('winner.schema', self.assertEqual, lambda: winner.schema, lambda: SCHEMA_V3),
            ('winner.fact("power", "percent")', self.assertEqual, lambda: winner.fact("power", "percent"), lambda: 42),
            ('winner.fact("network", "interface")', self.assertEqual, lambda: winner.fact("network", "interface"), lambda: "replay0"),
            ('winner.fact("session", "seat")', self.assertEqual, lambda: winner.fact("session", "seat"), lambda: "seat9"),
        ))

    def test_dropping_the_third_source_falls_back_to_one_document(self):
        v1 = provider_document(self.status())
        v2 = rust_document()
        v3 = replay_document()
        precedence = (SOURCE_REPLAY, SOURCE_RUST, SOURCE_PROVIDER)
        winner = select_document([v1, v2, None], precedence=precedence)
        assert_rows(self, (
            ('winner', self.assertIs, lambda: winner, lambda: v2),
            ('winner.fact("power", "percent")', self.assertEqual, lambda: winner.fact("power", "percent"), lambda: 100),
            ('winner.fact("power", "percent") #2', self.assertNotEqual, lambda: winner.fact("power", "percent"), lambda: 42),
        ))

    def test_a_third_source_without_a_domain_yields_no_document(self):
        domains = replay_document().to_dict()["domains"]
        del domains["audio"]
        with self.assertRaises(ContractError) as caught:
            document(SOURCE_REPLAY, domains)
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "domain-set-mismatch")

    def test_a_third_source_cannot_add_a_domain(self):
        domains = replay_document().to_dict()["domains"]
        domains["brightness"] = dict(domains["audio"])
        with self.assertRaises(ContractError) as caught:
            document(SOURCE_REPLAY, domains)
        self.assertIn("brightness", caught.exception.args[0])

    def test_an_unranked_source_is_refused(self):
        v3 = replay_document()
        with self.assertRaises(ContractError) as caught:
            select_document([v3])
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "unranked-source")


class ProducerInventoryTests(unittest.TestCase):
    """Requirement: adding an unlisted domain must fail, whoever adds it."""

    KNOWN = (
        "canopy_features/quick_controls/host_status_provider.py",
        "canopy_features/quick_controls/rust_status_adapter.py",
        "rust/canopy-status/src/main.rs",
        "rust/canopy-status/src/model.rs",
    )

    @staticmethod
    def _declared_domains(path):
        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    names = [t.id for t in node.targets
                             if isinstance(t, ast.Name)]
                    if "DOMAINS" in names:
                        return tuple(ast.literal_eval(node.value))
        else:
            text = path.read_text(encoding="utf-8")
            match = re.search(
                r"pub\s+const\s+DOMAINS\s*:[^=]*=\s*\[(.*?)\];", text,
                re.S)
            if match is None:
                return None
            return tuple(re.findall(r'"([a-z-]+)"', match.group(1)))
        return None

    def test_the_provider_declares_exactly_the_contract_domains(self):
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: provider.DOMAINS, lambda: CONTRACT_DOMAINS),
            ('assertEqual#2', self.assertEqual, lambda: self._declared_domains(Path(provider.__file__)), lambda: CONTRACT_DOMAINS),
        ))

    def test_no_producer_declares_a_domain_the_contract_does_not_list(self):
        discovered = set()
        for pattern in ("canopy_features/**/*.py", "rust/**/src/*.rs"):
            for path in ROOT.glob(pattern):
                if "host-status.v" not in path.read_text(
                        encoding="utf-8", errors="replace"):
                    continue
                discovered.add(path.relative_to(ROOT).as_posix())
        self.assertLessEqual(discovered, set(self.KNOWN))
        for relative in sorted(discovered):
            declared = self._declared_domains(ROOT / relative)
            if declared is not None:
                self.assertEqual(declared, CONTRACT_DOMAINS, relative)

    def test_the_second_producer_is_checked_the_moment_it_appears(self):
        adapter = ROOT / "canopy_features/quick_controls/rust_status_adapter.py"
        if not adapter.is_file():
            # Pinned: today the tree carries one producer. The discovery test
            # above fails on any unlisted producer that lands later.
            self.assertEqual(provider.DOMAINS, CONTRACT_DOMAINS)
            return
        spec = importlib.util.spec_from_file_location(
            "_precedence_adapter", adapter)
        module = importlib.util.module_from_spec(spec)
        # dataclasses resolve annotations through sys.modules, so the module
        # must be registered before it is executed.
        sys.modules[spec.name] = module
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(module)
        assert_rows(self, (
            ('module.DOMAINS', self.assertEqual, lambda: module.DOMAINS, lambda: CONTRACT_DOMAINS),
            ('module.SCHEMA', self.assertEqual, lambda: module.SCHEMA, lambda: SCHEMA_V2),
            ('tuple(module.STATES)', self.assertEqual, lambda: tuple(module.STATES), lambda: STATES),
            ('module.REASONS', self.assertEqual, lambda: module.REASONS, lambda: REASONS),
            ('tuple(module.POWER_STATUSES)', self.assertEqual, lambda: tuple(module.POWER_STATUSES), lambda: V2_POWER_STATUSES),
        ))
        parsed = module.parse_document(
            rust_document().to_json_bytes())
        self.assertEqual(parsed.available, True)
        for domain in CONTRACT_DOMAINS:
            self.assertEqual(parsed.domain(domain).state, PRESENT)


class EngineeringTests(_ProviderFixture):
    def test_the_real_provider_translates_into_one_conforming_document(self):
        doc = provider_document(self.status())
        assert_rows(self, (
            ('doc.source', self.assertEqual, lambda: doc.source, lambda: SOURCE_PROVIDER),
            ('doc.schema', self.assertEqual, lambda: doc.schema, lambda: SCHEMA_V1),
            ('tuple(doc.domains)', self.assertEqual, lambda: tuple(doc.domains), lambda: CONTRACT_DOMAINS),
        ))
        for domain in CONTRACT_DOMAINS:
            self.assertEqual(doc.state(domain), PRESENT)
        payload = json.loads(doc.to_json_bytes().decode("ascii"))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: set(payload), lambda: {'source', 'schema', 'domains'}),
            ('assertEqual#2', self.assertEqual, lambda: payload['source'], lambda: SOURCE_PROVIDER),
        ))

    def test_the_v2_fixture_validates_against_the_same_contract(self):
        doc = rust_document()
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: doc.schema, lambda: SCHEMA_V2),
            ('assertEqual#2', self.assertEqual, lambda: doc.fact('power', 'status'), lambda: 'full'),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: doc.fact('session', 'session_type')),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: doc.fact('session', 'seat'), lambda: 'seat0'),
        ))

    def test_a_domain_without_a_legal_state_reason_pair_is_refused(self):
        with self.assertRaises(ContractError) as caught:
            rust_document(power={"state": PRESENT, "reason": "no-battery"})
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "state-reason-mismatch")

    def test_an_unavailable_domain_may_not_carry_a_fact(self):
        with self.assertRaises(ContractError) as caught:
            rust_document(power={"state": ABSENT, "reason": "no-battery",
                                 "percent": 5})
        self.assertEqual(caught.exception.args[0].split(":")[0],
                         "fact-on-unavailable-domain")


if __name__ == "__main__":
    unittest.main()
