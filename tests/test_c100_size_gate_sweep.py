"""Contract tests for tools/qa/size_gate_sweep.py.

Every fragment here is synthetic: no repository file is opened and no file on
disk is stat'ed, read or written.  The tests pin the one judgement the sweep
exists to make -- whether a size comparison bounds a read or merely refuses a
file -- plus the three ways that judgement can go wrong (a comment, a length of
a value already in hand, and an identity check between two metadata readings).

Run: python -m unittest tests.test_c100_size_gate_sweep -v
"""
from __future__ import annotations

import unittest

from tools.qa import size_gate_sweep as sweep


def classes(text: str, path: str = "fragment.py", language: str = None):
    return [item.classification for item in sweep.scan_text(text, path, language)]


class UnboundedReadTests(unittest.TestCase):
    def test_python_stat_gate_then_read_bytes_is_unbounded(self):
        text = (
            "def load(path, limit):\n"
            "    if path.stat().st_size > limit:\n"
            "        raise LoadError('file too large')\n"
            "    return path.read_bytes()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual(finding.classification, sweep.UNBOUNDED)
        self.assertEqual(finding.line, 2)
        self.assertEqual(finding.read, "read_bytes")
        self.assertEqual(finding.message, "file too large")
        self.assertFalse(finding.blames_wrong_thing)

    def test_cpp_fileinfo_gate_then_readall_is_unbounded(self):
        text = (
            "static bool load(const QString &path, QString *error) {\n"
            "    const QFileInfo info(path);\n"
            "    if (!info.isFile() || info.size() > 4'000'000) {\n"
            "        *error = QStringLiteral(\"owner icon file is missing or unsafe\");\n"
            "        return false;\n"
            "    }\n"
            "    QFile file(path);\n"
            "    file.open(QIODevice::ReadOnly);\n"
            "    const QByteArray bytes = file.readAll();\n"
            "    return bytes.size() > 0;\n"
            "}\n"
        )
        findings = sweep.scan_text(text, "fragment.cpp")
        unbounded = [item for item in findings if item.classification == sweep.UNBOUNDED]
        self.assertEqual(len(unbounded), 1)
        finding = unbounded[0]
        self.assertEqual(finding.limit, "4'000'000")
        self.assertTrue(finding.blames_wrong_thing)
        self.assertIn("message_blames_wrong_thing", finding.secondary)

    def test_rust_metadata_gate_then_fs_read_is_unbounded(self):
        text = (
            "pub fn load(path: &Path) -> Result<Vec<u8>, Error> {\n"
            "    let metadata = fs::metadata(path)?;\n"
            "    if metadata.len() > MAX_BYTES {\n"
            "        return Err(Error::TooLarge);\n"
            "    }\n"
            "    let bytes = fs::read(path)?;\n"
            "    Ok(bytes)\n"
            "}\n"
        )
        findings = sweep.scan_text(text, "fragment.rs")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.UNBOUNDED)
        self.assertEqual(findings[0].language, "rust")
        self.assertFalse(findings[0].blames_wrong_thing)

    def test_silent_fallback_ranks_worst(self):
        text = (
            "def read(self):\n"
            "    try:\n"
            "        if self._path.stat().st_size > MAX_BYTES:\n"
            "            return ()\n"
            "        return self._path.read_bytes()\n"
            "    except OSError:\n"
            "        return ()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.UNBOUNDED)
        self.assertTrue(findings[0].silent)
        self.assertEqual(findings[0].rank, 0)


class BoundedReadTests(unittest.TestCase):
    def test_gate_before_read_of_limit_plus_one_is_bounded(self):
        text = (
            "def read_bounded(path, limit):\n"
            "    size = path.stat().st_size\n"
            "    if size > limit:\n"
            "        raise TooLarge('file-too-large')\n"
            "    with path.open('rb') as handle:\n"
            "        data = handle.read(limit + 1)\n"
            "    if len(data) > limit:\n"
            "        raise TooLarge('file-too-large')\n"
            "    return data\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 2)
        by_class = {item.classification for item in findings}
        self.assertEqual(by_class, {sweep.BOUNDED, sweep.REAL_BOUND})
        self.assertTrue(findings[0].metadata_can_refuse_valid_file)

    def test_chunked_read_with_running_total_is_bounded(self):
        text = (
            "def digest(path, limit):\n"
            "    st = os.lstat(path)\n"
            "    if st.st_size > limit:\n"
            "        return None, 'too-large'\n"
            "    size = 0\n"
            "    with open(path, 'rb') as handle:\n"
            "        while True:\n"
            "            chunk = handle.read(_CHUNK)\n"
            "            if not chunk:\n"
            "                break\n"
            "            size += len(chunk)\n"
            "            if size > limit:\n"
            "                return None, 'too-large'\n"
            "    return size, None\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.BOUNDED)
        self.assertIn("chunk", findings[0].read)


class RealBoundTests(unittest.TestCase):
    def test_len_of_bytes_read_is_a_real_bound(self):
        text = (
            "def parse(path, limit):\n"
            "    raw = path.read_bytes()\n"
            "    if len(raw) > limit:\n"
            "        raise TooLarge('file too large')\n"
            "    return raw\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.REAL_BOUND)
        self.assertEqual(findings[0].value_kind, "content")

    def test_len_of_a_name_is_a_real_bound_on_the_value(self):
        text = (
            "def valid(name):\n"
            "    if len(name) > MaxFileNameChars:\n"
            "        return False\n"
            "    return True\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.REAL_BOUND)
        self.assertEqual(findings[0].value_kind, "pathlen")
        self.assertFalse(findings[0].metadata_can_refuse_valid_file)

    def test_bytearray_size_is_content_not_metadata(self):
        text = (
            "bool parse(const QByteArray &data) {\n"
            "    if (data.size() > MaxFileBytes)\n"
            "        return false;\n"
            "    return true;\n"
            "}\n"
        )
        findings = sweep.scan_text(text, "fragment.cpp")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.REAL_BOUND)
        self.assertEqual(findings[0].value_kind, "content")


class DisplayAndBlameTests(unittest.TestCase):
    def test_display_decision_is_not_a_refusal(self):
        text = (
            "def describe(path, cap):\n"
            "    size = path.stat().st_size\n"
            "    if size > cap:\n"
            "        note = 'clamped'\n"
            "    else:\n"
            "        note = 'ok'\n"
            "    return note\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.DISPLAY)
        self.assertEqual(findings[0].message, "")

    def test_wrong_blame_message_when_no_read_follows(self):
        text = (
            "def load(path, limit):\n"
            "    size = path.stat().st_size\n"
            "    if size > limit:\n"
            "        raise LoadError('pointer is corrupt')\n"
            "    return None\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].classification, sweep.WRONG_BLAME)
        self.assertTrue(findings[0].blames_wrong_thing)

    def test_message_that_names_the_size_is_not_blame(self):
        text = (
            "def load(path, limit):\n"
            "    if path.stat().st_size > limit:\n"
            "        raise LoadError('file exceeds the byte limit')\n"
            "    return path.read_bytes()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(findings[0].classification, sweep.UNBOUNDED)
        self.assertFalse(findings[0].blames_wrong_thing)

    def test_conflated_message_is_flagged_but_not_blame(self):
        text = (
            "def load(path, limit):\n"
            "    if not path.is_file() or path.stat().st_size > limit:\n"
            "        raise LoadError('manifest missing or oversized')\n"
            "    return path.read_bytes()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(findings[0].classification, sweep.UNBOUNDED)
        self.assertFalse(findings[0].blames_wrong_thing)
        self.assertIn(
            "message_conflates_size_with_absence", findings[0].secondary
        )


class FalsePositiveTests(unittest.TestCase):
    PYTHON_COMMENT_AND_DOCSTRING_ARE_NOT_GATES_ROWS = (
        (
            'test_python_comment_and_docstring_are_not_gates',
            '"""A read must never consult st_size; if st_size > 4096: refuse."""\n# if path.stat().st_size > MAX_BYTES: raise TooLarge\ndef f(path):\n    return path.read_bytes()\n',
        ),
        (
            'test_identity_comparison_is_not_a_gate',
            "def verify(path, size):\n    if path.stat().st_size != size:\n        raise Changed('file changed while it was read')\n    return True\n",
        ),
    )

    def test_python_comment_and_docstring_are_not_gates_rows(self):
        for label, *row in self.PYTHON_COMMENT_AND_DOCSTRING_ARE_NOT_GATES_ROWS:
            with self.subTest(label):
                text = row[0]
                self.assertEqual(sweep.scan_text(text), [])

    CPP_LINE_AND_BLOCK_COMMENTS_ARE_NOT_GATES_ROWS = (
        (
            'test_cpp_line_and_block_comments_are_not_gates',
            '//! sysfs reports 4096 for every attribute; if (info.size() > 4096)\n//   that would refuse a five-byte value.\n/* if (info.size() > 4096) { return false; } */\nstatic bool f(const QFileInfo &info) { return info.isFile(); }\n',
            'fragment.cpp',
        ),
        # ``data`` is an untyped pointer here, so there is nothing to classify;
        # the point is that ``->`` must not be read as a ``>`` comparison and
        # pair the operand with an unrelated local named ``size``.
        (
            'test_arrow_operator_does_not_invent_a_comparison',
            'bool f(const QByteArray *data, qint64 max) {\n    if (data->size() > max)\n        return false;\n    return true;\n}\n',
            'fragment.cpp',
        ),
    )

    def test_cpp_line_and_block_comments_are_not_gates_rows(self):
        for label, *row in self.CPP_LINE_AND_BLOCK_COMMENTS_ARE_NOT_GATES_ROWS:
            with self.subTest(label):
                text = row[0]
                self.assertEqual(sweep.scan_text(text, row[1]), [])


class ShapeTests(unittest.TestCase):
    def test_two_gates_in_one_function_are_two_findings(self):
        text = (
            "def load(a, b):\n"
            "    if a.stat().st_size > LIMIT_A:\n"
            "        raise TooLarge('a too large')\n"
            "    data = a.read_bytes()\n"
            "    if b.stat().st_size > LIMIT_B:\n"
            "        raise TooLarge('b too large')\n"
            "    return data, b.read_bytes()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual([item.line for item in findings], [2, 5])
        self.assertEqual({item.classification for item in findings}, {sweep.UNBOUNDED})

    def test_lower_bound_refusal_is_reported_for_an_empty_file(self):
        text = (
            "def load(path, limit):\n"
            "    if not 1 <= path.stat().st_size <= limit:\n"
            "        raise TooLarge('unsafe, absent, or oversized asset')\n"
            "    return path.read_bytes()\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 2)
        self.assertEqual({item.classification for item in findings}, {sweep.UNBOUNDED})
        self.assertEqual({item.limit for item in findings}, {"1", "limit"})

    def test_reading_a_database_is_not_mistaken_for_a_file_read(self):
        text = (
            "def index(path, cap):\n"
            "    if path.stat().st_size > cap:\n"
            "        return None\n"
            "    with ZipFile(path) as archive:\n"
            "        return archive.read('manifest.json')\n"
        )
        findings = sweep.scan_text(text)
        self.assertEqual(len(findings), 1)
        self.assertNotEqual(findings[0].classification, sweep.UNBOUNDED)


class ReportingTests(unittest.TestCase):
    def test_summary_counts_every_class(self):
        text = (
            "def a(path, limit):\n"
            "    if path.stat().st_size > limit:\n"
            "        raise TooLarge('file too large')\n"
            "    return path.read_bytes()\n"
            "\n"
            "def b(raw, limit):\n"
            "    if len(raw) > limit:\n"
            "        raise TooLarge('file too large')\n"
            "    return raw\n"
        )
        findings = sweep.scan_text(text)
        summary = sweep.summarize(findings)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["by_class"][sweep.UNBOUNDED], 1)
        self.assertEqual(summary["by_class"][sweep.REAL_BOUND], 1)
        self.assertEqual(sum(summary["by_class"].values()), summary["total"])

    def test_table_hides_real_bounds_unless_asked(self):
        text = (
            "def b(raw, limit):\n"
            "    if len(raw) > limit:\n"
            "        raise TooLarge('file too large')\n"
            "    return raw\n"
        )
        findings = sweep.scan_text(text)
        summary = sweep.summarize(findings)
        short = sweep.format_table(findings, summary)
        self.assertIn("pass --all", short)
        full = sweep.format_table(findings, summary, show_all=True)
        self.assertIn("len(raw)", full)


if __name__ == "__main__":
    unittest.main()
