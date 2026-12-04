"""Row-sentence agreement: one gate that reads a row's badge and its sentence together.

`docs/QUALITY.md` (as corrected by #1083) lists the defect classes this project
has shipped. The first is "a row sentence contradicts its own badge", and its
catcher column reads `nothing`. The guest run that produced this gate showed the
shape of it: a Network row painting an `UNAVAILABLE` badge over `Connected ·
enp0s3`, and a Sound row printing the same sentence twice in one glance.

What this module proves
-----------------------
For every row of every panel that paints a badge and a sentence, the two agree
under four rules. The rows are enumerated from each panel's own data (`domains`
in the quick-controls overlay, `keys` in the settings panel), and the badge and
sentence are the panel's own functions evaluated on a representative host view,
not strings copied into this file.

What it does not prove
----------------------
Nothing here compiles Qt, opens a window, clicks a control, or reads a real
host. The views fed to the panels are dictionaries shaped like the adapter's
`view()`; the trust gate that validates a real adapter (`trustedView`,
`viewFor`) is exercised elsewhere. It proves the row's *text*, which is what the
guest saw contradict itself.

Why the gate is red on the trunk it lands on
--------------------------------------------
Two open fixes are what make the rows coherent: #1012 gives the overlay a
`READ_ONLY` badge and a status-source sentence, and #1042 gives the settings
panel read-only host-status rows. Neither is merged. A gate that arrives before
its fixes must fail on the rows they repair and name them; it must not be
written to expect the defect. So the violation list is computed from whatever
the panel does today, and `test_a_row_never_contradicts_its_badge` fails by
listing the rows that contradict -- and passes by itself once #1012 lands,
because the same evaluation then yields a `Read-only` badge whose sentence
states the observation.
"""
from __future__ import annotations

import re
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# The JS-subset evaluator from #1074 (`test/quick-controls-state-behaviour-
# 20261204`). It evaluates the panel's real function bodies in-process; an
# unsupported construct raises instead of guessing. Only the parser and the
# statement executor are used here, so this module owns its own environment
# (the overlay and the settings panel do not share a function list).
import test_classic_quick_controls_state as evaluator  # noqa: E402


class RowAgreementError(AssertionError):
    """The gate could not read a panel's rows. Fail closed, never pass empty."""


@dataclass(frozen=True)
class Panel:
    name: str
    path: str
    row_list: str
    delegate_model: str
    delegate_object: str


PANELS = (
    Panel("quick controls", "prototype/classic/QuickControlsOverlay.qml",
          "domains", "quickControls.domains", "canopyQuickControlRow"),
    Panel("settings", "prototype/classic/SettingsPanel.qml",
          "keys", "settingsPanel.keys", "canopySettingsRow"),
)


@dataclass(frozen=True)
class Row:
    """One row as the panel paints it: the state, its badge, and its sentence."""

    panel: str
    key: str
    scenario: str
    state: str
    badge: str | None
    sentence: str
    disclosure: str
    sentence_is_disclosure: bool = False

    @property
    def name(self) -> str:
        return "%s/%s [%s]" % (self.panel, self.key, self.scenario)


@dataclass(frozen=True)
class Rule:
    code: str
    requirement: str
    source: str
    source_row: str


RULES = (
    Rule(
        "r1",
        "an UNAVAILABLE badge may not sit above a sentence that asserts"
        " an observation",
        "#1074 oracle table, row 'unobserved' (expected tuple)",
        'unavailable | UNAVAILABLE |'
        ' "Unavailable \\u2014 no host status source is connected"',
    ),
    Rule(
        "r2",
        "an AVAILABLE/READY badge requires an observation clause",
        "#1074 oracle table, row 'observed healthy' (expected tuple)",
        'available | AVAILABLE | "Connected \\u00b7 enp0s3"',
    ),
    Rule(
        "r3",
        "a Read-only badge must still state what was observed",
        "#1074 oracle table, row 'observed read-only'; #1012 table row 2",
        'read-only | Read-only | "Connected \\u00b7 enp0s3"',
    ),
    Rule(
        "r4",
        "the row sentence may not repeat another line of the same row verbatim",
        "the row's two labels (statusFor, disclosureFor) and the guest Sound row;"
        " #1042 SettingsPanel: 'the status sentence below never repeats it"
        " [the badge]'",
        'unavailable | UNAVAILABLE |'
        ' "Unavailable \\u2014 audio control bridge is disabled"'
        " (the same text its disclosure line prints)",
    ),
)

