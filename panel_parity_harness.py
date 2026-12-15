"""Transient parity harness: reference worlds vs the Rust driver.

Generates deterministic worlds (seeded), renders each with the shipped
Python reference (`canopy_features.notifications.panel_model`,
`NotificationPanelModel.render` at panel_model.py:468), encodes the sheet
facts, runs the Rust driver binary, and compares membership/order/value of
every rendered row plus view state. Prints verbatim counts and diffs.

Sheet mapping: a field that is not a `str` becomes `None` on the sheet
abbent; arrivals that are bool/float/str or outside i64 become absent;
a store whose construction `prune` raised or was missing becomes
`prune_failed`; a store whose `is_dismissed` raises becomes
`query_failed`. Surrogates and >i64 arrivals are not generated.
"""
import itertools
import json
import random
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from canopy_features.notifications.panel_model import (  # noqa: E402
    MAX_ARRIVAL,
    NotificationPanelModel,
    panel_identity,
)

RNG = random.Random(20261211)
DRIVER = ROOT / "rust" / "target" / "debug" / "examples" / "panel_parity_driver.exe"


def pct_encode(value):
    safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
    out = []
    for byte in value.encode("utf-8"):
        ch = chr(byte)
        out.append(ch if ch in safe else "%%%02X" % byte)
    return "".join(out)


def enc_text(value):
    return "S:" + pct_encode(value)


def inv_identities(row_ids):
    out = {}
    for rid in row_ids:
        if isinstance(rid, str):
            ident = panel_identity(rid)
            if ident is not None:
                out[ident] = rid
    return out


class Store:
    """One fake handle with the stated sheet facts as Python behaviour."""

    def __init__(self, *, present=True, status="ok", writable=True,
                 has_prune=True, prune_raises=False, has_is_dismissed=True,
                 raw_status=None, writable_value=None,
                 is_dismissed_raises=False, dismissed=()):
        self._dismissed = set(dismissed)
        self._prune_raises = prune_raises
        self._is_dismissed_raises = is_dismissed_raises
        self.status = raw_status if raw_status is not None else status
        self.writable = writable_value if writable_value is not None else writable
        if has_prune:
            self.prune = self._prune
        if has_is_dismissed:
            self.is_dismissed = self._is_dismissed

    def _prune(self, older_than):
        if self._prune_raises:
            raise OSError("prune exploded")
        return 0

    def _is_dismissed(self, identity):
        if self._is_dismissed_raises:
            raise OSError("read exploded")
        return identity in self._dismissed


_ROW_FIELDS = ("id", "title", "body", "source", "topic")


def sheet_rows(rows):
    """(kind, values) per Python row, following _is_structured_row:353-364.

    The reference reads fields through _safe_field (panel_model.py:343-350)
    for EVERY row, structured or not; ``structured`` only selects the
    reason token (panel_model.py:487-488). So a malformed row still carries
    its stated fields on the sheet: None/int/str rows yield Nones (a str's
    ``title`` method is not a str, so _clean_text drops it), while a record
    holding only app/arrival keeps them. Dicts are always structured.
    """
    out = []
    for row in rows:
        if isinstance(row, Mapping):
            structured = True
        elif isinstance(row, (str, bytes, bytearray, int, float, bool, type(None))):
            structured = False
        else:
            structured = any(hasattr(row, name) for name in _ROW_FIELDS)
        if isinstance(row, Mapping):
            fields = {name: row.get(name) for name in
                      ("id", "app", "source", "title", "body", "topic", "arrival")}
        else:  # record object or scalar: _safe_field getattr (:348)
            fields = {name: getattr(row, name, None) for name in
                      ("id", "app", "source", "title", "body", "topic", "arrival")}
        out.append((("S" if structured else "M"), fields))
    return out


def sheet_token(value):
    if type(value) is str:
        return enc_text(value)
    return "N"


def sheet_arrival(value):
    if type(value) is int and -(2 ** 63) <= value < 2 ** 63:
        return "A:%d" % value
    return "N"


