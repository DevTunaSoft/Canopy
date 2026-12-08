"""A truncated probe must never become a confident host value (C100).

This module reads ``prototype/classic/main.cpp`` as text and exercises a
transliteration of the two probes against fabricated ``procfs`` snapshots. It
does not start Qt, open the shell, read ``/proc`` or touch the VM, so it proves
what the source declares, not what a running host renders.

The defect it pins. ``readBounded`` reports a read longer than the caller's
limit as the state ``truncated`` and still hands back the prefix. Two callers
checked only ``readFailed(reason)``, which treats ``truncated`` as success:

* ``probeNetwork()`` parses ``/proc/net/route`` at 8192 bytes. A cut inside the
  default-route row leaves ten fields, the row is skipped, ``found`` stays
  false, and the row renders ``disconnected`` -- the host says the network is
  down while the user is online.
* ``probeAudio()`` parses ``/proc/asound/cards`` at 4096 bytes. A cut inside a
  card header fails the header pattern, so the card list disappears; with
  several cards it can instead stop at an earlier one.

The contract asserted here:

* ``truncated`` is not success. A prefix is never parsed as if it were the
  whole table;
* a truncation is retried exactly once at a stated ceiling, then reported as
  unobserved -- the panel's existing ``observed == false`` vocabulary, which
  already differs from ``disconnected``;
* a still-truncated retry reaches neither ``connected`` nor ``disconnected``
  and never claims a route that was not in the file;
* a complete read takes exactly the pre-fix path: one read, same parse, same
  status bytes.

The behaviour model below is parameterised by flags read out of the C++ body,
so it reproduces the old confident-wrong answer when the source has not been
fixed and the new answer when it has.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "main.cpp"

TRUNCATED = "truncated"
DISCONNECTED = "disconnected"
CONNECTED = "connected"
UNKNOWN = "unknown"

ROUTE_PATH = "/proc/net/route"
CARDS_PATH = "/proc/asound/cards"

HEX32 = re.compile(r"[0-9A-Fa-f]{8}")
IFACE = re.compile(r"[A-Za-z0-9_.:-]{1,15}")
CARD = re.compile(r"\A\s*([0-9]{1,3})\s+\[([^\[\]]{1,64})\]\s*:")


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def strip_comments(source: str) -> str:
    """Drop ``//`` comments so prose cannot satisfy a code assertion."""
    kept = []
    for line in source.split("\n"):
        in_string = False
        cut = len(line)
        for index, character in enumerate(line):
            if in_string:
                if character == '"' and line[index - 1] != "\\":
                    in_string = False
            elif character == '"':
                in_string = True
            elif line[index:index + 2] == "//":
                cut = index
                break
        kept.append(line[:cut])
    return "\n".join(kept)


