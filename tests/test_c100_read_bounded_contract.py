"""Source contract for the one Classic bounded read (C100).

This module reads C++ as text. It does not start Qt, open the shell, read a
sysfs attribute or touch the VM, so it cannot prove what a running host renders
-- only what ``readBounded`` in ``prototype/classic/main.cpp`` is declared to do.

The defect it pins: ``readBounded`` used to compare the stat-reported size with
the caller's limit *before* opening the file and refuse anything larger. A sysfs
power-supply attribute reports ``st_size == 4096`` and then yields five bytes
(``"Full\\n"``), so the read was refused and the power row read as unreadable.
The Python provider never had that guard.

The contract:

* no metadata size gates the read; the read is bounded at ``limit + 1`` bytes
  and the decision uses only bytes actually returned;
* a read longer than ``limit`` is *truncation*, reported as a state while the
  caller still receives the prefix -- not a refusal that returns an empty value;
* ``file-absent`` and ``file-unreadable`` stay distinct, so a caller can still
  tell a missing attribute from one it may not read;
* the helper has exactly one implementation in ``prototype/classic/``.

The Python model at the bottom is a transliteration used to exercise the branch
order against real files; the source assertions above it bind that model to the
C++ (same step order, same `limit + 1` read, no stat-size term).

``readBounded`` is the path wrapper: it owns the four open-time states and
hands the open device to ``readDeviceBounded``, the single owner of the limit
rule.  The source assertions follow that delegation rather than demanding the
rule be transcribed a second time in the wrapper.
"""
from __future__ import annotations

from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

SIGNATURE = "static QString readBounded("
OWNER_SIGNATURE = "static QString readDeviceBounded("
PREDICATE = "static bool readFailed("

# Reasons a caller must keep apart. Truncation is on its own axis: it carries
# bytes, the other three never do.
ABSENT = "file-absent"
UNREADABLE = "file-unreadable"
NOT_REGULAR = "not-regular-file"
MALFORMED = "malformed-content"
TRUNCATED = "truncated"

# The measured sysfs shape: five bytes behind a 4096-byte st_size.
SYSFS_BODY = b"Full\n"
SYSFS_ST_SIZE = 4096


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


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


def declares_stat_size_gate(body: str) -> bool:
    """True when the helper still refuses a file on its stat-reported size."""
    return bool(re.search(r"info\.size\(\)\s*>\s*limit", body))