def encode_world(index, store, rows, dismissed_idents):
    sheet = sheet_rows(rows)
    lines = ["W %d" % index]
    presented = store is not None
    prune_failed = False
    if presented:
        prune_failed = not hasattr(store, "prune") or getattr(store, "_prune_raises", False)
    raw_status = getattr(store, "status", None) if presented else None
    writable = getattr(store, "writable", None) if presented else None
    has_is = hasattr(store, "is_dismissed") if presented else False
    wtoken = "T" if writable is True else "F" if writable is False else "N"
    query_failed = bool(presented and getattr(store, "_is_dismissed_raises", False))
    dismissed_tokens = [enc_text(d) for d in sorted(dismissed_idents)]
    lines.append("STORE %d %d %s %s %d" % (
        1 if presented else 0, 1 if prune_failed else 0,
        sheet_token(raw_status), wtoken, 1 if has_is else 0))
    lines.append("CTX %d %d %s" % (
        1 if query_failed else 0, len(dismissed_tokens),
        " ".join(dismissed_tokens)))
    for kind, fields in sheet:
        lines.append("ROW %s %s %s %s %s %s %s %s" % (
            kind,
            sheet_token(fields["id"]), sheet_token(fields["app"]),
            sheet_token(fields["source"]), sheet_token(fields["title"]),
            sheet_token(fields["body"]), sheet_token(fields["topic"]),
            sheet_arrival(fields["arrival"])))
    lines.append("END")
    return "\n".join(lines) + "\n", sheet


def parse_driver_output(text):
    views = {}
    current = None
    for line in text.splitlines():
        parts = line.split(" ")
        if parts[0] == "VIEW":
            current = {"index": int(parts[1]), "status": parts[2],
                       "degraded": parts[3] == "1", "truncated": parts[4] == "1",
                       "status_line": parts[5], "rows": []}
            views[current["index"]] = current
        elif parts[0] == "OROW":
            current["rows"].append({
                "identity": None if parts[1] == "N" else parts[1][2:],
                "app": parts[2], "summary": parts[3], "body": parts[4],
                "topic": parts[5], "arrival": parts[6],
                "dismiss": parts[7] == "1", "reason": parts[8]})
        elif parts[0] == "END":
            current = None
    return views


def gen_text(alphabet, maxlen, rng):
    size = rng.randrange(maxlen + 1)
    return "".join(rng.choice(alphabet) for _ in range(size))


IDS_POOL = ["a", "b", "c", "d", "e", "evt-1", "host-events:app.catalog.changed:7",
            "stable-id", "x" * 64, "x" * 65, "", "é" * 32, "é" * 33,
            "with space", "with/colon:and-dash-", "A" * 64, "id-%03d" % 7]
TEXT_POOL = ["", "T", "Application catalogue updated", "Three applications changed",
             "host-events", "app.catalog.changed", "x" * 70, "y" * 130,
             "z" * 300, "q" * 400, "a\x00b\nc", "x\x7fy", "\x01ctrl",
             "é" * 40, "中" * 10, "line\nbreak", "tab\ttext"]
ARRIVALS = [None, 0, 1, 7, 1700000000, MAX_ARRIVAL, MAX_ARRIVAL + 1, -1, True, "7", 1.5]


def rand_row(rng):
    pick = rng.randrange(10)
    if pick == 0:
        return None
    if pick == 1:
        return 42
    if pick == 2:
        return "not a row"
    if pick == 3:
        # Record holding only app/arrival: neither is in _ROW_FIELDS
        # (panel_model.py:195), so _is_structured_row (:353-364) says
        # malformed, yet _safe_field (:343-350) still reads both fields
        # and render (:496-504) keeps them; only the reason differs.
        rec = {}
        if rng.randrange(2):
            rec["app"] = rng.choice(TEXT_POOL + [None, 7])
        if rng.randrange(2):
            rec["arrival"] = rng.choice(ARRIVALS)
        return SimpleNamespace(**rec)
    row = {}
    if rng.randrange(10) < 8:
        row["id"] = rng.choice(IDS_POOL + [None, 7, b"bytes"])
    for field in ("app", "source", "title", "body", "topic"):
        roll = rng.randrange(10)
        if roll < 2:
            continue  # absent
        elif roll == 2:
            row[field] = rng.choice([None, 7, [], {}])
        else:
            row[field] = rng.choice(TEXT_POOL + [gen_text("abé中 \x00\n", 12, rng)])
    roll = rng.randrange(10)
    if roll < 3:
        row["arrival"] = rng.choice(ARRIVALS)
    if rng.randrange(8) == 0 and isinstance(row.get("title"), str):
        return SimpleNamespace(**row)
    return row


