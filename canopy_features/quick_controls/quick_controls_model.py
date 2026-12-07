"""One accessor surface and one audit for the facts ``status_contracts`` publishes.

``status_contracts`` is a projection, not a renderer. It publishes six facts per
domain (``domain``, ``status``, ``status_label``, ``observed``, ``detail_kind``,
``detail_value``) plus one snapshot-level fact (``source``), and until now
nothing in the tree checked that a panel actually read them. The residue was
reported twice: audio volume detail was published while one panel rendered
``"Muted"`` without it, and only a hand reconciliation made the two rows agree.
The next field added to the contract would have repeated that silently.

This module makes the question mechanical:

* :func:`published_fields` enumerates the facts from the **live** contract
  (``StatusRecord.to_dict`` / ``StatusSnapshot.to_dict``), never from a copied
  list, so a field added to the contract appears here without an edit and
  without a reader it fails :func:`audit`;
* :data:`FACTS` declares, per fact, the accessor (:func:`read`), the panel that
  *displays* it, the exact source anchor proving that read, and what a user
  sees when the value is present versus absent;
* :data:`GATE_ONLY` is the small, justified list of facts no panel displays,
  each naming the gate that consumes it instead;
* :data:`PANEL_ONLY` declares the names a panel's host-status gate reads that
  ``status_contracts`` does not publish — the sibling risk, and the shape the
  two panels drifted into before;
* :func:`audit` raises a named error for an unread published fact, a
  declaration for a field the contract does not publish, an unjustified
  exception, a missing anchor, or a panel gate reading an unpublished name.

``read`` is the only supported way to dereference a published fact: consumers
ask for a field by name, so an unknown field is an error instead of a silent
``KeyError`` or a default.

No Qt, no host read, no file I/O, no clock, no state. :func:`audit` is a pure
function over panel text the caller supplies; the test reads the two panel
files and passes them in.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from types import MappingProxyType

from canopy_features.quick_controls import status_contracts as contracts

__all__ = [
    "ContractConsumerError",
    "FACTS",
    "Fact",
    "GATE_ONLY",
    "GateOnly",
    "MAX_REASON_CHARS",
    "MissingPanel",
    "MissingReaderAnchor",
    "PANELS",
    "PANEL_ONLY",
    "PanelDrift",
    "Reader",
    "StaleException",
    "UnknownContractField",
    "UnjustifiedException",
    "UnreadContractField",
    "UnpublishedPanelField",
    "audit",
    "gate_body",
    "gate_names",
    "published_fields",
    "published_snapshot_fields",
    "read",
]

# The only source token used to build the sample snapshot. It is a producer
# allowlist member, so the enumeration uses the same trust boundary as the
# contract rather than a private bypass.
SAMPLE_SOURCE = "host-events"

# Every fact lives either on one domain record or on the snapshot itself.
RECORD = "record"
SNAPSHOT = "snapshot"

# One line per exception; a reason longer than this is a paragraph, not a
# justification. The bound keeps the declared list readable and reviewable.
MAX_REASON_CHARS = 200

PANELS = MappingProxyType({
    "quick_controls": "prototype/classic/QuickControlsOverlay.qml",
    "settings": "prototype/classic/SettingsPanel.qml",
})

# The function each panel uses to decide whether a host view may be trusted.
# A panel with no entry here consumes no host-status view today; that absence
# is asserted by the test rather than assumed.
GATE_FUNCTIONS = MappingProxyType({"quick_controls": "trustedView"})

# Names read by a panel's host-status gate that ``status_contracts`` does not
# publish. These are the shell's trust envelope, not status facts; listing them
# is what keeps the sibling check honest instead of silencing it.
PANEL_ONLY = MappingProxyType({
    "quick_controls": MappingProxyType({
        "availability": (
            "shell gate: whether the probe answered at all; no availability "
            "fact is published by status_contracts"
        ),
        "control": (
            "shell gate: the control decision (allowed/reason/disclosure) is "
            "a host permission, never a status fact"
        ),
        "settings": (
            "shell gate: the settings decision is a host permission, never a "
            "status fact"
        ),
    }),
})


class ContractConsumerError(AssertionError):
    """A published fact is not accounted for by a panel."""


class UnreadContractField(ContractConsumerError):
    """``status_contracts`` publishes a fact that no panel reads."""

    def __init__(self, domains, field):
        self.domains = tuple(domains)
        self.field = field
        name = (f"{self.domains[0]}.{field}" if len(self.domains) == 1
                else f"{field} ({', '.join(self.domains)})")
        super().__init__(
            f"{name}: status_contracts publishes this fact but no panel "
            f"declares a display reader")


class UnknownContractField(ContractConsumerError):
    """The declaration names a field the contract does not publish."""

    def __init__(self, field):
        self.field = field
        super().__init__(
            f"{field}: declared here but status_contracts does not publish it")


class UnpublishedPanelField(ContractConsumerError):
    """A panel gate reads a name no contract publishes."""

    def __init__(self, panel, field):
        self.panel = panel
        self.field = field
        super().__init__(
            f"{panel}: gate reads supplied.{field}, which status_contracts "
            f"does not publish; declare it or stop reading it")


class UnjustifiedException(ContractConsumerError):
    """A gate-only entry has no usable reason."""

    def __init__(self, field, problem):
        self.field = field
        self.problem = problem
        super().__init__(f"{field}: gate-only entry has {problem}")


class StaleException(ContractConsumerError):
    """A declaration outlived the fact it describes."""

    def __init__(self, field, problem):
        self.field = field
        self.problem = problem
        super().__init__(f"{field}: {problem}")


class MissingReaderAnchor(ContractConsumerError):
    """A declared reader names an anchor the panel does not contain."""

    def __init__(self, panel, field, anchor):
        self.panel = panel
        self.field = field
        self.anchor = anchor
        super().__init__(
            f"{panel}: field {field} declares anchor {anchor!r}, which is not "
            f"in {PANELS.get(panel, panel)}")


class PanelDrift(ContractConsumerError):
    """A panel no longer contains the gate its declarations rely on."""

    def __init__(self, panel, function):
        self.panel = panel
        self.function = function
        super().__init__(
            f"{panel}: no {function}() body found; the declared reads cannot "
            f"be verified against {PANELS.get(panel, panel)}")


class MissingPanel(ContractConsumerError):
    """A panel that must be audited was not supplied."""

    def __init__(self, panel):
        self.panel = panel
        super().__init__(f"{panel}: panel source was not supplied to audit()")


@dataclass(frozen=True)
class Reader:
    """One panel expression that turns a fact into something a user sees."""

    panel: str
    anchor: str


@dataclass(frozen=True)
class Fact:
    """Where one published fact is read, and what its value changes."""

    field: str
    scope: str
    readers: tuple
    present: str
    absent: str


@dataclass(frozen=True)
class GateOnly:
    """A published fact no panel displays, with the gate that reads it."""

    reason: str
    gate: Reader


# One accessor per fact. ``read`` is the only public entry point, so a caller
# never indexes a record mapping and never invents a default for a missing key.
_ACCESSORS = MappingProxyType({
    "domain": lambda value: value.domain,
    "status": lambda value: value.status,
    "status_label": lambda value: value.status_label,
    "observed": lambda value: value.observed,
    "detail_kind": lambda value: value.detail_kind,
    "detail_value": lambda value: value.detail_value,
    "source": lambda value: value.source,
})


def read(value, field):
    """Return one published fact from a record or snapshot.

    ``field`` is a contract field name, not an attribute guess: an unknown
    name raises :class:`UnknownContractField` so a typo cannot silently read a
    same-named Python attribute or a default.
    """
    try:
        accessor = _ACCESSORS[field]
    except KeyError:
        raise UnknownContractField(field) from None
    return accessor(value)


def published_fields():
    """Enumerate ``domain -> fields`` from the live contract.

    A sample snapshot is built through the public, fail-closed API, so the
    enumeration follows exactly what a consumer would receive. Patching
    ``StatusRecord.to_dict`` in a test therefore adds a field here too — that
    is how the gate proves it notices a new contract field.
    """
    snapshot = contracts.unavailable(source=SAMPLE_SOURCE)
    return MappingProxyType({
        domain: tuple(snapshot.record(domain).to_dict())
        for domain in contracts.DOMAINS
    })


def published_snapshot_fields():
    """The per-snapshot facts, excluding the ``domains`` container itself."""
    snapshot = contracts.unavailable(source=SAMPLE_SOURCE)
    return tuple(field for field in snapshot.to_dict() if field != "domains")


def gate_body(text, function):
    """Return the body of a QML function, brace-balanced.

    Lexical only: it finds ``function <name>(`` and returns up to the matching
    brace. A missing function returns the empty string, which the audit treats
    as drift rather than as "nothing read".
    """
    marker = f"function {function}("
    start = text.find(marker)
    if start < 0:
        return ""
    brace = text.find("{", start)
    if brace < 0:
        return ""
    depth = 1
    index = brace + 1
    while index < len(text) and depth:
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        index += 1
    return text[brace + 1:index - 1]


def gate_names(text, function):
    """Names a panel gate reads from its supplied host view."""
    return frozenset(
        match for match in _supplied_names(gate_body(text, function)))


def _supplied_names(text):
    return re.findall(r"\bsupplied\.([A-Za-z_][A-Za-z0-9_]*)", text)


# ---- The declaration ------------------------------------------------------
#
# ``present``/``absent`` describe what the row says. A fact whose value never
# changes the text is not a display reader; it must be in GATE_ONLY instead.

FACTS = MappingProxyType({
    "domain": Fact(
        field="domain",
        scope=RECORD,
        readers=(),
        present="no visible change: the row title comes from the panel's own "
                "row list, not from the record",
        absent="a mismatched token rejects the whole view and the row falls "
               "back to 'Unavailable — no host control interface'",
    ),
    "status": Fact(
        field="status",
        scope=RECORD,
        readers=(Reader("quick_controls",
                        "var label = labelForStatus(view.status)"),
                 Reader("settings",
                        "var label = powerStatusLabel(view.status)")),
        present="the row sentence names the state: 'Connected', 'Muted', "
                "'Charging'",
        absent="an 'unknown' token renders 'Unknown — no host status'",
    ),
    "status_label": Fact(
        field="status_label",
        scope=RECORD,
        readers=(),
        present="no visible change: the panel recomputes the label from the "
                "token and ignores the host string",
        absent="a label that disagrees with the token rejects the view and "
               "the row falls back to the unavailable sentence",
    ),
    "observed": Fact(
        field="observed",
        scope=RECORD,
        readers=(Reader("quick_controls",
                        "controlState(view.observed === true,"),),
        present="the badge reads AVAILABLE and the sentence is the observation",
        absent="the badge reads PENDING and the sentence is a disclosure",
    ),
    "detail_kind": Fact(
        field="detail_kind",
        scope=RECORD,
        readers=(Reader("quick_controls", "var kind = view.detail_kind"),
                 Reader("settings", 'if (view.detail_kind === "battery"')),
        present="the sentence gains a detail clause: ' · Volume', ' · eth0'",
        absent="the sentence is the bare state label with no clause",
    ),
    "detail_value": Fact(
        field="detail_value",
        scope=RECORD,
        readers=(Reader("quick_controls", "var value = view.detail_value"),
                 Reader("settings", "var value = view.detail_value")),
        present="the clause carries the bounded value: 'Volume 42%', '42%'",
        absent="no value is rendered, and no percentage is invented",
    ),
    "source": Fact(
        field="source",
        scope=SNAPSHOT,
        readers=(),
        present="no visible change: provenance is a trust fact, not a label",
        absent="a missing or malformed token rejects the view and the row "
               "falls back to the unavailable sentence",
    ),
})


# Facts deliberately not displayed. Each entry says why in one line and names
# the gate that consumes the value instead, so "unread" is a decision with a
# checkable anchor, not an omission.
GATE_ONLY = MappingProxyType({
    "domain": GateOnly(
        reason="the row title comes from the panel's row list; the record's "
               "domain is only compared against it to reject a mismatched view",
        gate=Reader("quick_controls", "supplied.domain !== domain"),
    ),
    "status_label": GateOnly(
        reason="panels recompute the label from the status token; the host "
               "string is checked for drift and never displayed",
        gate=Reader("quick_controls",
                    "supplied.status_label !== labelForStatus(supplied.status)"),
    ),
    "source": GateOnly(
        reason="provenance identifies the producer and is shape-checked for "
               "trust; it is never rendered as row text",
        gate=Reader("quick_controls",
                    "!/^[a-z0-9_.:-]*$/.test(supplied.source)"),
    ),
})


def audit(*, published=None, snapshot_fields=None, facts=None,
          exceptions=None, panel_sources):
    """Check that every published fact has a reader, and return a summary.

    Every argument is injectable so a test can add a synthetic contract field
    or a synthetic panel and see the gate fail by name. The panel text is the
    caller's: this function performs no I/O.
    """
    if panel_sources is None:
        raise MissingPanel("<all>")
    for panel in PANELS:
        if panel not in panel_sources:
            raise MissingPanel(panel)
    published = published_fields() if published is None else published
    snapshot_fields = (published_snapshot_fields()
                       if snapshot_fields is None else snapshot_fields)
    facts = FACTS if facts is None else facts
    exceptions = GATE_ONLY if exceptions is None else exceptions

    names = {}
    for domain, fields in published.items():
        for field in fields:
            names.setdefault(field, []).append(domain)
    for field in snapshot_fields:
        names.setdefault(field, []).append("snapshot")

    for field in facts:
        if field not in names:
            raise UnknownContractField(field)

    for field, exception in exceptions.items():
        if field not in names:
            raise StaleException(
                field,
                "declared gate-only but the contract does not publish it")
        if not exception.reason.strip():
            raise UnjustifiedException(field, "no reason")
        if len(exception.reason) > MAX_REASON_CHARS:
            raise UnjustifiedException(
                field, f"a reason longer than {MAX_REASON_CHARS} characters")
        declared = facts.get(field)
        if declared is not None and declared.readers:
            raise StaleException(
                field, "declared gate-only but also declares a display reader")
        _check_anchor(exception.gate, field, panel_sources)

    displayed = 0
    for field, domains in sorted(names.items()):
        if field in exceptions:
            continue
        fact = facts.get(field)
        if fact is None or not fact.readers:
            raise UnreadContractField(domains, field)
        for reader in fact.readers:
            _check_anchor(reader, field, panel_sources)
        if (not fact.present.strip() or not fact.absent.strip()
                or fact.present == fact.absent):
            raise UnjustifiedException(
                field, "no distinct present/absent user-visible effect")
        displayed += 1

    for panel, declared in PANEL_ONLY.items():
        if panel not in GATE_FUNCTIONS:
            raise StaleException(panel, "panel-only names without a gate")
        text = panel_sources.get(panel)
        if text is None:
            raise MissingPanel(panel)
        live = gate_names(text, GATE_FUNCTIONS[panel])
        for name, reason in declared.items():
            if not reason.strip():
                raise UnjustifiedException(f"{panel}.{name}", "no reason")
            if name not in live:
                raise StaleException(
                    f"{panel}.{name}",
                    "declared panel-only but the gate never reads it")

    for panel, function in GATE_FUNCTIONS.items():
        text = panel_sources.get(panel)
        if text is None:
            raise MissingPanel(panel)
        live = gate_names(text, function)
        if not live:
            raise PanelDrift(panel, function)
        allowed = set(names) | set(PANEL_ONLY.get(panel, {}))
        for name in sorted(live - allowed):
            raise UnpublishedPanelField(panel, name)

    return MappingProxyType({
        "published": MappingProxyType(
            {domain: len(fields) for domain, fields in published.items()}),
        "snapshot": len(published_snapshot_fields()),
        "displayed": displayed,
        "gate_only": tuple(sorted(exceptions)),
    })


def _check_anchor(reader, field, panel_sources):
    if reader.panel not in PANELS:
        raise MissingPanel(reader.panel)
    text = panel_sources.get(reader.panel)
    if text is None:
        raise MissingPanel(reader.panel)
    if not reader.anchor or reader.anchor not in text:
        raise MissingReaderAnchor(reader.panel, field, reader.anchor)
