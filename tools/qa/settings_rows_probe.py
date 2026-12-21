#!/usr/bin/env python3
"""Print the Settings rows a host state would produce, without a display.

The Classic Settings panel renders four read-only host-status rows (Network,
Sound, Power, Session). Their text is assembled inside
``prototype/classic/SettingsPanel.qml`` from a bounded ``view(domain)`` answer:
a read-only marker, a state word, and a bounded detail value. Nothing outside
Qt can currently answer "given this host state, what would each row say?", so
every check of that panel is a source-reading test that never sees the string
a user reads.

This probe closes that gap. It takes a host state as a fixture tree -- the same
``/proc`` + ``/sys`` layout ``canopy_features/quick_controls/host_status_provider``
reads and the compiled shell consumes -- runs the real provider over it, maps
each reading into the view shape the compiled shell hands to QML (``domain``,
``status``, ``status_label``, ``source``, ``observed``, ``availability``,
``control``, ``settings``, ``detail_kind``, ``detail_value`` and the provider's
bounded raw ``detail``), and prints the sentence per domain.

A read-only row carries no value: ``value`` is empty in every row the panel
renders, and the observed fact (interface, card, percentage, desktop) appears
inside the sentence as the detail. The probe reports both so a reviewer can
compare the printed line with a screenshot without opening Qt.

The sentences are parsed out of ``SettingsPanel.qml`` itself: the marker, the
two refusal sentences, the label switch, the per-domain "nothing was observed"
switch, and the separators used to join them. No sentence is copied into this
file. If the QML stops matching the shape this probe models -- a renamed
marker, a collapsed refusal, a separator changed in one branch only -- the
probe exits 1 instead of printing text the panel would no longer render.

Modes
-----
* ``--fixture DIR`` with ``--source registered`` (default): one provider pass
  over DIR, one row per domain.
* ``--source absent``: no host-status source is connected (the compiled shell
  registered nothing).
* ``--source unreadable``: an adapter is registered but every read fails.
* ``--source control-offering``: the fixture's views claim a control is
  allowed. The panel refuses those views, so the rows must fall back to the
  unreadable sentence and must never read "Read-only".

Output is a human table by default and ``--json`` for a machine. Exit status is
0 when the rows were produced, 1 when the QML and the sentences it claims
disagree or when the requested host state cannot be produced, and 2 for bad
arguments.

The current panel routes the Power row through ``hostStatusAdapter()``: it
reads ``adapter.view("power")`` itself and names the state from
``powerStatusLabel``'s token switch. Session state is the three statements
type, seat and lock, and the read-only marker is the row's badge composed by
``rowAccessibleName``. This probe parses those functions instead of an older
sentence shape, so it fails closed when the panel changes again.

Read-only by construction: the provider opens every fixture file read-only
with its own byte caps, this tool writes nothing but stdout, and it never reads
the live ``/proc``/``/sys`` or the process environment.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

SCHEMA = "canopy.settings-rows.v1"
DEFAULT_QML = Path("prototype/classic/SettingsPanel.qml")
DOMAINS = ("network", "audio", "power", "session")
SOURCES = ("registered", "absent", "unreadable", "control-offering")

# Status tokens each domain may answer with, plus "unknown" (which the QML
# accepts everywhere and labels from its switch default). The probe refuses to
# run when the QML label switch stops covering one of these, because a missing
# case would silently render the "Unknown" sentence for a state the host really
# reported.
DOMAIN_STATUSES = {
    "network": ("connected", "disconnected"),
    "audio": ("muted", "unmuted"),
    "power": ("charging", "discharging"),
    "session": ("active", "locked", "suspended"),
}
REQUIRED_TOKENS = DOMAIN_STATUSES

_STRING_LITERAL = r'"(?:[^"\\]|\\.)*"'
_UNESCAPE = (("\\\\", "\\"), ('\\"', '"'))


class QmlDisagreement(ValueError):
    """The QML no longer matches the row sentences this probe models."""


class ProbeInputError(ValueError):
    """The fixture tree or the arguments cannot produce a host state."""


@dataclass(frozen=True)
class Row:
    """One rendered Settings row."""

    domain: str
    title: str
    badge: str
    state: str
    detail: str
    value: str
    sentence: str
    read_only: bool
    source: str

    def to_dict(self):
        return {
            "domain": self.domain,
            "title": self.title,
            "badge": self.badge,
            "readOnly": self.read_only,
            "state": self.state,
            "detail": self.detail,
            "value": self.value,
            "sentence": self.sentence,
            "source": self.source,
        }


@dataclass(frozen=True)
class Sentences:
    """Every literal this probe renders, parsed out of SettingsPanel.qml."""

    marker: str
    absent: str
    unreadable: str
    unknown_label: str
    labels: dict
    unreported: dict
    titles: dict
    power_detail_labels: dict
    power_status_labels: dict
    power_fallback: str
    audio_status_labels: dict
    audio_card_prefix: str
    audio_card_fallback: str
    badge_unavailable: str
    detail_separator: str
    marker_separator: str
    percent_suffix: str
    session_statements: dict

    def validate(self, domains):
        """Refuse a QML whose sentences contradict the rows this probe prints."""
        return _validate_sentences(self, domains)

    def to_dict(self):
        return {
            "marker": self.marker,
            "absent": self.absent,
            "unreadable": self.unreadable,
            "unknownLabel": self.unknown_label,
            "labels": dict(self.labels),
            "unreported": dict(self.unreported),
            "titles": dict(self.titles),
            "powerDetailLabels": dict(self.power_detail_labels),
            "powerStatusLabels": dict(self.power_status_labels),
            "powerFallback": self.power_fallback,
            "audioStatusLabels": dict(self.audio_status_labels),
            "audioCardPrefix": self.audio_card_prefix,
            "audioCardFallback": self.audio_card_fallback,
            "badgeUnavailable": self.badge_unavailable,
            "detailSeparator": self.detail_separator,
            "markerSeparator": self.marker_separator,
            "percentSuffix": self.percent_suffix,
            "sessionStatements": dict(self.session_statements),
        }


# ---------------------------------------------------------------------------
# QML parsing


def _unquote(literal):
    text = literal[1:-1]
    for escaped, plain in _UNESCAPE:
        text = text.replace(escaped, plain)
    return text


def _property_literal(source, name):
    pattern = re.compile(
        r"readonly\s+property\s+string\s+%s\s*:\s*(%s)"
        % (re.escape(name), _STRING_LITERAL), re.S)
    match = pattern.search(source)
    if not match:
        raise QmlDisagreement("SettingsPanel.qml has no string %r" % name)
    return _unquote(match.group(1))


def _property_string_list(source, name):
    pattern = re.compile(
        r"readonly\s+property\s+var\s+%s\s*:\s*\[(.*?)\]"
        % re.escape(name), re.S)
    match = pattern.search(source)
    if not match:
        raise QmlDisagreement("SettingsPanel.qml has no list %r" % name)
    return tuple(_unquote(item) for item in
                 re.findall(_STRING_LITERAL, match.group(1)))


def _function_body(source, name):
    """Return the braced body of ``function name(...)`` with comments dropped."""
    start = re.search(r"\bfunction\s+%s\s*\(" % re.escape(name), source)
    if not start:
        raise QmlDisagreement("SettingsPanel.qml has no function %r" % name)
    opening = source.find("{", start.end())
    if opening < 0:
        raise QmlDisagreement("function %r has no body" % name)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return _strip_comments(source[opening + 1:index])
    raise QmlDisagreement("function %r has an unbalanced body" % name)


def _strip_comments(text):
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            end = index + 1
            while end < len(text):
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == '"':
                    break
                end += 1
            out.append(text[index:end + 1])
            index = end + 1
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
            continue
        if text.startswith("/*", index):
            close = text.find("*/", index + 2)
            index = len(text) if close < 0 else close + 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _switch(body):
    """``case "x": return "y"`` map plus the ``default`` literal."""
    cases = dict(re.findall(
        r'case\s+(%s)\s*:\s*return\s+(%s)' % (_STRING_LITERAL, _STRING_LITERAL),
        body))
    default = re.search(
        r'default\s*:\s*return\s+(%s)' % _STRING_LITERAL, body)
    return ({_unquote(key): _unquote(value) for key, value in cases.items()},
            None if default is None else _unquote(default.group(1)))


def _return_literals(body):
    return [_unquote(item) for item in
            re.findall(r'\breturn\s+(%s)' % _STRING_LITERAL, body)]


def load_sentences(qml_path):
    """Parse every row literal out of SettingsPanel.qml and validate it."""
    path = Path(qml_path)
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as error:
        raise QmlDisagreement("cannot read %s: %s" % (path, error)) from None
    source = source.replace("\r\n", "\n")

    status_body = _function_body(source, "hostStatusLabel")
    labels, unknown_label = _switch(status_body)
    if unknown_label is None:
        raise QmlDisagreement("hostStatusLabel has no default sentence")

    unreported_body = _function_body(source, "hostUnreportedSentence")
    unreported, _ = _switch(unreported_body)

    title_body = _function_body(source, "titleFor")
    titles, title_default = _switch(title_body)
    if title_default is None:
        raise QmlDisagreement("titleFor has no default title")

    # Current trunk routes Power through hostStatusAdapter(): the panel reads
    # adapter.view("power") itself and names the state from powerStatusLabel's
    # token switch, not from a kernel detail string. Derive it from that switch.
    power_body = _function_body(source, "powerStatusLabel")
    power_status_labels, power_fallback = _switch(power_body)
    if not power_status_labels:
        raise QmlDisagreement("powerStatusLabel is not a status-token switch")
    power_detail_labels = {}

    audio_body = _function_body(source, "audioStatusLabel")
    audio_status_labels = {
        _unquote(k): _unquote(v) for k, v in re.findall(
            r'if\s*\(\s*view\.status\s*===\s*(%s)\s*\)\s*return\s+(%s)'
            % (_STRING_LITERAL, _STRING_LITERAL), audio_body)}
    card_prefix = re.search(
        r'return\s+(%s)\s*\+\s*view\.detail_value' % _STRING_LITERAL, audio_body)
    if card_prefix is None:
        raise QmlDisagreement(
            "audioStatusLabel no longer joins a card name with a separator")

    # The announced row is composed in rowAccessibleName: title, badge and
    # sentence joined by one em dash. The read-only marker is the badge; it is
    # no longer a prefix inside hostStateSentence as the older panel had it.
    accessible_body = _function_body(source, "rowAccessibleName")
    row_join = re.search(r'\.join\(\s*(%s)\s*\)' % _STRING_LITERAL,
                         accessible_body)
    if row_join is None:
        raise QmlDisagreement(
            "rowAccessibleName no longer joins the row parts")
    marker_separator = _unquote(row_join.group(1))

    sentence_body = _function_body(source, "hostStateSentence")
    separators = {
        _unquote(value) for value in re.findall(
            r'\bstate\s*\+=\s*(%s)\s*\+\s*view\.detail_value'
            % _STRING_LITERAL, sentence_body)}
    if len(separators) != 1:
        raise QmlDisagreement(
            "hostStateSentence joins detail with %d different separators"
            % len(separators))

    percent = re.search(
        r'view\.detail_value\s*\+\s*(%s)' % _STRING_LITERAL, sentence_body)
    if percent is None:
        raise QmlDisagreement(
            "hostStateSentence no longer appends a percent suffix")

    # Power's adapter branch must use the same separator and suffix; a change
    # in one branch only is a disagreement, not a sentence the probe may invent.
    power_branch = re.search(
        r'return\s+label\s*\+\s*(%s)\s*\+\s*value\s*\+\s*(%s)'
        % (_STRING_LITERAL, _STRING_LITERAL), sentence_body)
    if power_branch is None:
        raise QmlDisagreement(
            "hostStateSentence no longer appends Power detail from the adapter")
    if (_unquote(power_branch.group(1)) != next(iter(separators))
            or _unquote(power_branch.group(2)) != _unquote(percent.group(1))):
        raise QmlDisagreement(
            "Power adapter branch and hostStateSentence use different separators")
    for called in ("hostStatusAdapter()", 'adapter.view("power")',
                   "powerStatusLabel(view.status)",
                   "view.status_label !== label",
                   'view.detail_kind === "battery"',
                   'hostUnreportedSentence("power")'):
        if called not in sentence_body:
            raise QmlDisagreement(
                "hostStateSentence no longer calls %s" % called)

    session_body = _function_body(source, "sessionStatusLabel")
    if "return sessionStatement(view)" not in session_body:
        raise QmlDisagreement(
            "sessionStatusLabel no longer states the three session facts")
    statement_body = _function_body(source, "sessionStatement")
    session_separators = {
        _unquote(value) for value in re.findall(
            r'\+\s*(%s)\s*\+\s*session' % _STRING_LITERAL, statement_body)}
    if session_separators != separators:
        raise QmlDisagreement(
            "sessionStatement and hostStateSentence disagree on the separator")

    type_body = _function_body(source, "sessionTypeStatementFor")
    session_types, type_default = _switch(type_body)
    type_statement_body = _function_body(source, "sessionTypeStatement")
    type_fallback = re.search(
        r'return\s+statement\s*===\s*""\s*\?\s*(%s)' % _STRING_LITERAL,
        type_statement_body)
    if type_fallback is None:
        raise QmlDisagreement(
            "sessionTypeStatement lost its unknown-type sentence")
    seat_body = _function_body(source, "sessionSeatStatement")
    seat_prefix = re.search(
        r'return\s+(%s)\s*\+\s*view\.seat' % _STRING_LITERAL, seat_body)
    if seat_prefix is None:
        raise QmlDisagreement("sessionSeatStatement no longer prefixes the seat")
    lock_body = _function_body(source, "sessionLockStatement")
    lock_true = re.search(
        r'view\.locked\s*===\s*true\)\s*return\s+(%s)' % _STRING_LITERAL,
        lock_body)
    lock_false = re.search(
        r'view\.locked\s*===\s*false\)\s*return\s+(%s)' % _STRING_LITERAL,
        lock_body)
    lock_returns = _return_literals(lock_body)
    if lock_true is None or lock_false is None or not lock_returns:
        raise QmlDisagreement("sessionLockStatement lost a lock sentence")
    session_statements = {
        "types": session_types,
        "type_default": type_default or "",
        "type_fallback": _unquote(type_fallback.group(1)),
        "seat_prefix": _unquote(seat_prefix.group(1)),
        "seat_returns": _return_literals(seat_body),
        "lock_true": _unquote(lock_true.group(1)),
        "lock_false": _unquote(lock_false.group(1)),
        "lock_fallback": lock_returns[-1],
        "separator": next(iter(session_separators)),
    }

    badge_body = _function_body(source, "rowBadgeFor")
    if "viewFor(key).readOnly === true ? readonlyMarker" not in badge_body:
        raise QmlDisagreement(
            "rowBadgeFor no longer contrasts the marker with another badge")
    badge_returns = _return_literals(_function_body(source, "rowBadgeText"))
    if not badge_returns:
        raise QmlDisagreement("rowBadgeText returns no badge")

    sentences = Sentences(
        marker=_property_literal(source, "readonlyMarker"),
        absent=_property_literal(source, "hostStatusAbsent"),
        unreadable=_property_literal(source, "hostStatusUnreadable"),
        unknown_label=unknown_label,
        labels=labels,
        unreported=unreported,
        titles=titles,
        power_detail_labels=power_detail_labels,
        power_status_labels=power_status_labels,
        power_fallback=power_fallback,
        audio_status_labels=audio_status_labels,
        audio_card_prefix=_unquote(card_prefix.group(1)),
        audio_card_fallback=_return_literals(audio_body)[-1],
        badge_unavailable=badge_returns[-1],
        detail_separator=separators.pop(),
        marker_separator=marker_separator,
        percent_suffix=_unquote(percent.group(1)),
        session_statements=session_statements,
    )
    sentences.validate(_property_string_list(source, "statusDomains"))
    return sentences


def _check(condition, message):
    if not condition:
        raise QmlDisagreement(message)


def _validate_sentences(sentences, domains):
    """Refuse a QML whose sentences contradict the rows this probe prints."""
    domains = tuple(domains)
    _check(domains == DOMAINS,
           "SettingsPanel.qml hosts %s, probe models %s"
           % (", ".join(domains), ", ".join(DOMAINS)))

    marker = sentences.marker
    _check("read" in marker.lower() and "only" in marker.lower(),
           "readonlyMarker %r does not claim read-only" % marker)
    _check(sentences.marker_separator.strip() != "",
           "readonlyMarker is joined by a blank separator")
    _check(sentences.detail_separator.strip() != "",
           "detail values are joined by a blank separator")
    _check(sentences.badge_unavailable != marker,
           "the refused badge reuses the read-only marker")

    for name, sentence in (("hostStatusAbsent", sentences.absent),
                           ("hostStatusUnreadable", sentences.unreadable)):
        _check(sentence.startswith("Unavailable"),
               "%s %r is not an Unavailable sentence" % (name, sentence))
        _check(not sentence.startswith(marker),
               "%s %r claims the read-only marker" % (name, sentence))
    _check(sentences.absent != sentences.unreadable,
           "an absent source and an unreadable one share one sentence")

    _check(set(sentences.unreported) == set(domains),
           "hostUnreportedSentence covers %s, domains are %s"
           % (sorted(sentences.unreported), list(domains)))
    seen = {sentences.absent, sentences.unreadable}
    for domain in domains:
        sentence = sentences.unreported[domain]
        _check(sentence.startswith("Unavailable"),
               "unreported %s %r is not an Unavailable sentence"
               % (domain, sentence))
        _check(sentence not in seen,
               "unreported %s reuses another refusal sentence" % domain)
        seen.add(sentence)

    for domain, tokens in REQUIRED_TOKENS.items():
        for token in tokens:
            _check(token in sentences.labels,
                   "hostStatusLabel no longer labels %r" % token)
        _check(domain in sentences.titles,
               "titleFor no longer titles %r" % domain)
    for token in ("charging", "discharging", "full", "not_charging"):
        _check(token in sentences.power_status_labels
               and sentences.power_status_labels[token] != "",
               "powerStatusLabel lost the %s sentence" % token)
    _check(sentences.power_fallback == "",
           "powerStatusLabel's unknown token is not the empty sentence")
    _check("muted" in sentences.audio_status_labels
           and "unmuted" in sentences.audio_status_labels,
           "audioStatusLabel lost a mute sentence")
    _check(sentences.audio_card_prefix.endswith(sentences.detail_separator),
           "audio card prefix %r does not end with the detail separator"
           % sentences.audio_card_prefix)
    _check(sentences.badge_unavailable.startswith("Unavailable"),
           "rowBadgeText lost the Unavailable badge")
    st = sentences.session_statements
    _check("x11" in st["types"] and st["type_fallback"] != "",
           "sessionTypeStatement lost a type sentence")
    _check(bool(st["seat_returns"]) and st["seat_returns"][-1] != "",
           "sessionSeatStatement lost its unknown-seat sentence")
    _check(st["separator"] == sentences.detail_separator,
           "session and host state use different separators")
    return sentences


# ---------------------------------------------------------------------------
# Host fixture tree -> view dict (mirrors the compiled backend's view())


def _env_from_tree(root):
    path = root / "env.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProbeInputError("fixture env.json is unreadable: %s" % error) from None
    if not isinstance(payload, dict):
        raise ProbeInputError("fixture env.json must be an object")
    allowed = {}
    for key in ("XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"):
        value = payload.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ProbeInputError("fixture env.json %s must be a string" % key)
        allowed[key] = value
    return allowed


def _decision(reason):
    return {"allowed": False, "reason": reason, "disclosure": ""}


def _view(sentences, domain, *, status, detail_kind=None, detail_value=None,
          detail=None, observed, source, status_label=None, extra=None):
    return {
        "domain": domain,
        "status": status,
        "status_label": (status_label if status_label is not None else
                         sentences.labels.get(status, sentences.unknown_label)),
        "source": source,
        "observed": observed,
        "availability": "AVAILABLE" if observed else "UNAVAILABLE",
        "control": _decision(
            "privileged-host-change" if domain in ("power", "session")
            else "no-host-interface"),
        "settings": _decision("bridge-disabled"),
        "detail_kind": detail_kind,
        "detail_value": detail_value,
        "detail": detail,
        **(extra or {}),
    }


def views_from_tree(sentences, root):
    """One provider pass over the fixture tree, mapped to the QML view shape."""
    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    try:
        from canopy_features.quick_controls.host_status_provider import (
            HostPaths, HostStatusError, probe)
    except ImportError as error:  # pragma: no cover - repo layout guard
        raise ProbeInputError(
            "host status provider is not importable: %s" % error) from None

    root = Path(root)
    if not root.is_dir():
        raise ProbeInputError("fixture tree %s is not a directory" % root)
    root = root.resolve()
    lock_signal = root / "run" / "lock-signal"
    sink = root / "pulse" / "default_sink"
    try:
        paths = HostPaths(
            proc_route=str(root / "proc" / "net" / "route"),
            sys_class_net=str(root / "sys" / "class" / "net"),
            proc_asound_cards=str(root / "proc" / "asound" / "cards"),
            sys_power_supply=str(root / "sys" / "power_supply"),
            default_sink=str(sink) if sink.exists() else None,
            lock_signal=str(lock_signal) if lock_signal.exists() else None,
        )
        status = probe(environ=_env_from_tree(root), paths=paths)
    except HostStatusError as error:
        raise ProbeInputError("fixture tree refused: %s" % error) from None
    except OSError as error:
        raise ProbeInputError("fixture tree unreadable: %s" % error) from None

    views = {}
    network = status.network
    if network.available:
        value = network.value
        views["network"] = _view(
            sentences, "network",
            status="connected" if value.connected else "disconnected",
            detail_kind="interface" if value.connected else None,
            detail_value=value.interface if value.connected else None,
            observed=True, source="host-status")
    else:
        views["network"] = _unobserved(sentences, "network")

    audio = status.audio
    if audio.available:
        views["audio"] = _view(
            sentences, "audio", status="unknown",
            detail_kind="audio_card", detail_value=audio.value.card_name,
            observed=True, source="host-status")
    else:
        views["audio"] = _unobserved(sentences, "audio")

    power = status.power
    if power.available:
        value = power.value
        # hostStatusAdapter's power branch checks status_label against
        # powerStatusLabel, not hostStatusLabel; model the adapter's view.
        views["power"] = _view(
            sentences, "power", status=value.status,
            status_label=sentences.power_status_labels.get(
                value.status, sentences.power_fallback),
            detail_kind="battery", detail_value=value.percent,
            detail=value.detail, observed=True, source="host-status")
    else:
        views["power"] = _unobserved(sentences, "power")

    session = status.session
    if session.available:
        value = session.value
        locked = value.locked is True
        if value.desktop:
            kind, detail_value = "desktop", value.desktop
        elif value.session_type:
            kind, detail_value = "session_type", value.session_type
        else:
            kind, detail_value = None, None
        views["session"] = _view(
            sentences, "session",
            status="locked" if locked else "active",
            detail_kind=kind, detail_value=detail_value,
            observed=True, source="host-status",
            extra={"session_type": value.session_type or None,
                   "seat": value.seat or None,
                   "desktop": value.desktop or None,
                   "locked": value.locked})
    else:
        views["session"] = _unobserved(sentences, "session")
    return views


def _unobserved(sentences, domain):
    return _view(sentences, domain, status="unknown", observed=False,
                 source="none")


# ---------------------------------------------------------------------------
# View acceptance and sentence composition (mirrors hostStateSentence)


def _bounded_detail(kind, value):
    if kind in (None, ""):
        return value in (None, "")
    if kind == "interface":
        return isinstance(value, str) and re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,15}", value) is not None
    if kind == "audio_card":
        return isinstance(value, str) and re.fullmatch(
            r"[\x20-\x7e]{1,64}", value) is not None
    if kind == "battery":
        return (isinstance(value, int) and not isinstance(value, bool)
                and 0 <= value <= 100)
    if kind == "desktop":
        return isinstance(value, str) and re.fullmatch(
            r"[A-Za-z0-9_.-]{1,32}", value) is not None
    if kind == "session_type":
        return isinstance(value, str) and re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,16}", value) is not None
    return False


def _bounded_decision(decision):
    return (isinstance(decision, dict)
            and isinstance(decision.get("allowed"), bool)
            and isinstance(decision.get("reason"), str)
            and len(decision["reason"]) <= 32
            and isinstance(decision.get("disclosure"), str)
            and len(decision["disclosure"]) <= 128)


def accept_view(sentences, domain, view):
    """Return the view only when the panel would accept it as read-only."""
    if not isinstance(view, dict):
        return None
    status = view.get("status")
    if domain == "power" and status in sentences.power_status_labels:
        # The adapter branch validates the power token against
        # powerStatusLabel, not hostStatusLabel's mixed vocabulary.
        label = sentences.power_status_labels[status]
        known = label != ""
    else:
        label = sentences.labels.get(status, sentences.unknown_label)
        known = (status == "unknown"
                 or status in DOMAIN_STATUSES.get(domain, ()))
    detail = view.get("detail")
    if not (
            view.get("domain") == domain
            and known
            and view.get("status_label") == label
            and isinstance(view.get("source"), str)
            and len(view["source"]) <= 64
            and re.fullmatch(r"[a-z0-9_.:-]*", view["source"]) is not None
            and isinstance(view.get("observed"), bool)
            and view.get("availability") in ("AVAILABLE", "UNAVAILABLE")
            and _bounded_decision(view.get("control"))
            and view["control"]["allowed"] is False
            and _bounded_decision(view.get("settings"))
            and _bounded_detail(view.get("detail_kind"),
                                view.get("detail_value"))
            and (detail is None
                 or (isinstance(detail, str) and len(detail) <= 32
                     and re.fullmatch(r"[\x20-\x7e]*", detail) is not None))):
        return None
    return view


def _bounded_percent(value):
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= 100)


def state_text(sentences, domain, view):
    """The state half of the sentence, without the read-only prefix."""
    status = view["status"]
    kind = view.get("detail_kind")
    value = view.get("detail_value")
    if domain == "network":
        text = sentences.labels[status]
        if status == "connected" and kind == "interface":
            text += sentences.detail_separator + value
        return text
    if domain == "audio":
        if status in sentences.audio_status_labels:
            return sentences.audio_status_labels[status]
        if kind == "audio_card" and isinstance(value, str):
            return sentences.audio_card_prefix + value
        return sentences.audio_card_fallback
    if domain == "power":
        # Mirror hostStateSentence's hostStatusAdapter branch: the token and
        # its published label must agree, or the panel renders no sentence.
        label = sentences.power_status_labels.get(status,
                                                   sentences.power_fallback)
        if label == "" or view.get("status_label") != label:
            return ""
        text = label
        if kind == "battery" and _bounded_percent(value):
            text += sentences.detail_separator + str(value)
            text += sentences.percent_suffix
        return text
    if domain == "session":
        st = sentences.session_statements
        if kind in ("desktop", "session_type"):
            token = view.get("session_type")
            if token not in st["types"] and kind == "session_type" \
                    and isinstance(value, str):
                token = value
            if token not in st["types"]:
                token = st["type_default"]
            seat = view.get("seat")
            if isinstance(seat, str) and re.fullmatch(
                    r"[A-Za-z0-9_.:-]{1,64}", seat) is not None:
                seat_text = st["seat_prefix"] + seat
            else:
                seat_text = st["seat_returns"][-1]
            locked = view.get("locked")
            if locked is True:
                lock_text = st["lock_true"]
            elif locked is False:
                lock_text = st["lock_false"]
            else:
                lock_text = st["lock_fallback"]
            return st["separator"].join(
                (st["types"].get(token, st["type_fallback"]),
                 seat_text, lock_text))
        return sentences.labels.get(status, sentences.unknown_label)
    return ""


def sentence_for(sentences, domain, view):
    accepted = accept_view(sentences, domain, view)
    if accepted is None:
        return sentences.unreadable
    if accepted["observed"] is not True:
        return sentences.unreported[domain]
    text = state_text(sentences, domain, accepted)
    if text == "":
        raise QmlDisagreement(
            "an observed %s row has no sentence from the current QML" % domain)
    sentence = sentences.marker + sentences.marker_separator + text
    _check(not sentence.startswith("Unavailable"),
           "an observed %s row would render %r" % (domain, sentence))
    return sentence


def build_rows(sentences, *, fixture=None, source="registered"):
    """Produce one row per domain for the requested host state."""
    if source not in SOURCES:
        raise ProbeInputError("unknown source %r" % source)
    views = {}
    if source in ("registered", "control-offering"):
        if fixture is None:
            raise ProbeInputError("--source %s needs --fixture" % source)
        views = views_from_tree(sentences, fixture)
        if source == "control-offering":
            for view in views.values():
                view["control"] = {"allowed": True, "reason": "ok",
                                   "disclosure": ""}

    rows = []
    for domain in DOMAINS:
        if source == "absent":
            sentence = sentences.absent
            state, detail, view_source = "", "", "none"
        elif source == "unreadable":
            sentence = sentences.unreadable
            state, detail, view_source = "", "", "none"
        else:
            view = views[domain]
            sentence = sentence_for(sentences, domain, view)
            accepted = accept_view(sentences, domain, view)
            if accepted is not None and accepted["observed"] is True:
                state = state_text(sentences, domain, accepted)
                detail = _detail_text(accepted)
                view_source = "host-status"
            else:
                state, detail, view_source = "", "", "none"
        read_only = sentence.startswith(sentences.marker + sentences.marker_separator)
        rows.append(Row(
            domain=domain,
            title=sentences.titles.get(domain, domain),
            badge=sentences.marker if read_only else sentences.badge_unavailable,
            state=state,
            detail=detail,
            value="",
            sentence=sentence,
            read_only=read_only,
            source=view_source,
        ))
    return rows


def _detail_text(view):
    kind = view.get("detail_kind")
    value = view.get("detail_value")
    if kind in ("interface", "audio_card", "desktop", "session_type") \
            and isinstance(value, str):
        return value
    if kind == "battery" and isinstance(value, int):
        return str(value) + "%"
    return ""


# ---------------------------------------------------------------------------
# Rendering


def render_table(rows, *, fixture=None, source="registered", qml=None):
    header = ("domain", "title", "badge", "detail", "sentence")
    widths = [len(item) for item in header]
    for row in rows:
        widths[0] = max(widths[0], len(row.domain))
        widths[1] = max(widths[1], len(row.title))
        widths[2] = max(widths[2], len(row.badge))
        widths[3] = max(widths[3], len(row.detail))

    def line(values):
        cells = [values[index].ljust(widths[index])
                 for index in range(len(values) - 1)]
        cells.append(values[-1])
        return "  ".join(cells).rstrip()

    out = []
    where = fixture if fixture is not None else "(no host state)"
    out.append("settings rows: %s (source: %s)" % (where, source))
    if qml is not None:
        out.append("qml: %s" % qml)
    out.append("")
    out.append(line(header))
    out.append("  ".join("-" * width for width in widths))
    for row in rows:
        out.append(line((row.domain, row.title, row.badge, row.detail,
                         row.sentence)))
    return "\n".join(out)


def render_json(rows, sentences, *, fixture=None, source="registered", qml=None):
    return {
        "schema": SCHEMA,
        "fixture": None if fixture is None else str(fixture),
        "source": source,
        "qml": None if qml is None else str(qml),
        "rows": [row.to_dict() for row in rows],
        "sentences": sentences.to_dict(),
    }


def build_parser():
    parser = argparse.ArgumentParser(
        description="Print the Settings rows a host state would produce.")
    parser.add_argument("--fixture", type=Path, default=None,
                        help="fixture tree mirroring /proc and /sys")
    parser.add_argument("--source", choices=SOURCES, default="registered",
                        help="host-status source state (default: registered)")
    parser.add_argument("--qml", type=Path, default=None,
                        help="SettingsPanel.qml to parse (default: repo copy)")
    parser.add_argument("--json", action="store_true",
                        help="emit machine JSON instead of a table")
    return parser


def _default_qml():
    return Path(__file__).resolve().parents[2] / DEFAULT_QML


def main(argv=None):
    args = build_parser().parse_args(argv)
    qml = args.qml if args.qml is not None else _default_qml()
    try:
        sentences = load_sentences(qml)
        rows = build_rows(sentences, fixture=args.fixture, source=args.source)
    except (QmlDisagreement, ProbeInputError) as error:
        print("FAIL: %s" % error, file=sys.stderr)
        return 1
    if args.json:
        payload = render_json(rows, sentences, fixture=args.fixture,
                              source=args.source, qml=qml)
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_table(rows, fixture=args.fixture, source=args.source,
                          qml=qml))
    return 0


if __name__ == "__main__":
    sys.exit(main())