def rand_store(rng):
    roll = rng.randrange(12)
    if roll == 0:
        return None
    status = rng.choice(["ok", "missing", "corrupt", "oversized", "unreadable",
                         "unsupported_version", "unavailable", "error",
                         "read_only", "exploded", ""])
    writable = rng.choice([True, True, True, False, None, 1, "yes"])
    return Store(
        status=status, writable=writable,
        has_prune=rng.randrange(6) != 0,
        prune_raises=rng.randrange(6) == 0,
        has_is_dismissed=rng.randrange(6) != 0,
        is_dismissed_raises=rng.randrange(6) == 0)


def random_worlds(count, rng):
    worlds = []
    for _ in range(count):
        size = rng.choice([0, 1, 2, 3, 4, 5, 8, 12])
        rows = [rand_row(rng) for _ in range(size)]
        ids = [r.get("id") if isinstance(r, dict) else getattr(r, "id", None)
               for r in rows if not isinstance(r, str)]
        dismissed = []
        for ident, _rid in inv_identities(
                [i for i in ids if type(i) is str]).items():
            if rng.randrange(3) == 0:
                dismissed.append(ident)
        if rng.randrange(5) == 0:
            dismissed.append("f" * 64)
        store = rand_store(rng)
        if store is not None:
            store._dismissed = set(dismissed)
        worlds.append((store, rows, dismissed))
    return worlds


def fixed_worlds():
    def row(rid, **kw):
        base = {"id": rid, "title": "Application catalogue updated",
                "body": "Three applications changed", "source": "host-events",
                "topic": "app.catalog.changed"}
        base.update(kw)
        return base

    def dismissed_of(*rids):
        return [panel_identity(r) for r in rids]

    worlds = []
    # Healthy store: full field matrix incl. arrival and app/source fallback.
    rows = [row("a", app="MyApp", arrival=1700000000), row("b", arrival=0),
            row("c", arrival=True), row("d", app="", arrival=MAX_ARRIVAL),
            row("e", app=None, source="src", arrival=-1),
            row("f", app=7, source="src2", arrival="7"),
            row("g", arrival=MAX_ARRIVAL + 1), row("h", title=None, body=7,
            source=[], topic={}), row("a", title="dup"), row(None),
            row(""), row("x" * 65), row("é" * 33), row("with\x00ctrl"),
            None, 42, "not a row", row("i", app="S" * 200, title="T" * 500,
            body="B" * 900, topic="P" * 200),
            SimpleNamespace(id="ns", title="ns-title", body="b", source="s",
                            topic="t", arrival=5)]
    worlds.append((Store(dismissed=dismissed_of("b", "d")), rows,
                   dismissed_of("b", "d")))
    # Dismissed + duplicates + identity-less mix, healthy and query-failed.
    mix = [row("a"), row("b"), row("a", title="second"), row("c"), row(None),
           None, row("d"), row("c", title="dup-c")]
    worlds.append((Store(dismissed=dismissed_of("b")), mix,
                   dismissed_of("b")))
    worlds.append((Store(is_dismissed_raises=True), mix, []))
    worlds.append((Store(is_dismissed_raises=True), [None, row("")], []))
    # Every store state, healthy-shape rows.
    base_rows = [row("a"), row("b"), row(None), None]
    for status in ["ok", "missing", "corrupt", "oversized", "unreadable",
                   "unsupported_version", "unavailable", "error", "read_only",
                   "exploded", ""]:
        worlds.append((Store(status=status,
                             dismissed=dismissed_of("a")), base_rows,
                       dismissed_of("a")))
    worlds.append((Store(writable=False), base_rows, []))
    worlds.append((Store(writable=None), base_rows, []))
    worlds.append((Store(writable=1), base_rows, []))
    worlds.append((Store(has_is_dismissed=False), base_rows, []))
    worlds.append((Store(has_prune=False), base_rows, []))
    worlds.append((Store(prune_raises=True), base_rows, []))
    worlds.append((None, base_rows, []))
    # Truncation: 250 distinct, 250 same, exactly 200, 201.
    worlds.append((Store(), [row("id-%03d" % i) for i in range(250)], []))
    worlds.append((Store(), [row("id-%03d" % i) for i in range(200)], []))
    worlds.append((Store(), [row("id-%03d" % i) for i in range(201)], []))
    worlds.append((Store(), [row("same") for _ in range(250)], []))
    _trunc_dismissed = dismissed_of("id-000", "id-199", "id-200")
    worlds.append((Store(dismissed=_trunc_dismissed),
                   [row("id-%03d" % i) for i in range(250)],
                   _trunc_dismissed))
    # Empty / missing input rows (row list empty).
    worlds.append((Store(), [], []))
    worlds.append((Store(status="corrupt"), [], []))
    worlds.append((None, [], []))
    # Non-text display fields (Python suite shape).
    worlds.append((Store(), [row("a", title=None, body=7, source=[],
                                 topic={}, app=None)], []))
    # Empty app never falls back; absent app falls back to source.
    worlds.append((Store(), [row("a", app="", source="src"),
                             row("b", source="src")], []))
    # Control-char cleaning then clamp (filter first, then truncate).
    worlds.append((Store(), [row("a", title="\x00" + "A" * 130,
                                body="x\x7fy", topic="t\x01t")], []))
    # Malformed records (only app/arrival attrs): _safe_field still reads
    # them (panel_model.py:343-350, 496-504); only the reason is malformed.
    worlds.append((Store(), [
        SimpleNamespace(app="OnlyApp", arrival=7),
        SimpleNamespace(arrival=0),
        SimpleNamespace(app="x\x00y", arrival=MAX_ARRIVAL),
        SimpleNamespace(),
        SimpleNamespace(app="A" * 200, arrival=-1),
        SimpleNamespace(app="", arrival=True),
    ], []))
    return worlds