def braced_body(source: str, signature: str) -> str:
    """Return the text inside the braces that open at ``signature``."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    index = opening
    in_string = False
    while index < len(source):
        character = source[index]
        if in_string:
            if character == "\\":
                index += 2
                continue
            if character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character == "/" and source[index:index + 2] == "//":
            newline = source.find("\n", index)
            index = len(source) if newline == -1 else newline
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
        index += 1
    raise AssertionError(f"unbalanced braces after {signature!r}")


def constant(body: str, name: str) -> int:
    """Read a local ``constexpr qint64`` out of the C++ body, arithmetically."""
    match = re.search(rf"constexpr qint64 {name} = ([^;]+);", body)
    if not match:
        raise AssertionError(f"missing ceiling {name}")
    expression = match.group(1).strip()
    if not re.fullmatch(r"[0-9* +]+", expression):
        raise AssertionError(f"unexpected ceiling expression {expression!r}")
    return eval(expression, {"__builtins__": {}}, {})  # noqa: S307 - digits


def constant_or(body: str, name: str, default: int) -> int:
    """The ceiling if the source declares one, else a stand-in.

    The behaviour model must still run against the pre-fix source: a missing
    ceiling there is the defect, not a reason to skip the evidence.
    """
    try:
        return constant(body, name)
    except AssertionError:
        return default


# --------------------------------------------------------------------------
# Fabricated procfs snapshots. Each row is the eleven-field shape the kernel
# writes; the header is the same eleven fields with the literal "Destination".
# --------------------------------------------------------------------------

ROUTE_HEADER = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric"
                "\tMask\t\tMTU\tWindow\tIRTT\n")


def route_row(interface="eth0", destination="0000A8C0", mask="00FFFFFF",
              flags="0001", metric="100"):
    return (f"{interface}\t{destination}\t00000000\t{flags}\t0\t0\t{metric}"
            f"\t{mask}\t0\t0\t0\n")


def default_row(interface="eth0"):
    return route_row(interface=interface, destination="00000000",
                     mask="00000000", flags="0003")


def route_table(filler=40, default_position=20, tail=20, default=True):
    rows = [route_row(metric=str(100 + index)) for index in range(filler)]
    if default:
        rows.insert(default_position, default_row())
    rows.extend(route_row(destination=f"0000{index + 1:04X}",
                          mask="00FFFFFF", metric=str(200 + index))
                for index in range(tail))
    return ROUTE_HEADER + "".join(rows)


CARD_BLOCK = ("{:>2} [{}]: HDA-Intel - {}\n"
              "                      {} at 0x{:08x} irq {}\n")


def card_block(index, name="PCH"):
    return CARD_BLOCK.format(index, f"{name:<15}",
                             f"HDA Intel {name}", f"HDA Intel {name}",
                             0xF7F10000 + index, 30 + index)


def cards_table(count=2):
    return "".join(card_block(index) for index in range(count))


# --------------------------------------------------------------------------
# Parsers: faithful transliterations of the C++ loops.
# --------------------------------------------------------------------------

def parse_route(text: str):
    rows = 0
    found = False
    interface = ""
    for line in text.split("\n"):
        fields = line.split()
        if len(fields) != 11:
            continue
        if fields[1].lower() == "destination":
            continue
        if not HEX32.fullmatch(fields[1]) or not HEX32.fullmatch(fields[7]):
            continue
        rows += 1
        if fields[1] != "00000000" or fields[7] != "00000000":
            continue
        try:
            flags = int(fields[3], 16)
        except ValueError:
            continue
        if not flags & 0x1:
            continue
        if not IFACE.fullmatch(fields[0]):
            continue
        if not found:
            found = True
            interface = fields[0]
    if rows == 0:
        return None
    if found:
        return {"status": CONNECTED, "detail_kind": "interface",
                "detail_value": interface}
    return {"status": DISCONNECTED, "detail_kind": "", "detail_value": None}


def parse_cards(text: str):
    for line in text.split("\n"):
        match = CARD.match(line)
        if not match:
            continue
        index = int(match.group(1))
        name = match.group(2).strip()
        if index < 0 or index > 255 or not name or len(name) > 64:
            continue
        if any(ord(character) < 0x20 or ord(character) > 0x7E
               for character in name):
            continue
        return {"status": UNKNOWN, "detail_kind": "audio_card",
                "detail_value": name}
    return None


class WholeFile:
    """A sysfs/procfs file rewritten whole on each open.

    ``over_ceiling`` models a table larger than any bound the caller will use:
    every read is short and reports ``truncated``.
    """

    def __init__(self, data: bytes, over_ceiling: bool = False):
        self.data = data
        self.over_ceiling = over_ceiling
        self.reads: list[int] = []

    def read(self, limit: int):
        self.reads.append(limit)
        truncated = len(self.data) > limit or self.over_ceiling
        return self.data[:limit].decode("latin-1"), (TRUNCATED if truncated
                                                     else "")


def probe_network_model(source, limit=8192, retry_limit=1024 * 1024,
                        retries_on_truncation=True):
    """Transliteration of ``probeNetwork()``'s read policy and parse.

    ``retries_on_truncation`` is read out of the C++ body: False reproduces
    the pre-fix caller, which parsed the prefix of a truncated table.
    """
    text, reason = source.read(limit)
    if reason == TRUNCATED:
        if not retries_on_truncation:
            return parse_route(text)          # the old confident-wrong path
        text, reason = source.read(retry_limit)
        if reason:
            return None                   # still truncated: unobserved
        return parse_route(text)
    if reason:
        return None                       # absent/unreadable/malformed
    return parse_route(text)


def probe_audio_model(source, limit=4096, retry_limit=64 * 1024,
                      retries_on_truncation=True):
    """Transliteration of ``probeAudio()``'s read policy and parse."""
    text, reason = source.read(limit)
    if reason == TRUNCATED:
        if not retries_on_truncation:
            return parse_cards(text)          # the old confident-wrong path
        text, reason = source.read(retry_limit)
        if reason:
            return None
        return parse_cards(text)
    if reason:
        return None
    return parse_cards(text)