RULE_BY_CODE = {rule.code: rule for rule in RULES}

UNAVAILABLE_BADGES = {"unavailable"}
AVAILABLE_BADGES = {"available", "ready"}
READ_ONLY_BADGES = {"read-only", "read only", "readonly", "read_only"}
# Deliberately outside the three families above: "Editable" describes a write
# contract, not an observation. #1042 paints it for rows the adapter may write,
# and their sentence is the store's, so r2 does not apply to them.
EDITABLE_BADGES = {"editable"}

UNKNOWN_LABEL = "Unknown \u2014 no host status"


# ---------------------------------------------------------------------------
# Reading a panel
# ---------------------------------------------------------------------------
def _source(panel: Panel) -> str:
    path = ROOT / panel.path
    if not path.is_file():
        raise RowAgreementError("panel source is missing: %s" % path)
    return path.read_text(encoding="utf-8")


def _list_property(text: str, name: str, panel_name: str) -> tuple[str, ...]:
    match = re.search(r"readonly property var %s:\s*\[([^\]]*)\]"
                      % re.escape(name), text, re.S)
    if match is None:
        raise RowAgreementError(
            "%s: no `readonly property var %s: [...]` to enumerate rows from"
            % (panel_name, name))
    return tuple(re.findall(r'"([^"]+)"', match.group(1)))


def _row_keys(text: str, panel: Panel) -> tuple[str, ...]:
    """The rows a panel paints, read from the panel's own list property."""
    keys = _list_property(text, panel.row_list, panel.name)
    if not keys:
        raise RowAgreementError("%s: %s is empty; the gate would pass vacuously"
                                % (panel.name, panel.row_list))
    if len(set(keys)) != len(keys):
        raise RowAgreementError("%s: %s repeats a row" % (panel.name, panel.row_list))
    return keys


def _assert_delegate_paints_rows(panel: Panel, text: str) -> None:
    """The row delegate must still be the one that paints the panel's own list.

    Without this, a panel could keep its `domains` property for something else
    and paint a literal list, and the gate would read rows nobody sees.
    """
    if re.search(r"model:\s*%s\s*delegate:[\s\S]{0,600}?objectName:\s*\"%s\""
                 % (re.escape(panel.delegate_model),
                    re.escape(panel.delegate_object)), text) is None:
        raise RowAgreementError(
            "%s: no delegate binds `model: %s` and paints objectName %r; the"
            " gate cannot claim it enumerates the painted rows"
            % (panel.name, panel.delegate_model, panel.delegate_object))


def _bind(params, body, shared):
    """Wrap a parsed QML function body, the same way the #1074 probe does."""

    def call(*arguments):
        local = dict(shared)
        local.update(zip(params, arguments))
        try:
            evaluator._js_execute(body, local)
        except evaluator._JsReturn as returned:
            return returned.value
        return evaluator.UNDEFINED

    return call


def _expand_compound_assignment(text: str) -> str:
    """Rewrite `x += y` as `x = x + y` for the #1074 JS subset.

    The subset has no compound assignment, and #1042's `hostStateSentence()`
    builds its detail suffix with `state += " · " + value`. The rewrite keeps
    the meaning; it is applied to the text handed to the parser only, so the
    bytes under test are untouched.
    """
    return re.sub(r"\b([A-Za-z_$][\w$]*)\s*\+=\s*([^;\n]+)",
                  r"\1 = \1 + \2", text)


def _environment(text: str, extra_functions: tuple[str, ...] = ()) -> dict:
    """Evaluate the panel's status functions with no host attached."""
    text = _expand_compound_assignment(text)
    env = evaluator.qml_status_env(text)
    env["__regex__"] = evaluator._JsRegex
    for name in extra_functions:
        if name in env:
            continue
        if re.search(r"function\s+%s\s*\(" % re.escape(name), text) is None:
            continue
        params, body = evaluator._qml_function_ast(text, name)
        env[name] = _bind(params, body, env)
    return env


