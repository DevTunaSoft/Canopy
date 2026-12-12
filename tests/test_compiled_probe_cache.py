"""The probe-object cache must never answer a question it was not asked.

The cache in ``tests/compiled_probe_cache.py`` exists to stop the suite from
recompiling the same translation unit once per run.  A cache is only worth its
complexity if it cannot serve an object that the current compiler, the current
flags and the current source would not have produced -- so these tests are
about *invalidation*, not about speed:

* the key moves when any source byte moves, when a ``-D`` moves and when the
  compiler identity moves;
* the temp directory the caller builds in is not part of the key, which is what
  lets a second run hit at all;
* a warm cache still fails on a source that does not compile: the broken text
  is a miss by construction, so the compiler runs and its error is the verdict;
* a command line the cache cannot model is passed through untouched.

The last group needs a real C++ driver; it skips (with the reason) where none
is installed, exactly like the compiled-input modules it serves.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import compiled_probe_cache as cache
from tests.qt_toolchain_support import default_compiler
from tests.test_c100_subprocess_bounds import run_bounded

GOOD = (
    "#include <cstdio>\n"
    "int twice(int value) { return value * 2; }\n"
    "int main() { std::printf(\"%d\\n\", twice(21)); return 0; }\n"
)
BROKEN = (
    "#include <cstdio>\n"
    "int main() { this is not C++; return 0; }\n"
)


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class KeyMovesWithItsInputs(unittest.TestCase):
    """The four inputs a compile depends on, one assertion each."""

    @classmethod
    def setUpClass(cls):
        cls.compiler = default_compiler()
        if cls.compiler is None:
            raise unittest.SkipTest("no C++ driver on this host (CXX/g++/clang++/c++)")

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="probe-cache-key-"))
        self.source = self.work / "unit.cpp"
        self.source.write_text(GOOD, encoding="utf-8")
        self.env = dict(os.environ)
        self.addCleanup(shutil.rmtree, str(self.work), True)

    def digest(self, flags=None, source=None):
        return cache.preprocessed_digest(
            self.compiler, ["-std=c++17"] if flags is None else flags,
            source or self.source, cwd=str(self.work), env=self.env)

    def test_the_same_source_and_flags_give_the_same_digest(self):
        self.assertEqual(self.digest(), self.digest())

    def test_a_source_edit_moves_the_digest(self):
        first = self.digest()
        self.source.write_text(GOOD.replace("21", "22"), encoding="utf-8")
        self.assertNotEqual(first, self.digest())

    def test_a_used_define_moves_the_digest(self):
        """The define's *effect* is what the preprocessor output carries."""
        self.source.write_text(
            '#include <cstdio>\n'
            'int main() { std::printf("%d\\n", VALUE); return 0; }\n',
            encoding="utf-8")
        self.assertNotEqual(
            self.digest(flags=["-std=c++17", "-DVALUE=1"]),
            self.digest(flags=["-std=c++17", "-DVALUE=2"]))

    def test_an_unused_define_still_moves_the_key(self):
        digest = self.digest()
        self.assertNotEqual(
            cache.object_key("identity", ["-std=c++17"], digest),
            cache.object_key("identity", ["-std=c++17", "-DFOO=1"], digest))

    def test_an_included_header_edit_moves_the_digest(self):
        header = self.work / "value.h"
        header.write_text("#define VALUE 21\n", encoding="utf-8")
        self.source.write_text(
            '#include "value.h"\n#include <cstdio>\n'
            "int main() { std::printf(\"%d\\n\", VALUE); return 0; }\n",
            encoding="utf-8")
        first = self.digest(flags=["-std=c++17", "-I", str(self.work)])
        header.write_text("#define VALUE 22\n", encoding="utf-8")
        self.assertNotEqual(
            first, self.digest(flags=["-std=c++17", "-I", str(self.work)]))

    def test_the_temp_directory_is_not_part_of_the_key(self):
        """Two builds of identical bytes in different directories share a key."""
        other = Path(tempfile.mkdtemp(prefix="probe-cache-key-other-"))
        self.addCleanup(shutil.rmtree, str(other), True)
        (other / "unit.cpp").write_text(GOOD, encoding="utf-8")
        first = self.digest()
        second = cache.preprocessed_digest(
            self.compiler, ["-std=c++17"], other / "unit.cpp",
            cwd=str(other), env=self.env)
        self.assertEqual(first, second)
        self.assertEqual(
            cache.object_key("identity", ["-std=c++17"], first),
            cache.object_key("identity", ["-std=c++17"], second))

    def test_the_object_key_separates_flags_and_compilers(self):
        digest = self.digest()
        self.assertNotEqual(cache.object_key("a", ["-O0"], digest),
                            cache.object_key("a", ["-O2"], digest))
        self.assertNotEqual(cache.object_key("a", ["-O0"], digest),
                            cache.object_key("b", ["-O0"], digest))