def expected_row(candidate):
    return {
        "identity": candidate["identity"],
        "app": enc_text(candidate["app"]),
        "summary": enc_text(candidate["summary"]),
        "body": enc_text(candidate["body"]),
        "topic": enc_text(candidate["topic"]),
        "arrival": "N" if candidate["arrival"] is None else "A:%d" % candidate["arrival"],
        "dismiss": candidate["dismiss_available"],
        "reason": enc_text(candidate["reason"]),
    }


def compare(index, view, driver_view, diffs):
    if view["status"] != driver_view["status"]:
        diffs.append("W%d status python=%r rust=%r" % (index, view["status"], driver_view["status"]))
    if view["degraded"] != driver_view["degraded"]:
        diffs.append("W%d degraded python=%r rust=%r" % (index, view["degraded"], driver_view["degraded"]))
    if view["truncated"] != driver_view["truncated"]:
        diffs.append("W%d truncated python=%r rust=%r" % (index, view["truncated"], driver_view["truncated"]))
    if enc_text(view["status_line"]) != driver_view["status_line"]:
        diffs.append("W%d status_line python=%r rust=%r" % (index, view["status_line"], driver_view["status_line"]))
    if len(view["rows"]) != len(driver_view["rows"]):
        diffs.append("W%d rowcount python=%d rust=%d" % (index, len(view["rows"]), len(driver_view["rows"])))
    for pos, (praw, rraw) in enumerate(zip(view["rows"], driver_view["rows"])):
        exp = expected_row(praw)
        for key in ("identity", "app", "summary", "body", "topic", "arrival", "dismiss", "reason"):
            if exp[key] != rraw[key]:
                diffs.append("W%d row%d %s python=%r rust=%r" % (index, pos, key, exp[key], rraw[key]))


def main():
    if not DRIVER.exists():
        print("MISSING DRIVER: %s" % DRIVER)
        return 2
    worlds = fixed_worlds() + random_worlds(400, RNG)
    total_rows_py = 0
    diffs = []
    blocks = []
    views = []
    for index, (store, rows, dismissed) in enumerate(worlds):
        if store is None:
            model = NotificationPanelModel(None)
        else:
            model = NotificationPanelModel(store)
        view = model.render(list(rows))
        views.append(view.as_dict())
        total_rows_py += len(view.rows)
        block, _sheet = encode_world(index, store, rows, dismissed)
        blocks.append(block)
    proc = subprocess.run([str(DRIVER)], input="".join(blocks),
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        print("DRIVER FAILED rc=%d" % proc.returncode)
        print(proc.stderr[:4000])
        return 2
    driver_views = parse_driver_output(proc.stdout)
    for index, view in enumerate(views):
        compare(index, view, driver_views[index], diffs)
    print("WORLDS: %d" % len(worlds))
    print("ROWS(python rendered): %d" % total_rows_py)
    print("DISAGREEMENTS: %d" % len(diffs))
    for diff in diffs[:40]:
        print("DIFF " + diff)
    print(json.dumps({"worlds": len(worlds), "rows": total_rows_py,
                      "disagreements": len(diffs), "diffs": diffs[:40]}))
    return 0 if not diffs else 1


if __name__ == "__main__":
    raise SystemExit(main())
