"""Contract tests for the Rust lane's workspace membership and tree census.

`rust/canopy-status` was added as its own workspace root, so the CI lane that
exists to prove the Rust build never compiled it: the tree assertion enumerated
`canopy-core` and `canopy-contracts` and a third crate was simply invisible.
These tests pin the fix from both ends:

* the root workspace lists every crate directory, and `canopy-status` is no
  longer its own workspace root;
* every crate directory on disk must be a declared member, proven by running the
  workflow's own membership guard against fixture trees, including a fourth
  crate that nobody listed;
* the `cargo tree` census names all three crates, and fails when the tree is
  empty (the vacuous pass) or when an unexpected package appears;
* the test run is a workspace run, so `canopy-status`'s tests are executed.

The guard and census are extracted from `.github/workflows/rust.yml` and run as
shell here, so the workflow cannot drift from what these tests prove.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
RUST = ROOT / "rust"
MANIFEST = RUST / "Cargo.toml"
WORKFLOW = ROOT / ".github" / "workflows" / "rust.yml"
STATUS = RUST / "canopy-status"
STATUS_MANIFEST = STATUS / "Cargo.toml"

CRATES = ["canopy-contracts", "canopy-core", "canopy-evidence", "canopy-shellpack", "canopy-status"]
BASH = shutil.which("bash")
PYTHON3 = shutil.which("python3")
CARGO = shutil.which("cargo")

STEP = re.compile(r"^(\s*)- name:\s*(.+?)\s*$")
MEMBERS = re.compile(r"^members\s*=\s*\[(.*?)\]", re.MULTILINE | re.DOTALL)
TABLE = re.compile(r"^\s*\[([A-Za-z0-9_.\-]+)\]\s*$", re.MULTILINE)


def _workflow_text():
    return WORKFLOW.read_text(encoding="utf-8")


def _steps(text):
    """Map each workflow step name to its raw YAML lines."""
    lines = text.splitlines()
    steps = {}
    index = 0
    while index < len(lines):
        match = STEP.match(lines[index])
        if not match:
            index += 1
            continue
        indent = len(match.group(1))
        name = match.group(2).strip().strip("\"'")
        body = []
        index += 1
        while index < len(lines):
            line = lines[index]
            stripped = line.lstrip()
            if stripped.startswith("- ") and len(line) - len(stripped) <= indent:
                break
            body.append(line)
            index += 1
        steps[name] = body
    return steps


def _run_block(body):
    """Return the de-indented `run: |` script of one step."""
    out = []
    base = None
    collecting = False
    for line in body:
        if not collecting:
            if re.match(r"^\s*run:\s*\|\s*$", line):
                collecting = True
            continue
        if not line.strip():
            out.append("")
            continue
        indent = len(line) - len(line.lstrip())
        if base is None:
            base = indent
        if indent < base:
            break
        out.append(line[base:])
    return "\n".join(out).strip("\n") + "\n"


def _step_script(fragment):
    for name, body in _steps(_workflow_text()).items():
        if fragment in name:
            return _run_block(body)
    raise AssertionError(f"workflow has no step named like {fragment!r}")


def _members_from_text(text):
    if tomllib is not None:
        try:
            return list(tomllib.loads(text)["workspace"]["members"])
        except (KeyError, tomllib.TOMLDecodeError):
            pass
    block = MEMBERS.search(text)
    if block is None:
        return []
    return [part.strip().strip("\"'") for part in block.group(1).split(",") if part.strip()]


def _manifest(path):
    text = path.read_text(encoding="utf-8")
    if tomllib is not None:
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return {}
    return {}


def _manifest_table(path, *keys):
    table = _manifest(path)
    for key in keys:
        table = table.get(key, {})
    return table


def _run(command, cwd, env=None):
    return subprocess.run(
        command,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _write_fixture(root, members, directories):
    (root / "Cargo.toml").write_text(
        "[workspace]\nresolver = \"2\"\nmembers = [\n"
        + "".join(f'    "{member}",\n' for member in members)
        + "]\n",
        encoding="utf-8",
    )
    for directory in directories:
        crate = root / directory
        crate.mkdir()
        (crate / "Cargo.toml").write_text(
            f'[package]\nname = "{directory}"\nversion = "0.0.0"\n', encoding="utf-8"
        )


class RustWorkspaceMembership(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for path in (MANIFEST, WORKFLOW, STATUS_MANIFEST):
            assert path.is_file(), f"missing {path}"

    # -- the workspace itself -------------------------------------------------

    def test_root_workspace_exists_and_declares_the_three_crates(self):
        text = MANIFEST.read_text(encoding="utf-8")
        self.assertIn("[workspace]", text)
        self.assertIn('resolver = "2"', text)
        members = _members_from_text(text)
        self.assertTrue(members, "workspace members list is empty")
        self.assertEqual(sorted(members), CRATES)

    def test_every_member_directory_exists_with_a_matching_package(self):
        inherited = _manifest_table(MANIFEST, "workspace", "package")
        self.assertEqual(inherited.get("edition"), "2021")
        for member in _members_from_text(MANIFEST.read_text(encoding="utf-8")):
            manifest = RUST / member / "Cargo.toml"
            self.assertTrue(manifest.is_file(), f"{member} has no Cargo.toml")
            package = _manifest_table(manifest, "package")
            self.assertEqual(package.get("name"), member)
            edition = package.get("edition")
            if isinstance(edition, dict) and edition.get("workspace") is True:
                edition = inherited.get("edition")
            self.assertEqual(edition, "2021", f"{member} does not use edition 2021")

    def test_status_crate_is_not_its_own_workspace_root(self):
        text = STATUS_MANIFEST.read_text(encoding="utf-8")
        self.assertNotIn("[workspace]", text)
        self.assertEqual(_manifest_table(STATUS_MANIFEST, "workspace"), {})

    def test_no_member_declares_a_nested_workspace(self):
        for member in CRATES:
            manifest = RUST / member / "Cargo.toml"
            text = manifest.read_text(encoding="utf-8")
            self.assertNotRegex(
                text, r"(?m)^\s*\[workspace\]", f"{member} re-declares a workspace root"
            )

    def test_no_nested_lockfile_shadows_the_workspace_lock(self):
        # A member's own Cargo.lock is ignored by cargo and only misleads: the
        # locked build is rust/Cargo.lock.
        self.assertFalse((STATUS / "Cargo.lock").exists())
        self.assertTrue((RUST / "Cargo.lock").is_file())
        lock = (RUST / "Cargo.lock").read_text(encoding="utf-8")
        self.assertIn('name = "canopy-status"', lock)

    # -- cargo agrees ---------------------------------------------------------

    @unittest.skipUnless(CARGO, "cargo is not installed")
    def test_cargo_metadata_lists_all_three_members(self):
        result = _run(
            [CARGO, "metadata", "--no-deps", "--offline", "--format-version", "1"],
            cwd=RUST,
            env={**os.environ, "CARGO_NET_OFFLINE": "true"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        metadata = json.loads(result.stdout)
        workspace = Path(metadata["workspace_root"]).resolve()
        self.assertEqual(workspace, RUST.resolve())
        names = sorted(package["name"] for package in metadata["packages"])
        self.assertEqual(names, CRATES)
        for package in metadata["packages"]:
            self.assertTrue(Path(package["manifest_path"]).is_file())

    @unittest.skipUnless(CARGO, "cargo is not installed")
    def test_status_crate_test_targets_are_part_of_the_workspace(self):
        result = _run(
            [CARGO, "metadata", "--no-deps", "--offline", "--format-version", "1"],
            cwd=RUST,
            env={**os.environ, "CARGO_NET_OFFLINE": "true"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        metadata = json.loads(result.stdout)
        status = next(p for p in metadata["packages"] if p["name"] == "canopy-status")
        kinds = {kind for target in status["targets"] for kind in target["kind"]}
        self.assertIn("lib", kinds)
        self.assertIn("bin", kinds)
        integration = sorted(
            target["name"]
            for target in status["targets"]
            if "test" in target["kind"] and target["name"] not in {"canopy-status", "canopy_status"}
        )
        self.assertIn("cli_contract", integration)
        self.assertIn("status_contract", integration)

    # -- the workflow's own guards, executed --------------------------------

    def _guard(self):
        script = _step_script("crate directory is a workspace member")
        self.assertIn("unmembered", script)
        return script

    def _run_guard(self, script, root):
        self.assertTrue(BASH, "bash is not installed")
        self.assertTrue(PYTHON3, "python3 is not installed")
        return _run([BASH, "-c", script], cwd=root)

    def test_membership_guard_accepts_the_real_workspace(self):
        result = self._run_guard(self._guard(), RUST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("workspace members:", result.stdout)
        for crate in CRATES:
            self.assertIn(crate, result.stdout)

    def test_membership_guard_detects_a_fourth_crate_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_fixture(root, CRATES, CRATES + ["canopy-extra"])
            result = self._run_guard(self._guard(), root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("canopy-extra", result.stderr)
            self.assertIn("not in the workspace", result.stderr)
            self.assertNotIn("canopy-contracts", result.stderr)

    def test_membership_guard_detects_a_member_without_a_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_fixture(root, CRATES, CRATES[:2])
            result = self._run_guard(self._guard(), root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("canopy-status", result.stderr)
            self.assertIn("no crate directory", result.stderr)

    def test_membership_guard_rejects_an_empty_members_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text("[workspace]\nmembers = []\n", encoding="utf-8")
            result = self._run_guard(self._guard(), root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("empty", result.stderr)

    # -- the tree census, executed with a stub cargo -------------------------

    def _census(self):
        script = _step_script("workspace tree is exactly")
        for crate in CRATES:
            self.assertIn(crate, script)
        return script

    def test_tree_census_names_all_three_crates(self):
        script = self._census()
        expected = 'expected="canopy-contracts canopy-core canopy-evidence canopy-shellpack canopy-status"'
        self.assertIn(expected, script)
        self.assertIn("cargo tree --workspace --locked --edges normal --prefix none", script)

    def test_tree_census_is_not_vacuous(self):
        script = self._census()
        # An empty `cargo tree` must fail, not pass because there was nothing to
        # contradict the allowlist.
        self.assertRegex(script, r'if \[ -z "\$actual" \]')
        self.assertIn("vacuous", script)
        self.assertIn('if [ "$actual" != "$expected" ]', script)

    def test_tree_census_fails_on_an_unexpected_package(self):
        result = self._census_result(
            "canopy-contracts v0.1.0\ncanopy-core v0.1.0\ncanopy-status v0.1.0\nserde v1.0.0\n"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("workspace tree is", result.stderr)
        self.assertIn("serde", result.stderr)

    def test_tree_census_fails_on_an_empty_tree(self):
        result = self._census_result("")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("vacuous", result.stderr)

    def test_tree_census_accepts_exactly_the_three_crates(self):
        result = self._census_result(
            "canopy-contracts v0.1.0 (/rust/canopy-contracts)\n\n"
            "canopy-core v0.1.0 (/rust/canopy-core)\n\n"
            "canopy-evidence v0.1.0 (/rust/canopy-evidence)\n\n"
            "canopy-shellpack v0.1.0 (/rust/canopy-shellpack)\n\n"
            "canopy-status v0.1.0 (/rust/canopy-status)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("workspace tree: canopy-contracts canopy-core canopy-evidence canopy-shellpack canopy-status", result.stdout)

    def _census_result(self, tree_output):
        script = self._census()
        self.assertTrue(BASH, "bash is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bindir = root / "bin"
            bindir.mkdir()
            stub = bindir / "cargo"
            stub.write_text(
                "#!/bin/sh\nprintf '%s\\n' " + shlex.quote(tree_output), encoding="utf-8"
            )
            stub.chmod(0o755)
            script_path = root / "census.sh"
            script_path.write_text(script, encoding="utf-8")
            env = {**os.environ, "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", "")}
            return _run([BASH, str(script_path)], cwd=root, env=env)

    # -- the run that proves it ---------------------------------------------

    def test_workflow_runs_tests_across_the_workspace(self):
        joined = _workflow_text()
        self.assertIn("cargo test --locked --workspace --all-targets", joined)
        self.assertIn("cargo test --locked --workspace --doc", joined)
        self.assertIn("cargo clippy --workspace --all-targets --locked", joined)
        self.assertIn("cargo fmt --all --check", joined)

    def test_workflow_has_no_pair_only_allowlist_left(self):
        text = _workflow_text()
        self.assertNotIn("canopy-(core|contracts)", text)
        self.assertNotIn("grep -Ev", text)
        self.assertIn('expected="canopy-contracts canopy-core canopy-evidence canopy-shellpack canopy-status"', text)

    def test_workflow_runs_on_rust_changes(self):
        text = _workflow_text()
        self.assertGreaterEqual(text.count('- "rust/**"'), 2)
        self.assertEqual(text.count('- ".github/workflows/rust.yml"'), 2)


if __name__ == "__main__":
    unittest.main()