class ReadBoundedSourceContract(unittest.TestCase):
    """What the source says, checked without compiling or running Qt."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(MAIN.read_text(encoding="utf-8"))
        cls.code = strip_comments(cls.source)
        cls.wrapper = braced_body(cls.code, SIGNATURE)
        # The limit rule lives in the delegate. A wrapper that re-derived it
        # would be a second copy of the rule, which is the drift this contract
        # forbids; when the delegate is absent the wrapper stands in so the
        # bound assertions fail on their own claim rather than erroring out.
        cls.body = (braced_body(cls.code, OWNER_SIGNATURE)
                    if OWNER_SIGNATURE in cls.code else cls.wrapper)
        # Absent in the pre-fix source; the predicate tests then fail on their
        # own claim instead of erroring the whole class out.
        cls.predicate = (braced_body(cls.code, PREDICATE)
                         if PREDICATE in cls.code else "")
        # The behaviour model below is parameterised by this: if the source
        # gates the read on st_size, the model does too, so the measured sysfs
        # case goes RED against the pre-fix file.
        cls.stat_size_gate = declares_stat_size_gate(cls.body)

    def test_helper_is_declared_once_in_classic(self):
        pattern = re.compile(r"\bstatic\s+QString\s+readBounded\s*\(")
        carriers = []
        for path in sorted(CLASSIC.rglob("*")):
            if path.suffix not in {".cpp", ".h", ".hpp", ".cc"}:
                continue
            text = normalized(path.read_text(encoding="utf-8", errors="replace"))
            if pattern.search(strip_comments(text)):
                carriers.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(carriers, ["prototype/classic/main.cpp"])
        self.assertEqual(len(pattern.findall(self.code)), 1)

    def test_read_is_bounded_at_limit_plus_one(self):
        self.assertEqual(self.body.count("device.read(limit + 1)"), 1)
        # The wrapper opens the path and delegates; it may not read a byte
        # itself, bounded or not.
        self.assertNotIn(".read(", self.wrapper)

    def test_no_stat_size_gates_the_read(self):
        self.assertNotIn("info.size()", self.wrapper)
        self.assertNotIn("info.size()", self.body)
        # The wrapper may stat for existence and file-ness, never for a byte
        # count that would refuse the read before it happens.
        self.assertNotIn("file.size()", self.wrapper)
        self.assertNotIn(".size()", self.wrapper)

    def test_only_the_bytes_read_are_compared_with_the_limit(self):
        read_at = self.body.index("device.read(limit + 1)")
        comparisons = [match.start()
                       for match in re.finditer(r"\.size\(\)\s*[<>]=?", self.body)]
        self.assertTrue(comparisons)
        self.assertTrue(all(position > read_at for position in comparisons))

    def test_oversize_read_is_no_longer_a_refusal(self):
        self.assertNotIn("file-too-large", self.body)
        self.assertIn(TRUNCATED, self.body)

    def test_truncation_returns_the_prefix_it_read(self):
        self.assertIn("if (truncated)", self.body)
        branch = self.body[self.body.index("if (truncated)"):]
        self.assertNotIn("return QString()", branch)
        self.assertIn("file.close()", self.wrapper)
        self.assertIn(f'"{TRUNCATED}"', self.body)
        truncation_marker = self.body.rindex(f'"{TRUNCATED}"')
        self.assertGreater(truncation_marker, self.body.index("if (truncated)"))
        self.assertIn("fromLatin1(kept)", self.body)

    def test_only_the_four_failure_states_return_an_empty_value(self):
        empty_returns = (self.wrapper.count("return QString();")
                         + self.body.count("return QString();"))
        self.assertEqual(empty_returns, 4)
        for token in (ABSENT, NOT_REGULAR, UNREADABLE, MALFORMED):
            with self.subTest(token=token):
                self.assertEqual(
                    self.wrapper.count(f'"{token}"')
                    + self.body.count(f'"{token}"'), 1)

    def test_absent_and_unreadable_stay_distinct(self):
        self.assertLess(self.wrapper.index(f'"{ABSENT}"'),
                        self.wrapper.index(f'"{UNREADABLE}"'))
        open_guard = self.wrapper.index("if (!file.open(")
        unreadable_at = self.wrapper.index(f'"{UNREADABLE}"')
        self.assertGreater(unreadable_at, open_guard)
        self.assertNotEqual(ABSENT, UNREADABLE)

    def test_success_clears_a_previous_reason(self):
        self.assertEqual(self.body.count("reason->clear()"), 1)
        self.assertLess(self.body.index("reason->clear()"),
                        self.body.index(f'"{TRUNCATED}"'))

    def test_read_failed_treats_truncation_as_usable(self):
        self.assertEqual(self.code.count(PREDICATE), 1)
        self.assertIn(f'"{TRUNCATED}"', self.predicate)
        self.assertIn("!reason.isEmpty()", self.predicate)
        self.assertNotIn("file-too-large", self.predicate)

    def test_every_read_call_site_handles_truncation_deliberately(self):
        calls = re.findall(
            r"readBounded\(\s*[^;]*?&(\w+)\)", self.code, re.DOTALL)
        # Seven reads: five single tokens, plus the two one-shot re-reads of
        # the whole-file tables (route and ALSA cards) that a truncated prefix
        # made necessary. The eighth site this test used to count lived in
        # networkFromOperstate(), which trunk 6a2acfd0 deleted as dead code.
        self.assertEqual(len(calls), 7)
        for variable in calls:
            # A single token may use the prefix: readFailed() accepts
            # truncation. A structured whole-file table may not: it must gate
            # on the reason itself and leave nothing to parse.
            guarded = (f"readFailed({variable})" in self.code
                       or f"!{variable}.isEmpty()" in self.code)
            self.assertTrue(guarded, variable)
        for stale in ("typeReason", "capacityReason", "statusReason"):
            self.assertNotIn(f"!{stale}.isEmpty()", self.code)
        # The deleted reader's local is gone with it; nobody may reintroduce a
        # pre-read size refusal under that name.
        self.assertNotIn("stateReason", self.code)

    def test_host_status_vocabulary_is_unchanged(self):
        tokens = set(re.findall(
            r'reading\.status\s*=\s*QStringLiteral\("([a-z_]+)"\)', self.code))
        # `full` and `not_charging` are the battery-state bridge probePower
        # gained on trunk (#1005); the truncation policy invents no token of
        # its own. A seventh name still fails here.
        self.assertEqual(tokens,
                         {"connected", "disconnected", "unknown", "active",
                          "full", "not_charging"})

    def test_branch_order_matches_the_behaviour_model(self):
        needles = [f'"{ABSENT}"',
                   "if (!info.isFile())",
                   "if (!file.open(",
                   "device.read(limit + 1)",
                   "if (truncated)",
                   "return QString::fromLatin1(kept)"]
        # The wrapper's open-time states precede the delegate's bound, so the
        # composed text is the order the model must reproduce.
        composed = self.wrapper + self.body
        order = []
        for needle in needles:
            self.assertIn(needle, composed)
            order.append(composed.index(needle))
        self.assertEqual(order, sorted(order))


class _RealFile:
    """Adapter so real files and fabricated descriptors share one model."""

    def __init__(self, path: Path):
        self.path = path

    def exists(self) -> bool:
        return self.path.exists()

    def is_file(self) -> bool:
        return self.path.is_file()

    def stat_size(self) -> int:
        return self.path.stat().st_size

    def read(self, count: int) -> bytes:
        try:
            with self.path.open("rb") as handle:
                return handle.read(count)
        except OSError as error:
            raise PermissionError(str(error)) from error


class _SysfsLikeFile:
    """A regular file whose stat-reported size lies, exactly like sysfs.

    ``st_size`` is exposed only so a gated model can be shown to trust it; the
    fixed helper never asks, so the five bytes are all that reach the caller.
    """

    def __init__(self, data: bytes, st_size: int):
        self.data = data
        self.st_size = st_size

    def exists(self) -> bool:
        return True

    def is_file(self) -> bool:
        return True

    def stat_size(self) -> int:
        return self.st_size

    def read(self, count: int) -> bytes:
        return self.data[:count]


class _MissingFile:
    def exists(self) -> bool:
        return False

    def is_file(self) -> bool:
        return False

    def stat_size(self) -> int:
        raise AssertionError("a missing file must never be stat-ed")

    def read(self, count: int) -> bytes:
        raise AssertionError("a missing file must never be read")


class _UnopenableFile:
    def exists(self) -> bool:
        return True

    def is_file(self) -> bool:
        return True

    def stat_size(self) -> int:
        return len(SYSFS_BODY)

    def read(self, count: int) -> bytes:
        raise PermissionError("open denied")


def read_bounded_model(source, limit: int, stat_size_gate: bool) -> tuple[str, str]:
    """Transliteration of the C++ helper; step order is asserted above.

    ``stat_size_gate`` is not a convention: it is read out of the C++ body
    itself, so this model reproduces the pre-fix refusal when the source still
    carries one.
    """
    if not source.exists():
        return "", ABSENT
    if not source.is_file():
        return "", NOT_REGULAR
    if stat_size_gate and source.stat_size() > limit:
        return "", "file-too-large"
    try:
        data = source.read(limit + 1)
    except PermissionError:
        return "", UNREADABLE
    truncated = len(data) > limit
    kept = data[:limit] if truncated else data
    if any(byte > 0x7E for byte in kept):
        return "", MALFORMED
    return kept.decode("latin-1"), (TRUNCATED if truncated else "")


class ReadBoundedBehaviour(unittest.TestCase):
    """Real files, five bytes, and the 4096-byte sysfs size that lied."""

    @classmethod
    def setUpClass(cls):
        # Same gate the bound owner declares; False after the fix.
        code = strip_comments(normalized(MAIN.read_text(encoding="utf-8")))
        owner = (OWNER_SIGNATURE if OWNER_SIGNATURE in code else SIGNATURE)
        cls.gate = declares_stat_size_gate(braced_body(code, owner))

    def model(self, source, limit: int):
        return read_bounded_model(source, limit, self.gate)

    def test_source_declares_no_stat_size_gate(self):
        self.assertFalse(self.gate)

    def test_five_byte_file_reads_completely(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capacity"
            path.write_bytes(SYSFS_BODY)
            text, reason = self.model(_RealFile(path), 16)
        self.assertEqual((text, reason), ("Full\n", ""))

    def test_sysfs_stat_size_and_real_five_byte_file_behave_the_same(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capacity"
            path.write_bytes(SYSFS_BODY)
            real = self.model(_RealFile(path), 16)
        sysfs = self.model(_SysfsLikeFile(SYSFS_BODY, SYSFS_ST_SIZE), 16)
        self.assertEqual(SYSFS_ST_SIZE, 4096)
        self.assertEqual(real, sysfs)
        self.assertEqual(sysfs, ("Full\n", ""))

    def test_oversize_read_is_truncation_with_a_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "route"
            path.write_bytes(b"a" * SYSFS_ST_SIZE)
            text, reason = self.model(_RealFile(path), 16)
        self.assertEqual(reason, TRUNCATED)
        self.assertEqual(len(text), 16)
        self.assertTrue(text)

    def test_absent_and_unreadable_differ(self):
        absent = self.model(_MissingFile(), 16)
        unreadable = self.model(_UnopenableFile(), 16)
        self.assertEqual(absent, ("", ABSENT))
        self.assertEqual(unreadable, ("", UNREADABLE))
        self.assertNotEqual(absent, unreadable)

    def test_truncation_is_a_state_not_a_failure(self):
        text, reason = self.model(
            _SysfsLikeFile(b"0123456789abcdefXYZ", SYSFS_ST_SIZE), 16)
        self.assertTrue(text)
        self.assertEqual(reason, TRUNCATED)
        self.assertNotIn(reason, {ABSENT, UNREADABLE})


if __name__ == "__main__":
    unittest.main()