# --------------------------------------------------------------------------
# Source contract
# --------------------------------------------------------------------------

class TruncatedProbeSourceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = normalized(MAIN.read_text(encoding="utf-8"))
        cls.code = strip_comments(cls.source)
        cls.net = braced_body(cls.code, "    Reading probeNetwork() const {")
        cls.audio = braced_body(cls.code, "    Reading probeAudio() const {")

    # -- probeNetwork ------------------------------------------------------

    def test_network_branches_on_truncation_itself(self):
        self.assertEqual(self.net.count('reason == QStringLiteral("truncated")'),
                         1)

    def test_network_retries_the_same_path_exactly_once(self):
        calls = re.findall(r'readBounded\(\s*QStringLiteral\("'
                           + ROUTE_PATH + r'"\),\s*([^,]+), &reason\)',
                           self.net, re.DOTALL)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].strip(), "8192")
        self.assertEqual(calls[1].strip(), "kRouteRetryLimit")
        self.assertEqual(self.net.count("reason.clear()"), 1)

    def test_network_retry_is_larger_and_bounded_by_a_constant(self):
        ceiling = constant(self.net, "kRouteRetryLimit")
        self.assertGreaterEqual(ceiling, 1024 * 1024)
        self.assertGreater(ceiling, 8192 * 8)

    def test_network_reason_guard_precedes_the_parse(self):
        guard = self.net.index("if (!reason.isEmpty())")
        self.assertLess(guard, self.net.index("static const QRegularExpression"))
        self.assertIn("return unavailable();",
                      self.net[guard:guard + 120])

    def test_network_no_longer_routes_truncation_through_read_failed(self):
        self.assertNotIn("readFailed(reason)", self.net)

    def test_network_disconnected_is_only_reachable_after_the_guard(self):
        guard = self.net.index("if (!reason.isEmpty())")
        self.assertLess(guard, self.net.index('QStringLiteral("disconnected")'))
        self.assertEqual(self.net.count('QStringLiteral("disconnected")'), 1)
        self.assertEqual(self.net.count('QStringLiteral("connected")'), 1)

    def test_network_retry_happens_before_any_row_is_counted(self):
        retry = self.net.index("kRouteRetryLimit")
        self.assertLess(retry, self.net.index("int rows = 0;"))
        self.assertLess(retry, self.net.index("bool found = false;"))

    # -- probeAudio --------------------------------------------------------

    def test_audio_branches_on_truncation_itself(self):
        self.assertEqual(self.audio.count(
            'reason == QStringLiteral("truncated")'), 1)

    def test_audio_retries_the_same_path_exactly_once(self):
        calls = re.findall(r'readBounded\(\s*QStringLiteral\("'
                           + CARDS_PATH + r'"\),\s*([^,]+),(\s*&reason\))?',
                           self.audio, re.DOTALL)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0].strip(), "4096")
        self.assertEqual(calls[1][0].strip(), "kCardsRetryLimit")
        self.assertEqual(self.audio.count("reason.clear()"), 1)

    def test_audio_retry_ceiling_holds_every_kernel_card_block(self):
        ceiling = constant(self.audio, "kCardsRetryLimit")
        self.assertGreaterEqual(ceiling, 64 * 1024)
        blocks = cards_table(256).encode("latin-1")
        self.assertLess(len(blocks), ceiling)

    def test_audio_reason_guard_precedes_the_parse(self):
        guard = self.audio.index("if (!reason.isEmpty())")
        self.assertLess(
            guard,
            self.audio.index("static const QRegularExpression card("))
        self.assertIn("return unavailable();",
                      self.audio[guard:guard + 120])

    def test_audio_no_longer_routes_truncation_through_read_failed(self):
        self.assertNotIn("readFailed(reason)", self.audio)

    # -- shared helper, unchanged -----------------------------------------

    def test_single_token_callers_keep_the_truncation_contract(self):
        helper = braced_body(self.code, "static bool readFailed(")
        self.assertIn(f'"{TRUNCATED}"', helper)
        self.assertIn("!reason.isEmpty()", helper)
        # The bound lives in the delegate that readBounded hands the device to.
        bounded = braced_body(self.code, "static QString readDeviceBounded(")
        self.assertIn("device.read(limit + 1)", bounded)
        self.assertIn("data.size() > limit", bounded)

    def test_no_new_host_status_token_was_invented(self):
        tokens = set(re.findall(
            r'reading\.status\s*=\s*QStringLiteral\("([a-z_]+)"\)', self.code))
        # `full` and `not_charging` are trunk's battery-state bridge in
        # probePower (#1005), not a truncation token; a seventh name fails.
        self.assertEqual(tokens, {"connected", "disconnected", "unknown",
                                  "active", "full", "not_charging"})
        for body in (self.net, self.audio):
            self.assertNotIn(f'"{TRUNCATED}"', body.replace(
                'reason == QStringLiteral("truncated")', ""))