def _function_text(text: str, name: str) -> str:
    match = re.search(r"function\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), text)
    if match is None:
        raise RowAgreementError("no function %s() in the panel" % name)
    depth = 0
    for index in range(match.end() - 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[match.start():index + 1]
    raise RowAgreementError("unbalanced function %s()" % name)


def observation_vocabulary(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The panel's own observation words and prefixes.

    A sentence asserts an observation when it names one of the status words the
    panel itself maps (`labelForStatus` in the overlay, `hostStatusLabel` in the
    settings panel once #1042 lands), carries a percentage, or opens with one of
    the presence prefixes `observedSentence` builds ("Sound card present",
    "Battery present"). Nothing here is a word this module chose.
    """
    labels: list[str] = []
    for name in ("labelForStatus", "hostStatusLabel"):
        if re.search(r"function\s+%s\s*\(" % re.escape(name), text) is None:
            continue
        body = _function_text(text, name)
        labels.extend(re.findall(r'case\s+"[^"]*":\s*return\s+"([^"]*)"', body))
        labels.extend(re.findall(r"default:\s*return\s+\"([^\"]*)\"", body))
    labels = [label for label in labels if label and label != UNKNOWN_LABEL]
    prefixes: list[str] = []
    if re.search(r"function\s+observedSentence\s*\(", text):
        body = _function_text(text, "observedSentence")
        prefixes = re.findall(r'return\s+"([^"]*?)"\s*\+', body)
        prefixes = [prefix for prefix in prefixes if prefix.endswith("\u00b7 ")]
    return tuple(dict.fromkeys(labels)), tuple(dict.fromkeys(prefixes))


def _badge_family(badge: str | None) -> str:
    if badge is None:
        return "none"
    word = badge.strip().casefold()
    if word in UNAVAILABLE_BADGES:
        return "unavailable"
    if word in AVAILABLE_BADGES:
        return "available"
    if word in READ_ONLY_BADGES:
        return "read-only"
    if word in EDITABLE_BADGES:
        return "editable"
    if word == "pending":
        return "pending"
    raise RowAgreementError("badge %r is not in any rule's vocabulary" % badge)


def asserts_observation(sentence: str, vocabulary) -> str | None:
    """Return the observation clause the sentence carries, or None."""
    labels, prefixes = vocabulary
    for label in labels:
        if label in sentence:
            return label
    match = re.search(r"\d+\s*%", sentence)
    if match:
        return match.group(0)
    for prefix in prefixes:
        if sentence.startswith(prefix):
            return prefix.strip()
    return None


# ---------------------------------------------------------------------------
# Enumerating the rows
# ---------------------------------------------------------------------------
_QUICK_DETAIL = {
    "network": {"status": "connected", "detail_kind": "interface",
                "detail_value": "enp0s3"},
    "audio": {"status": "unmuted", "detail_kind": "volume", "detail_value": 40},
    "power": {"status": "discharging", "power_state": "discharging",
              "power_row": "On battery \u00b7 87%"},
    "session": {"status": "active", "detail_kind": "session_type",
                "detail_value": "wayland"},
}

# The denial each domain's control carries at the trunk, by the panel's own
# `defaultControlDisclosure(domain)` and the reason table `stateByReason`.
_QUICK_DENIAL = {
    "network": "no-host-interface",
    "audio": "bridge-disabled",
    "power": "privileged-host-change",
    "session": "privileged-host-change",
}

QUICK_SCENARIOS = (
    ("observed-allowed", "ok", True),
    ("observed-denied", None, True),
    ("unobserved", None, False),
    ("pending", "no-host-observation", False),
)


def _quick_rows(text: str, keys: tuple[str, ...]) -> list[Row]:
    env = _environment(text, ("disclosureForReason", "defaultControlDisclosure"))
    words = vocabulary()
    rows = []
    for domain in keys:
        for scenario, reason, observed in QUICK_SCENARIOS:
            reason = reason or _QUICK_DENIAL.get(domain, "no-host-interface")
            view = {
                "status": "unknown",
                "observed": observed,
                "source": "host-status" if observed else "none",
            }
            if observed:
                view.update(_QUICK_DETAIL.get(domain, {}))
            view["control"] = {
                "reason": reason,
                "allowed": reason == "ok",
                "disclosure": env["disclosureForReason"](reason),
            }
            env["viewFor"] = lambda requested, view=view: view
            env["adapterPresentFor"] = lambda requested: True
            state = env["stateFor"](domain)
            row = Row(
                panel="quick controls",
                key=domain,
                scenario=scenario,
                state=str(state),
                badge=env["stateLabel"](state),
                sentence=env["statusFor"](domain),
                disclosure=env["disclosureFor"](domain),
            )
            row_vocabulary[row] = words
            rows.append(row)
    return rows


def _preference_views(text: str, key: str) -> list[tuple[str, dict]]:
    """The two views a preference row can carry at this trunk.

    The first is a registered preferences store. `PreferencesStore.view(key)`
    is the adapter contract the panel documents, so the sentence is the store's
    own text, not a copy. The second is the panel's fallback: no store at all.
    """
    from canopy_features.settings.preferences_store import PreferencesStore

    store = PreferencesStore(path=ROOT / "build" / "row-agreement" / "absent.json")
    fallback = re.search(r'var closed = "([^"]+)"', text)
    if fallback is None:
        raise RowAgreementError("settings panel: fallbackView() has no closed sentence")
    closed = fallback.group(1)
    absent = {
        "key": key,
        "title": key,
        "value": "",
        "available": False,
        "disclosure": closed,
        "source": "none",
    }
    return [("store", store.view(key)), ("no-store", absent)]


# The detail each host-status view carries in the settings panel, in the shape
# `hostStateSentence()` reads. Only used when the panel paints those rows
# (#1042); the keys come from the panel's own `statusDomains`.
HOST_STATUS_DETAIL = {
    "network": {"status": "connected", "detail_kind": "interface",
                "detail_value": "enp0s3"},
    "audio": {"status": "unmuted", "detail_kind": "audio_card",
              "detail_value": "HDA Intel PCH"},
    "power": {"status": "discharging", "detail_kind": "battery",
              "detail_value": 87},
    "session": {"status": "active", "detail_kind": "desktop",
                "detail_value": "plasma"},
}


def _host_status_rows(text: str, env: dict, key: str) -> list[Row]:
    """A status row's badge and sentence, from the panel's own two functions.

    `rowBadgeText(key)` paints the badge and `hostStateSentence(key)` is the
    sentence the delegate binds; both read the one `hostReading(key)` pass, so
    this stubs that pass and lets the panel word everything.
    """
    rows = []
    for scenario, state in (("host-observed", "observed"),
                            ("host-unreported", "unreported"),
                            ("host-absent", "absent")):
        detail = HOST_STATUS_DETAIL.get(key, {}) if state == "observed" else {}

        def reading(requested, state=state, detail=detail):
            if state == "observed":
                return {"state": env["hostStateObserved"], "view": dict(detail)}
            if state == "unreported":
                return {"state": env["hostStateUnreported"],
                        "view": {"observed": False, "status": "unknown"}}
            return {"state": env["hostStateAbsent"]}

        env["hostReading"] = reading
        sentence = env["hostStateSentence"](key)
        view = {"readOnly": state == "observed", "available": False,
                "disclosure": sentence}
        env["viewFor"] = lambda requested, view=view: view
        rows.append(Row(
            panel="settings",
            key=key,
            scenario=scenario,
            state="read-only" if state == "observed" else "unavailable",
            badge=env["rowBadgeText"](key),
            sentence=sentence,
            disclosure=sentence,
            sentence_is_disclosure=True,
        ))
    return rows


def _settings_badge(text: str, env: dict, key: str, view: dict, options: bool):
    """The badge word the row paints, from the panel's own source."""
    if "rowBadgeText" in env:
        return env["rowBadgeText"](key)
    if options:
        # The row paints its option buttons; it paints no badge word at all.
        return None
    match = re.search(r'objectName:\s*"canopySettingsUnavailableButton"'
                      r'[\s\S]{0,400}?text:\s*"([^"]+)"', text)
    if match is None:
        raise RowAgreementError("settings panel: no unavailable button text to read"
                                " and no rowBadgeText() to ask")
    return match.group(1)


def _option_keys(text: str, keys: tuple[str, ...]) -> set[str]:
    """Which rows paint option buttons, from `allowedValues()`'s own table."""
    body = _function_text(text, "allowedValues")
    if re.search(r"return\s*\[\s*\]\s*\n?\s*\}\s*$", body.rstrip()) is None:
        raise RowAgreementError(
            "settings panel: allowedValues() no longer falls through to"
            " `return []`; the gate cannot tell which rows paint a badge")
    table = dict(re.findall(r'if\s*\(\s*key === "([^"]+)"\s*\)\s*'
                            r'return\s*\[([^\]]*)\]', body))
    stray = set(table) - set(keys)
    if stray:
        raise RowAgreementError(
            "settings panel: allowedValues() names %s, which is not a row"
            % sorted(stray))
    return {key for key, values in table.items()
            if re.findall(r'"[^"]*"', values)}


def _status_domains(text: str) -> tuple[str, ...]:
    """The rows the settings panel routes to its read-only host status (#1042)."""
    if re.search(r"function\s+hostStatusRow\s*\(", text) is None:
        return ()
    domains = _list_property(text, "statusDomains", "settings")
    if not domains:
        raise RowAgreementError("settings panel: statusDomains is empty")
    return domains


def _settings_rows(text: str, keys: tuple[str, ...]) -> list[Row]:
    env = _environment(text, (
        "titleFor", "rowBadgeText", "hostStateSentence", "hostUnreportedSentence",
        "hostStatusLabel", "audioStatusLabel", "powerStatusLabel",
        "sessionStatusLabel", "boundedPercent",
    ))
    options = _option_keys(text, keys)
    status_domains = _status_domains(text)
    rows = []
    for key in keys:
        if key in status_domains:
            for name in ("hostStateObserved", "hostStateUnreported", "hostStateAbsent"):
                if name not in env:
                    raise RowAgreementError(
                        "settings panel: paints host-status rows without %s" % name)
            rows.extend(_host_status_rows(text, env, key))
            continue
        for scenario, view in _preference_views(text, key):
            env["viewFor"] = lambda requested, view=view: view
            badge = _settings_badge(text, env, key, view, key in options)
            rows.append(Row(
                panel="settings",
                key=key,
                scenario=scenario,
                state="available" if view.get("available") is True else "unavailable",
                badge=badge,
                sentence=view["disclosure"],
                disclosure=view["disclosure"],
                sentence_is_disclosure=True,
            ))
    return rows


row_vocabulary: dict[Row, tuple[tuple[str, ...], tuple[str, ...]]] = {}


def enumerate_rows() -> list[Row]:
    """Every row of every panel that paints a badge and a sentence."""
    sources = {}
    for panel in PANELS:
        text = _source(panel)
        _assert_delegate_paints_rows(panel, text)
        sources[panel.name] = text

    rows = []
    quick = sources["quick controls"]
    quick_keys = _row_keys(quick, PANELS[0])
    rows.extend(_quick_rows(quick, quick_keys))
    settings = sources["settings"]
    settings_keys = _row_keys(settings, PANELS[1])
    rows.extend(_settings_rows(settings, settings_keys))

    # One row per key at the very least: a panel that enumerates fewer rows
    # than it has keys has lost a row, and the gate must not pass over it.
    if len({row.name for row in rows}) != len(rows):
        raise RowAgreementError("the gate enumerated the same row twice")
    for panel_name, keys in (("quick controls", quick_keys),
                              ("settings", settings_keys)):
        seen = {row.key for row in rows if row.panel == panel_name}
        if seen != set(keys):
            raise RowAgreementError(
                "%s: read rows %s, the panel paints %s"
                % (panel_name, sorted(seen), sorted(keys)))
    for row in rows:
        if not row.sentence:
            raise RowAgreementError("%s: the row paints no sentence" % row.name)
    return rows


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------
_VOCABULARY: tuple[tuple[str, ...], tuple[str, ...]] | None = None


def vocabulary():
    """One observation vocabulary for both panels.

    #1012 asserts `labelForStatus()` and `hostStatusLabel()` are equal key for
    key, so the two panels speak one language; the settings panel adds the
    presence words `hostStateSentence()` builds ("Sound card present", "Battery
    present") and its power/session suffixes. A sentence in either panel is
    judged against all of them, so a settings row cannot say "Connected" beside
    an `Unavailable` badge and pass for want of a word.
    """
    global _VOCABULARY
    if _VOCABULARY is None:
        labels: list[str] = []
        prefixes: list[str] = []
        for panel in PANELS:
            panel_labels, panel_prefixes = observation_vocabulary(_source(panel))
            labels.extend(panel_labels)
            prefixes.extend(panel_prefixes)
        _VOCABULARY = (tuple(dict.fromkeys(labels)), tuple(dict.fromkeys(prefixes)))
    return _VOCABULARY


def _vocabulary_for(row: Row):
    return row_vocabulary.get(row, vocabulary())


def check_row(row: Row) -> list[str]:
    """The rule codes this one row breaks, with the reason."""
    vocabulary = _vocabulary_for(row)
    family = _badge_family(row.badge)
    observation = asserts_observation(row.sentence, vocabulary)
    found = []
    if family == "unavailable" and observation:
        found.append("r1: the badge says nothing was observed, the sentence"
                     " names %r" % observation)
    if family == "available" and not observation:
        found.append("r2: the badge says AVAILABLE, the sentence states no"
                     " observation")
    if family == "read-only" and not observation:
        found.append("r3: the badge says Read-only, the sentence states no"
                     " observed value")
    if row.badge is not None and row.sentence.strip().casefold() == \
            row.badge.strip().casefold():
        found.append("r4: the sentence repeats the badge word verbatim")
    elif not row.sentence_is_disclosure and row.sentence == row.disclosure:
        found.append("r4: the sentence repeats the disclosure line verbatim")
    return found


@dataclass(frozen=True)
class Violation:
    rule: str
    row: Row
    detail: str

    def __str__(self) -> str:
        return "%s: %s: badge %r, sentence %r: %s" % (
            self.rule, self.row.name, self.row.badge, self.row.sentence, self.detail)


def violations(rows: list[Row] | None = None) -> list[Violation]:
    rows = enumerate_rows() if rows is None else rows
    found = []
    for row in rows:
        for detail in check_row(row):
            found.append(Violation(detail.split(":", 1)[0], row,
                                   detail.split(":", 1)[1].strip()))
    return found


def report(found: list[Violation]) -> str:
    if not found:
        return "row-sentence agreement: every row agrees with its badge"
    lines = ["| rule | row | badge | sentence | why |", "|---|---|---|---|---|"]
    for violation in found:
        lines.append("| %s | %s | `%s` | `%s` | %s |" % (
            violation.rule, violation.row.name, violation.row.badge,
            violation.row.sentence, violation.detail))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def _synthetic(panel="quick controls", key="network", scenario="synthetic",
               state="unavailable", badge="UNAVAILABLE",
               sentence="Unavailable \u2014 no host status source is connected",
               disclosure="Unavailable \u2014 no host control interface",
               sentence_is_disclosure=False) -> Row:
    row = Row(panel, key, scenario, state, badge, sentence, disclosure,
              sentence_is_disclosure)
    row_vocabulary[row] = vocabulary()
    return row


class RowEnumerationTests(unittest.TestCase):
    def test_quick_control_rows_come_from_the_panels_own_domain_list(self):
        text = _source(PANELS[0])
        keys = _row_keys(text, PANELS[0])
        self.assertEqual(keys, ("network", "audio", "power", "session"))
        rows = enumerate_rows()
        quick = [row.key for row in rows if row.panel == "quick controls"]
        self.assertEqual(sorted(set(quick)), sorted(keys))
        self.assertEqual(len(quick), len(keys) * len(QUICK_SCENARIOS))

    def test_settings_rows_come_from_the_panels_own_key_list(self):
        text = _source(PANELS[1])
        keys = _row_keys(text, PANELS[1])
        self.assertEqual(len(keys), 8)
        self.assertIn("reduced_motion", keys)
        rows = [row for row in enumerate_rows() if row.panel == "settings"]
        self.assertEqual(sorted(set(row.key for row in rows)), sorted(keys))
        for key in keys:
            with self.subTest(key=key):
                # Every key paints at least the two preference views; a key the
                # panel routes to its host status paints three more.
                self.assertGreaterEqual(
                    len({row.scenario for row in rows if row.key == key}), 2)

    def test_every_row_paints_a_sentence_and_a_state(self):
        for row in enumerate_rows():
            with self.subTest(row=row.name):
                self.assertTrue(row.sentence)
                self.assertIn(row.state, ("available", "pending", "unavailable",
                                          "read-only"))

    def test_settings_rows_paint_a_badge_word_or_their_option_buttons(self):
        text = _source(PANELS[1])
        options = _option_keys(text, _row_keys(text, PANELS[1]))
        for row in enumerate_rows():
            if row.panel != "settings":
                continue
            with self.subTest(row=row.name):
                if row.key in options and row.badge is None:
                    continue  # the row paints Default/Full/Reduce, not a word
                self.assertIsNotNone(row.badge)


class NegativeControlTests(unittest.TestCase):
    def test_a_panel_that_stops_enumerating_rows_is_an_error(self):
        text = _source(PANELS[0]).replace("model: quickControls.domains",
                                          "model: []")
        with self.assertRaises(RowAgreementError) as caught:
            _assert_delegate_paints_rows(PANELS[0], text)
        self.assertIn("no delegate binds", str(caught.exception))

    def test_an_empty_row_list_is_an_error_not_a_pass(self):
        emptied = re.sub(r"readonly property var keys:\s*\[[^\]]*\]",
                         "readonly property var keys: []",
                         _source(PANELS[1]), count=1)
        with self.assertRaises(RowAgreementError) as caught:
            _row_keys(emptied, PANELS[1])
        self.assertIn("vacuous", str(caught.exception))

    def test_a_missing_row_list_is_an_error(self):
        stripped = re.sub(r"readonly property var keys:\s*\[[^\]]*\]", "",
                          _source(PANELS[1]), count=1)
        with self.assertRaises(RowAgreementError):
            _row_keys(stripped, PANELS[1])

    def test_a_badge_outside_every_rule_is_an_error(self):
        with self.assertRaises(RowAgreementError):
            _badge_family("SUPERVISED")

    def test_the_gate_never_reports_clean_over_an_empty_list(self):
        # An empty list trivially satisfies "no violation"; the gate must not
        # be able to get there, so `enumerate_rows` refuses to return one.
        self.assertEqual(violations([]), [])
        self.assertGreater(len(enumerate_rows()), 0)


class RuleTests(unittest.TestCase):
    """One case per rule, each naming the row it refuses."""

    def test_r1_unavailable_badge_over_an_observation_fails_and_names_the_row(self):
        row = _synthetic(badge="UNAVAILABLE", sentence="Connected \u00b7 enp0s3")
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r1"])
        self.assertIn("quick controls/network [synthetic]", str(found[0]))
        self.assertIn("Connected", str(found[0]))

    def test_r1_accepts_an_unavailable_row_that_states_absence(self):
        row = _synthetic()
        self.assertEqual(violations([row]), [])

    def test_r2_available_badge_without_an_observation_fails(self):
        row = _synthetic(state="available", badge="AVAILABLE",
                         sentence="Unavailable \u2014 no host control interface",
                         disclosure="Available")
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r2"])
        self.assertIn("quick controls/network [synthetic]", str(found[0]))

    def test_r2_available_badge_over_a_percentage_passes(self):
        row = _synthetic(state="available", badge="AVAILABLE",
                         sentence="On battery \u00b7 87%", disclosure="Available")
        self.assertEqual(violations([row]), [])

    def test_r3_read_only_badge_must_state_the_observation(self):
        row = _synthetic(
            state="read-only", badge="Read-only",
            sentence="Unavailable \u2014 no host status source is connected")
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r3"])
        self.assertIn("Read-only", str(found[0]))

    def test_r3_read_only_badge_over_the_observation_passes(self):
        row = _synthetic(state="read-only", badge="Read-only",
                         sentence="Connected \u00b7 enp0s3")
        self.assertEqual(violations([row]), [])

    def test_r4_sentence_repeating_the_badge_fails(self):
        row = _synthetic(state="pending", badge="UNAVAILABLE",
                         sentence="unavailable")
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r4"])
        self.assertIn("badge word", str(found[0]))

    def test_r4_sentence_repeating_the_disclosure_line_fails(self):
        repeat = "Unavailable \u2014 audio control bridge is disabled"
        row = _synthetic(key="audio", badge="UNAVAILABLE",
                         sentence=repeat, disclosure=repeat)
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r4"])
        self.assertIn("disclosure line", str(found[0]))

    def test_r3_applies_to_the_settings_panel_too(self):
        row = _synthetic(panel="settings", key="network", state="read-only",
                         badge="Read-only",
                         sentence="Unavailable \u2014 no network status was observed",
                         sentence_is_disclosure=True)
        found = violations([row])
        self.assertEqual([violation.rule for violation in found], ["r3"])
        self.assertEqual(found[0].row.panel, "settings")

    def test_editable_is_not_an_availability_badge(self):
        # #1042 paints "Editable" for a row the store may write; the row's
        # sentence is the store's own line, so r2 does not read it as an
        # AVAILABLE badge claiming an observation it never made.
        self.assertEqual(_badge_family("Editable"), "editable")
        row = _synthetic(panel="settings", key="reduced_motion", state="available",
                         badge="Editable",
                         sentence="Saved in the XDG config directory; approved"
                                  " preview visuals do not change",
                         sentence_is_disclosure=True)
        self.assertEqual(violations([row]), [])

    def test_a_coherent_row_passes_every_rule(self):
        coherent = (
            _synthetic(state="available", badge="AVAILABLE",
                       sentence="Connected \u00b7 enp0s3", disclosure="Available"),
            _synthetic(state="read-only", badge="Read-only",
                       sentence="Connected \u00b7 enp0s3"),
            _synthetic(),
            _synthetic(state="pending", badge="PENDING",
                       sentence="Pending \u2014 waiting for the host to"
                                " report a status"),
        )
        self.assertEqual(violations(list(coherent)), [])

    def test_every_rule_quotes_a_row_the_panels_already_paint(self):
        oracle = {case[4] for case in evaluator.ROW_SENTENCE_CASES}
        quoted = {
            "r1": ("unavailable", "UNAVAILABLE",
                   "Unavailable \u2014 no host status source is connected"),
            "r2": ("available", "AVAILABLE", "Connected \u00b7 enp0s3"),
            "r3": ("read-only", "Read-only", "Connected \u00b7 enp0s3"),
        }
        for code, triple in quoted.items():
            with self.subTest(rule=code):
                self.assertIn(triple, oracle)
                self.assertIn(code, RULE_BY_CODE)

    def test_the_observation_vocabulary_is_the_panels_own(self):
        labels, prefixes = observation_vocabulary(_source(PANELS[0]))
        self.assertEqual(labels, ("Connected", "Not connected", "Muted", "Sound on",
                                  "Charging", "On battery", "Active", "Locked",
                                  "Suspended"))
        self.assertIn("Sound card present \u00b7 ", prefixes)
        self.assertIn("Battery present \u00b7 ", prefixes)
        self.assertNotIn(UNKNOWN_LABEL, labels)

    def test_r4_exists_because_the_row_paints_two_text_lines(self):
        text = _source(PANELS[0])
        self.assertIn("text: quickControls.statusFor(modelData)", text)
        self.assertIn("text: quickControls.disclosureFor(modelData)", text)


class TrunkRowTests(unittest.TestCase):
    """The rows this trunk actually paints, measured, not assumed."""

    def test_a_row_never_contradicts_its_badge(self):
        found = violations()
        if found:
            self.fail("%d row(s) contradict their own badge on this trunk:\n%s"
                      % (len(found), report(found)))

    def test_every_violation_names_its_panel_row_and_scenario(self):
        rows = enumerate_rows()
        names = {row.name for row in rows}
        for violation in violations(rows):
            with self.subTest(violation=str(violation)):
                self.assertIn(violation.row.name, names)
                self.assertIn(violation.rule, RULE_BY_CODE)
                self.assertTrue(violation.row.key)
                self.assertTrue(violation.row.scenario)

    def test_the_guest_network_row_is_caught_until_1012_lands(self):
        row = next(row for row in enumerate_rows()
                   if row.name == "quick controls/network [observed-denied]")
        if _badge_family(row.badge) == "unavailable":
            # Pre-#1012: the badge denies an observation the sentence states.
            self.assertEqual([violation.rule for violation in violations([row])],
                             ["r1"])
        else:
            # Post-#1012: the same row paints Read-only over the observation.
            self.assertEqual(_badge_family(row.badge), "read-only")
            self.assertEqual(violations([row]), [])

    def test_settings_rows_agree_with_their_badges(self):
        settings = [row for row in enumerate_rows() if row.panel == "settings"]
        self.assertEqual(violations(settings), [])


if __name__ == "__main__":  # pragma: no cover - reader, not a test path
    _rows = enumerate_rows()
    print(report(violations(_rows)))
    print("\n%d rows read: %d quick-controls, %d settings"
          % (len(_rows), sum(row.panel == "quick controls" for row in _rows),
             sum(row.panel == "settings" for row in _rows)))
