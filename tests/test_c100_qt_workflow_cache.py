"""Text-level contract for the incremental build cache in the Qt evidence job.

The workflow is parsed as text on purpose: this suite must run anywhere the
repository is checked out, without PyYAML. What it guards is not YAML shape but
the cache contract:

  * the cache is restored before the build and saved after it, as two separate
    actions, using a key bounded to the workflow bytes, the toolchain and the
    C++/QML sources;
  * a cache hit never replaces a test run - the compiled test step stays
    unconditional and its result is the job result;
  * a corrupt or partial restore degrades to one clean configure+build with a
    QT_CACHE_REBUILD: marker instead of failing the job;
  * only the build directory is cached, never asserted evidence, never secrets;
  * the job id and trigger events are unchanged.

A green build is still only build/runtime evidence; see the workflow header.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "classic-qt.yml"

STEP_START = re.compile(r"^      - (?:name|uses):", re.MULTILINE)
TEST_STEP_NAME = "Execute the compiled Qt tests and the SafeUriOpen behaviour matrix"


def split_steps(text):
    """Split the job body into per-step text blocks, preserving order."""
    starts = [match.start() for match in STEP_START.finditer(text)]
    steps = []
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
        restore_at = self.text.index("actions/cache/restore@")
        configure_at = self.text.index("cmake -S prototype/classic")
        build_at = self.text.index("cmake --build build/classic")
        save_at = self.text.index("actions/cache/save@")
        self.assertLess(restore_at, configure_at)
        self.assertLess(configure_at, build_at)
        self.assertLess(build_at, save_at)

    def test_restore_and_save_are_separate_actions(self):
        self.assertEqual(self.text.count("actions/cache/restore@"), 1)
        self.assertEqual(self.text.count("actions/cache/save@"), 1)
        self.assertNotIn("uses: actions/cache@", self.text)
        restore = only_step(self.steps, "actions/cache/restore@")
        save = only_step(self.steps, "actions/cache/save@")
        self.assertIn("path: build/classic", restore)
        self.assertIn("key: ${{ steps.qt-build-cache-key.outputs.key }}", restore)
        self.assertIn("path: build/classic", save)
        self.assertIn("key: ${{ steps.qt-build-cache-key.outputs.key }}", save)
        # A near-miss tree would only pay for its own download before a full
        # recompile, so the restore must stay exact-key only.
        self.assertNotIn("restore-keys:", directives(restore))

    def test_cache_key_binds_workflow_toolchain_and_sources(self):
        key_line = next(
            line for line in self.text.splitlines()
            if 'key="qt-evidence-' in line
        )
        self.assertIn("workflow_hash", key_line)
        self.assertIn("sources_hash", key_line)
        self.assertIn("cmake${cmake_version}", key_line)
        self.assertIn("cc${cc_version}", key_line)
        self.assertIn("qt${qt_version}", key_line)
        self.assertIn("src${sources_hash", key_line)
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
            body = directives(step)
            paths = re.findall(r"^\s+path: (.+)$", body, re.MULTILINE)
            self.assertEqual(paths, ["build/classic"])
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

    def test_cache_hit_refreshes_mtimes_so_the_build_is_incremental(self):
        compile_step = only_step(self.steps, "cmake --build build/classic")
        record_at = compile_step.index("build/classic/.qt-build-sources")
        touch_at = compile_step.index("find build/classic -exec touch")
        build_at = compile_step.index("cmake --build build/classic")
        self.assertLess(record_at, touch_at)
        self.assertLess(touch_at, build_at)
        self.assertIn(
            'if [ "${recorded}" = "${QT_CACHE_SOURCES_HASH}" ]', compile_step)
        self.assertIn(
            "printf '%s\\n' \"${QT_CACHE_SOURCES_HASH}\" > build/classic/.qt-build-sources",
            compile_step)
        # Ninja's dep log records the mtimes of the previous run's sources, so a
        # fresh checkout makes every edge dirty even when the bytes match the
        # key. It must be dropped before the build, or a hit does nothing.
        deps_at = compile_step.index("rm -f build/classic/.ninja_deps")
        self.assertLess(touch_at, deps_at)
        self.assertLess(deps_at, build_at)
        self.assertIn("QT_CACHE_HIT: ", compile_step)
        self.assertIn("QT_CACHE_MISS: ", compile_step)

    def test_corrupt_cache_degrades_to_one_clean_rebuild(self):
        compile_step = only_step(self.steps, "QT_CACHE_REBUILD:")
        marker_at = compile_step.index("restored build tree failed to build")
        delete_at = compile_step.index("rm -rf build/classic", marker_at)
        reconfigure_at = compile_step.index("cmake -S prototype/classic", marker_at)
        retry_build_at = compile_step.index("cmake --build build/classic", marker_at)
        self.assertLess(marker_at, delete_at)
        self.assertLess(delete_at, reconfigure_at)
        self.assertLess(reconfigure_at, retry_build_at)
        self.assertEqual(compile_step.count("cmake --build build/classic"), 2)
        self.assertTrue(compile_step.rstrip().endswith("exit 1"))
        self.assertIn("QT_CACHE_REBUILD_FAILED", compile_step)
        # Bounded by construction: no loop, exactly one retry build.
        self.assertIsNone(re.search(r"(?m)^\s+(for|while|until)\s", compile_step))

    def test_mismatched_source_record_is_discarded_before_use(self):
        compile_step = only_step(self.steps, "QT_CACHE_REBUILD:")
        check_at = compile_step.index(
            'if [ "${recorded}" = "${QT_CACHE_SOURCES_HASH}" ]')
        touch_at = compile_step.index("find build/classic -exec touch")
        mismatch_at = compile_step.index("records sources")
        discard_at = compile_step.index("rm -rf build/classic", mismatch_at)
        build_at = compile_step.index("cmake --build build/classic")
        self.assertLess(check_at, touch_at)
        self.assertLess(touch_at, mismatch_at)
        self.assertLess(mismatch_at, discard_at)
        self.assertLess(discard_at, build_at)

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
