"""Text-level contract for the incremental build cache in the Qt evidence job.

The workflow is parsed as text on purpose: this suite must run anywhere the
repository is checked out, without PyYAML. What it guards is not YAML shape but
the cache contract:

  * the cache is restored before the build and saved after it, as two separate
    actions, using a key bounded to the workflow bytes, the toolchain and the
    C++/QML sources;
  * the restore only makes recompilation cheap - the build still runs, and a
    cache hit never replaces a test run: the compiled test step stays
    unconditional and its result is the job result;
  * a corrupt or partial restore degrades to one clean configure+build with a
    QT_CACHE_REBUILD: marker instead of failing the job;
  * only build/ paths are cached, never asserted evidence, never secrets;
  * the job id and trigger events are unchanged.

A green build is still only build/runtime evidence; see the workflow header.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW, STEP_START, TEST_STEP_NAME, CACHE_PATHS = (
    ROOT / ".github" / "workflows" / "classic-qt.yml",
    re.compile(r"^      - (?:name|uses):", re.MULTILINE),
    "Execute the compiled Qt tests and the SafeUriOpen behaviour matrix",
    ["build/classic", "build/ccache"],
)


def split_steps(text):
    """Split the job body into per-step text blocks, preserving order."""
    starts, steps = [match.start() for match in STEP_START.finditer(text)], []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        steps.append(text[start:end])
    return steps


def directives(text):
    """Drop comment-only lines so prose cannot satisfy or break a check."""
    return "\n".join(
        line for line in text.splitlines()
        if not line.strip().startswith("#")
    )


def cache_paths(step):
    """Read the ``path: |`` block of a cache step as a list of paths."""
    lines = directives(step).splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^\s+path: \|$", line):
            indent, found = len(line) - len(line.lstrip()), []
            for entry in lines[index + 1:]:
                if not entry.strip():
                    continue
                if len(entry) - len(entry.lstrip()) <= indent:
                    break
                found.append(entry.strip())
            return found
    return []


def only_step(steps, needle):
    """Return the single step block containing ``needle``."""
    matches = [step for step in steps if needle in step]
    if len(matches) != 1:
        raise AssertionError(
            "expected exactly one step containing %r, found %d"
            % (needle, len(matches))
        )
    return matches[0]


class QtWorkflowCacheContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Normalise line endings so the contract reads the same on a Windows
        # checkout (CRLF) and on the Ubuntu runner that executes it.
        cls.text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
        cls.steps = split_steps(cls.text)

    def test_workflow_file_and_job_identity_are_unchanged(self):
        self.assertTrue(WORKFLOW.is_file())
        self.assertGreater(len(self.text), 1000)
        self.assertIn("  qt-evidence:\n", self.text)
        self.assertIn("runs-on: ubuntu-24.04", self.text)
        self.assertIn("contents: read", self.text)

    def test_workflow_triggers_the_same_events(self):
        self.assertIn("  pull_request:\n", self.text)
        self.assertIn("  workflow_dispatch:\n", self.text)
        self.assertIn(
            "branches: [main, integration/canopy-plasma6-20261127, "
            "integration/canopy-classic-20261123]",
            self.text,
        )
        # The three event keys are still the only top-level triggers.
        triggers = re.search(
            r"^on:\n(.*?)^permissions:", self.text, re.MULTILINE | re.DOTALL
        )
        self.assertIsNotNone(triggers)
        top_level = re.findall(r"^  ([a-z_]+):", triggers.group(1), re.MULTILINE)
        self.assertEqual(sorted(top_level),
                         ["pull_request", "push", "workflow_dispatch"])

    def test_restore_precedes_build_and_save_follows_it(self):
        restore_at, configure_at, build_at, save_at = (
            self.text.index("actions/cache/restore@"),
            self.text.index("cmake -S prototype/classic"),
            self.text.index("cmake --build build/classic"),
            self.text.index("actions/cache/save@"),
        )
        self.assertLess(restore_at, configure_at)
        self.assertLess(configure_at, build_at)
        self.assertLess(build_at, save_at)

    def test_restore_and_save_are_separate_actions(self):
        self.assertEqual(self.text.count("actions/cache/restore@"), 1)
        self.assertEqual(self.text.count("actions/cache/save@"), 1)
        self.assertNotIn("uses: actions/cache@", self.text)
        restore, save = (
            only_step(self.steps, "actions/cache/restore@"),
            only_step(self.steps, "actions/cache/save@"),
        )
        for step in (restore, save):
            self.assertIn("key: ${{ steps.qt-build-cache-key.outputs.key }}", step)
        # A near-miss may only reuse the toolchain-scoped prefix; it may never
        # claim a key that was built from these exact sources.
        self.assertIn(
            "restore-keys: ${{ steps.qt-build-cache-key.outputs.prefix }}-",
            restore,
        )

    def test_cache_key_binds_workflow_toolchain_and_sources(self):
        prefix_line = next(
            line for line in self.text.splitlines()
            if 'prefix="qt-evidence-' in line
        )
        key_line = next(
            line for line in self.text.splitlines()
            if 'key="${prefix}-src${sources_hash' in line
        )
        self.assertIn("workflow_hash", prefix_line)
        self.assertIn("cmake${cmake_version}", prefix_line)
        self.assertIn("cc${cc_version}", prefix_line)
        self.assertIn("qt${qt_version}", prefix_line)
        self.assertIn("src${sources_hash", key_line)
        # The prefix must not encode the sources, or the fallback could never
        # reach a tree that was built from different ones.
        self.assertNotIn("sources_hash", prefix_line)
        # Every key component is actually computed from the checkout.
        self.assertIn("sha256sum .github/workflows/classic-qt.yml", self.text)
        self.assertIn("git ls-files -z prototype/classic", self.text)
        self.assertIn("cmake --version", self.text)
        self.assertIn("c++ -dumpfullversion", self.text)

    def test_cache_never_leaves_the_build_directory_or_takes_secrets(self):
        cache_steps = [step for step in self.steps
                       if "actions/cache/restore@" in step
                       or "actions/cache/save@" in step]
        self.assertEqual(len(cache_steps), 2)
        for step in cache_steps:
            body, paths = directives(step), cache_paths(step)
            self.assertEqual(paths, CACHE_PATHS)
            for path in paths:
                self.assertTrue(path.startswith("build/"))
            self.assertNotIn("test-artifacts", body)
            self.assertNotIn("production-icons", body)
        self.assertNotIn("secrets.", self.text)

    def test_compiled_test_step_is_unconditional(self):
        test_step = only_step(self.steps, TEST_STEP_NAME)
        self.assertNotIn("\n        if:", test_step)
        self.assertNotIn("cache-hit", test_step)
        self.assertIn("tools/ci/run_qt_tests.sh", test_step)
        self.assertIn("--require-toolchain", test_step)
        self.assertGreater(
            self.text.index(TEST_STEP_NAME),
            self.text.index("cmake --build build/classic"),
        )

    def test_save_is_not_gated_on_a_cache_hit(self):
        save = only_step(self.steps, "actions/cache/save@")
        self.assertNotIn("cache-hit", save)
        self.assertIn("if: success()", save)

    def test_compiler_cache_is_installed_and_wired_into_configure(self):
        install = only_step(self.steps, "Install Qt 6.4+ build and headless")
        self.assertRegex(install, r"build-essential\s+ccache\s+cmake")
        configure = only_step(self.steps, "      - name: Configure\n")
        self.assertIn("-DCMAKE_CXX_COMPILER_LAUNCHER=ccache", configure)
        build_step = only_step(self.steps, "      - name: Compile\n")
        for step in (configure, build_step):
            self.assertIn("CCACHE_DIR: ${{ github.workspace }}/build/ccache", step)
            self.assertIn("CCACHE_MAXSIZE:", step)
        # The compiler cache is written inside the build directory that is
        # cached, so no cache path escapes the workspace.
        self.assertIn("build/ccache", CACHE_PATHS)

    def test_cache_hit_still_runs_the_build(self):
        compile_step = only_step(self.steps, "cmake --build build/classic")
        hit_at, build_at = (
            compile_step.index("QT_CACHE_HIT: "),
            compile_step.index("cmake --build build/classic"),
        )
        self.assertLess(hit_at, build_at)
        self.assertIn("QT_CACHE_MISS: ", compile_step)
        self.assertIn("ccache --show-stats", compile_step)
        # No mtime trick and no early exit: a hit changes how long the build
        # takes, never whether it happens.
        self.assertNotIn("find build/classic -exec touch", compile_step)
        self.assertNotIn("build/classic/.qt-build-sources", compile_step)

    def test_corrupt_cache_degrades_to_one_clean_rebuild(self):
        compile_step = only_step(self.steps, "QT_CACHE_REBUILD:")
        marker_at = compile_step.index("restored build tree failed to build")
        delete_at, reconfigure_at, retry_build_at = (
            compile_step.index("rm -rf build/classic", marker_at),
            compile_step.index("cmake -S prototype/classic", marker_at),
            compile_step.index("cmake --build build/classic", marker_at),
        )
        self.assertLess(marker_at, delete_at)
        self.assertLess(delete_at, reconfigure_at)
        self.assertLess(reconfigure_at, retry_build_at)
        self.assertEqual(compile_step.count("cmake --build build/classic"), 2)
        self.assertTrue(compile_step.rstrip().endswith("exit 1"))
        self.assertIn("QT_CACHE_REBUILD_FAILED", compile_step)
        # Only the CMake tree is dropped; the content-addressed compiler cache
        # survives the repair.
        self.assertNotIn("rm -rf build/ccache", compile_step)
        # Bounded by construction: no loop, exactly one retry build.
        self.assertIsNone(re.search(r"(?m)^\s+(for|while|until)\s", compile_step))

    def test_compile_refuses_to_retry_a_cold_build(self):
        compile_step = only_step(self.steps, "QT_BUILD_FAILED")
        self.assertIn("QT_BUILD_FAILED: build failed with no restored tree", compile_step)
        self.assertLess(
            compile_step.index("QT_BUILD_FAILED: build failed with no restored tree"),
            compile_step.index("restored build tree failed to build"),
        )

    def test_existing_step_names_are_kept(self):
        for name in (
            "Install Qt 6.4+ build and headless runtime dependencies",
            "Configure",
            "Compile",
            TEST_STEP_NAME,
            "Stage exact SHA-verified v3 five-icon production pack",
            "Verify real GIO launcher path and opt-in safety",
            "Verify Classic dock launch source contracts",
            "Require verified v3 production pack in the compiled runtime",
            "Headless startup smoke test",
            "Capture three real screenshots from the compiled binary",
            "Upload compile and runtime evidence",
        ):
            with self.subTest(step=name):
                self.assertEqual(
                    self.text.count("      - name: %s\n" % name), 1,
                    "step %r was renamed, removed or duplicated" % name,
                )

    def test_upload_step_still_runs_on_failure(self):
        upload = only_step(self.steps, "actions/upload-artifact@")
        self.assertIn("if: always()", upload)
        self.assertIn("path: test-artifacts/", upload)


if __name__ == "__main__":
    unittest.main()