# --------------------------------------------------------------------------
# Behaviour: every cut position, both retry outcomes.
# --------------------------------------------------------------------------

class TruncatedProbeBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = strip_comments(normalized(MAIN.read_text(encoding="utf-8")))
        net = braced_body(code, "    Reading probeNetwork() const {")
        audio = braced_body(code, "    Reading probeAudio() const {")
        # Flags read out of the C++ body: on the pre-fix source these are
        # False, and the model then reproduces the confident wrong answer.
        cls.net_retries = 'reason == QStringLiteral("truncated")' in net
        cls.audio_retries = 'reason == QStringLiteral("truncated")' in audio
        cls.net_ceiling = constant_or(net, "kRouteRetryLimit", 1024 * 1024)
        cls.audio_ceiling = constant_or(audio, "kCardsRetryLimit", 64 * 1024)

    def network(self, source, limit=8192, retry_limit=None):
        if retry_limit is None:
            retry_limit = self.net_ceiling
        return probe_network_model(source, limit, retry_limit,
                                   self.net_retries)

    def audio(self, source, limit=4096, retry_limit=None):
        if retry_limit is None:
            retry_limit = self.audio_ceiling
        return probe_audio_model(source, limit, retry_limit,
                                 self.audio_retries)

    # -- complete reads are unchanged -------------------------------------

    def test_full_route_tables_are_byte_identical(self):
        for table in (route_table(default=True),
                      route_table(default=False),
                      route_table(default=True, default_position=0),
                      route_table(default=True, default_position=59)):
            with self.subTest(table=len(table)):
                source = WholeFile(table.encode("latin-1"))
                self.assertEqual(self.network(source), parse_route(table))
                self.assertEqual(source.reads, [8192])

    def test_full_table_without_a_default_route_is_still_disconnected(self):
        table = route_table(default=False)
        source = WholeFile(table.encode("latin-1"))
        result = self.network(source)
        self.assertEqual(result, parse_route(table))
        self.assertEqual(result["status"], DISCONNECTED)

    def test_full_cards_file_is_unchanged(self):
        table = cards_table(3)
        source = WholeFile(table.encode("latin-1"))
        self.assertEqual(self.audio(source), parse_cards(table))
        self.assertEqual(source.reads, [4096])
        self.assertEqual(parse_cards(table)["detail_value"], "PCH")

    # -- a cut is never a value -------------------------------------------

    def test_cut_mid_default_route_row_is_unknown_not_disconnected(self):
        table = route_table(default=True, default_position=30)
        cut = table.index(default_row()) + 5   # inside the default row
        self.assertLess(cut, 8192)
        # `limit=cut` is the cut: the file is whole, the bound stops mid-row.
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        legacy = probe_network_model(poisoned, cut, cut, False)
        self.assertEqual(legacy["status"], DISCONNECTED)  # the old lie
        self.assertIsNone(self.network(poisoned, limit=cut))

    def test_cut_between_rows_is_unknown(self):
        table = route_table(default=True, default_position=30)
        cut = table.index(default_row())          # exactly between rows
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        self.assertEqual(probe_network_model(
            poisoned, cut, cut, False)["status"], DISCONNECTED)
        self.assertIsNone(self.network(poisoned, limit=cut))

    def test_truncated_file_with_default_route_present_earlier_is_unknown(self):
        # The default route is fully inside the prefix; the file is still cut.
        table = route_table(default=True, default_position=2)
        cut = len(table) - 40
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        self.assertEqual(probe_network_model(
            poisoned, cut, cut, False)["status"], CONNECTED)
        self.assertIsNone(self.network(poisoned, limit=cut))

    def test_retry_succeeds_and_recovers_the_complete_answer(self):
        table = route_table(default=True, default_position=30)
        cut = table.index(default_row()) + 5
        source = WholeFile(table.encode("latin-1"))
        result = self.network(source, limit=cut, retry_limit=len(table) + 1)
        self.assertEqual(source.reads, [cut, len(table) + 1])
        self.assertEqual(result["status"], CONNECTED)
        self.assertEqual(result["detail_value"], "eth0")

    def test_retry_failing_to_complete_is_unknown(self):
        table = route_table(default=True, default_position=30)
        cut = table.index(default_row()) + 5
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        self.assertIsNone(self.network(poisoned, limit=cut))
        self.assertEqual(len(poisoned.reads), 2)

    def test_route_table_larger_than_the_first_bound_retries_to_complete(self):
        table = route_table(filler=400, default_position=300, tail=400,
                            default=True)
        self.assertGreater(len(table), 8192)
        source = WholeFile(table.encode("latin-1"))
        result = self.network(source)
        self.assertEqual(source.reads, [8192, self.net_ceiling])
        self.assertEqual(result, parse_route(table))
        self.assertEqual(result["status"], CONNECTED)

    def test_no_cut_position_reports_a_confident_network_status(self):
        table = route_table(default=True, default_position=30)
        data = table.encode("latin-1")
        cut = table.index(default_row()) + 5
        # The model sees the poisoned prefix and can never reach the rest.
        confident = []
        for position in range(1, cut + 1):
            poisoned = WholeFile(data, over_ceiling=True)
            result = self.network(poisoned, limit=position)
            if result is not None:
                confident.append((position, result["status"]))
        self.assertEqual(confident, [])

    def test_every_cut_recovers_the_full_answer_once_the_retry_succeeds(self):
        table = route_table(default=True, default_position=30)
        data = table.encode("latin-1")
        expected = parse_route(table)
        cut = table.index(default_row()) + 5
        mismatches = []
        for position in range(1, cut + 1):
            source = WholeFile(data)
            result = self.network(source, limit=position,
                                  retry_limit=len(data) + 1)
            if result != expected:
                mismatches.append((position, result))
        self.assertEqual(mismatches, [])

    # -- the cards equivalent ---------------------------------------------

    def test_audio_cut_inside_the_only_card_header_is_unobserved(self):
        table = cards_table(1)
        cut = table.index("HDA-Intel") - 5
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        self.assertIsNone(parse_cards(table[:cut]))
        self.assertIsNone(self.audio(poisoned, limit=cut))

    def test_audio_cut_after_one_card_does_not_report_the_earlier_card(self):
        table = cards_table(3)
        cut = table.index(card_block(1)) + 10     # inside card 1's header
        poisoned = WholeFile(table.encode("latin-1"), over_ceiling=True)
        self.assertEqual(probe_audio_model(
            poisoned, cut, cut, False)["detail_value"], "PCH")  # old lie
        self.assertIsNone(self.audio(poisoned, limit=cut))

    def test_audio_retry_succeeds_and_recovers_the_card(self):
        table = cards_table(2)
        cut = table.index("HDA-Intel") - 5
        source = WholeFile(table.encode("latin-1"))
        result = self.audio(source, limit=cut, retry_limit=len(table) + 1)
        self.assertEqual(source.reads, [cut, len(table) + 1])
        self.assertEqual(result["detail_value"], "PCH")

    def test_no_audio_cut_position_reports_a_card(self):
        table = cards_table(3)
        data = table.encode("latin-1")
        cut = table.index(card_block(2)) + 10
        observed = []
        for position in range(1, cut + 1):
            poisoned = WholeFile(data, over_ceiling=True)
            if self.audio(poisoned, limit=position) is not None:
                observed.append(position)
        self.assertEqual(observed, [])

    def test_audio_ceiling_is_enough_for_the_kernel_card_limit(self):
        full = cards_table(256)
        self.assertLess(len(full.encode("latin-1")), self.audio_ceiling)
        source = WholeFile(full.encode("latin-1"))
        self.assertEqual(self.audio(source), parse_cards(full))
        # 256 blocks do not fit in 4096 bytes; the one retry does the work.
        self.assertEqual(source.reads, [4096, self.audio_ceiling])

    def test_truncation_reason_is_not_a_host_status(self):
        for result in (parse_route(route_table()), parse_cards(cards_table())):
            self.assertNotIn(TRUNCATED, result["status"])
        self.assertIsNone(parse_route(""))
        self.assertIsNone(parse_cards(""))


if __name__ == "__main__":
    unittest.main()