class CommandSplitting(unittest.TestCase):
    """What counts as a compile input and what is only for the linker."""

    def test_a_probe_link_line_splits_into_sources_flags_and_links(self):
        with tempfile.TemporaryDirectory(prefix="probe-cache-split-") as folder:
            first = Path(folder) / "harness.cpp"
            second = Path(folder) / "real.cpp"
            first.write_text(GOOD, encoding="utf-8")
            second.write_text(GOOD, encoding="utf-8")
            compiler, sources, output, compile_flags, link_flags = \
                cache.split_command(["g++", "-std=c++17", "-DFOO", "-I", folder,
                                     str(first), str(second), "-L/opt/lib",
                                     "-lQt6Core", "-o", str(Path(folder) / "p.exe")])
        self.assertEqual(compiler, "g++")
        self.assertEqual(sources, [str(first), str(second)])
        self.assertEqual(output, str(Path(folder) / "p.exe"))
        self.assertEqual(compile_flags, ["-std=c++17", "-DFOO", "-I", folder])
        self.assertEqual(link_flags, ["-L/opt/lib", "-lQt6Core"])

    def test_a_line_without_a_source_is_not_modelled(self):
        self.assertIsNone(cache.split_command(["g++", "-o", "x", "-lQt6Core"]))

    def test_a_missing_source_is_left_to_the_compiler(self):
        self.assertIsNone(cache.split_command(
            ["g++", "does-not-exist.cpp", "-o", "x"]))

    def test_a_line_without_an_output_is_not_modelled(self):
        with tempfile.TemporaryDirectory(prefix="probe-cache-split-") as folder:
            source = Path(folder) / "unit.cpp"
            source.write_text(GOOD, encoding="utf-8")
            self.assertIsNone(cache.split_command(["g++", "-c", str(source)]))


class WarmCacheStillFailsOnABrokenSource(unittest.TestCase):
    """The subject of the compiled gates: "this source compiles"."""

    @classmethod
    def setUpClass(cls):
        cls.compiler = default_compiler()
        if cls.compiler is None:
            raise unittest.SkipTest("no C++ driver on this host (CXX/g++/clang++/c++)")

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="probe-cache-behaviour-"))
        self.cache_dir = Path(tempfile.mkdtemp(prefix="probe-cache-store-"))
        self.addCleanup(shutil.rmtree, str(self.work), True)
        self.addCleanup(shutil.rmtree, str(self.cache_dir), True)
        cache._IDENTITY_CACHE.clear()
        self.environment = mock.patch.dict(os.environ, {
            "CANOPY_PROBE_CACHE_DIR": str(self.cache_dir),
            "CANOPY_PROBE_CACHE_LOG": str(self.cache_dir / "decisions.jsonl"),
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def build(self, source_text):
        """Build the probe from *source_text*; return ``(result, calls, objects)``."""
        source = self.work / "probe.cpp"
        source.write_text(source_text, encoding="utf-8")
        binary = self.work / "probe.exe"
        calls = []

        def run(argv):
            calls.append([str(part) for part in argv])
            return run_bounded(argv, 300, text=False)

        result = cache.cached_build(
            [self.compiler, "-std=c++17", "-O0", str(source), "-o", str(binary)],
            run=run, cwd=str(self.work))
        objects = [item for item in sorted(self.work.glob(".probe-*.o"))]
        return result, calls, objects

    def test_a_second_build_restores_the_object_instead_of_compiling(self):
        cold, cold_calls, cold_objects = self.build(GOOD)
        self.assertEqual(cold.returncode, 0, cold.stderr)
        self.assertEqual(len(cold_calls), 2, "one compile and one link")
        warm, warm_calls, warm_objects = self.build(GOOD)
        self.assertEqual(warm.returncode, 0, warm.stderr)
        self.assertEqual(len(warm_calls), 1, "a hit links, it does not compile")
        self.assertNotEqual(cold_calls[0], warm_calls[0])
        self.assertEqual([sha(item) for item in cold_objects],
                         [sha(item) for item in warm_objects],
                         "the restored object is the object that was compiled")

    def test_a_broken_source_is_a_miss_and_the_compile_fails(self):
        good, _calls, _objects = self.build(GOOD)
        self.assertEqual(good.returncode, 0, good.stderr)
        broken, calls, _objects = self.build(BROKEN)
        self.assertNotEqual(broken.returncode, 0,
                            "a warm cache served an object for source that does "
                            "not compile")
        self.assertIn(b"error", broken.stderr)
        self.assertEqual(len(calls), 1, "the broken source was compiled, not linked")
        events = (self.cache_dir / "decisions.jsonl").read_text(encoding="utf-8")
        self.assertIn('"miss-failed"', events)

    def test_the_failure_is_not_cached_so_the_fixed_source_rebuilds(self):
        self.build(BROKEN)
        fixed, _calls, _objects = self.build(GOOD)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertTrue((self.work / "probe.exe").is_file())

    def test_a_command_the_cache_cannot_model_is_passed_through(self):
        calls = []

        def run(argv):
            calls.append(list(argv))
            return cache.CachedResult(argv, 0)

        result = cache.cached_build(["g++", "-o", "nothing"],
                                    run=run, cwd=str(self.work))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(calls, [["g++", "-o", "nothing"]])


if __name__ == "__main__":
    unittest.main()
