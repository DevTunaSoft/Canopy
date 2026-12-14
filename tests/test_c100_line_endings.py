"""Line-ending contract over every tracked text file.

Two pull requests landed with CRLF and the trunk paid for both: one turned a
75-line change into 2,188 insertions, and ``tools/qa/guest_launch.sh`` shipped
with a carriage return in its shebang, so GNU bash refused to run it on the
guest while this host's MSYS bash still executed it -- green here, red there.
``.gitattributes`` now declares ``*.sh text eol=lf``, which fixes that one
class. Nothing proves the rest of the tree is clean, and a rule that only
covers one suffix says nothing about where the next CRLF lands.

What this module locks down:

* every tracked file whose suffix is a declared text kind is read and fails on
  CRLF (or a bare CR), naming the file and its line count;
* a UTF-8 BOM is *reported*, never failed: several committed modules carry one
  deliberately and the byte is not a line ending;
* ``.gitattributes`` must exist and declare ``*.sh text eol=lf``;
* every text kind that has no ``eol=lf`` rule is reported, because a kind with
  no rule is where the next CRLF will land unopposed;
* a small explicit allowlist may name files that legitimately carry CRLF (a
  Windows fixture), each with a reason, and a missing allowlisted path fails.

Bytes come from the **index** (``git cat-file --batch`` over ``:<path>``), not
from the worktree. That is what will be committed, so ``core.autocrlf``, a
Windows editor, or a checkout-time ``eol=lf`` conversion cannot make a CRLF
blob look clean -- the exact way ``guest_launch.sh`` stayed green on this host.

Legacy debt: the trunk already carries committed CRLF text files that predate
this gate. They are pinned by path and count in ``LEGACY_CRLF_DEBT``; the gate
fails if any of them grows and fails on any file that is not in it. The table
may only shrink -- normalise a file, delete its row, and the gate tightens.
``.sh`` is never debt: scripts are zero-tolerance because they are the kind a
guest actually executes.

Converting a file to LF changes its bytes, so the conversion itself is audited
too. ``CONVERTED_FROM_CRLF`` pins, for every file this branch normalised, the
old CRLF line count and the SHA-256 of the pre-conversion blob; the real-tree
test re-inserts CR before every LF and requires that digest back, which proves
the commit removed carriage returns and nothing else. ``PINNED_CRLF_EVIDENCE``
names the files that must *not* be converted because another tracked file
records their digest -- the raw soak evidence a test re-hashes, the
``SHA256SUMS`` bundles and the digests quoted in review docs. Converting those
would leave a digest that no longer describes the artifact it pins.
"""
import hashlib
import posixpath
import re
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Suffixes this contract reads. Anything else is skipped and counted.
TEXT_KINDS = (
    ".py", ".sh", ".qml", ".cpp", ".h", ".md", ".yml", ".yaml",
    ".json", ".rs", ".toml", ".txt", ".cfg",
)

#: Suffixes that are binary by construction: never opened as text.
BINARY_KINDS = (".png", ".jpg", ".ico", ".zip", ".kpackage", ".woff")

UTF8_BOM = b"\xef\xbb\xbf"

#: Files that legitimately carry CRLF, with the reason they must. Empty today:
#: no tracked fixture needs CRLF (the journal fixtures under
#: tests/fixtures/native_soak are LF). The mechanism is exercised by the
#: fixture tests below; a future Windows sample (a .cmd/.reg fixture) gets a
#: row here so the gate keeps reading it instead of failing it.
ALLOWLIST: tuple = ()

#: Committed CRLF text files audited at this branch point, path -> CRLF lines.
#: Pre-gate debt, not permission: a row may only be deleted, and a file may
#: only lose CRLF lines. ``tools/qa/guest_launch.sh`` is deliberately absent --
#: it is ``.sh`` and .sh is zero-tolerance (PR #957 normalises it).
#:
#: Most of what is left is *frozen* evidence: another tracked file records the
#: SHA-256 of these exact bytes (see ``PINNED_CRLF_EVIDENCE`` below). Rewriting
#: one would leave a committed digest that no longer describes the artifact it
#: claims to pin -- a silent lie about what came off the guest -- so the bytes
#: stay and the row stays. Only files nothing else hashes may be converted.
LEGACY_CRLF_DEBT = {
    "docs/evidence/classic-remaining-dock-launch-b3d2552/sha256.txt": 15,
    "prototype/classic/SettingsPanel.qml": 859,
    "prototype/classic/main.cpp": 5477,
    "scratch/lacos_atomic_updates/evidence/fixture_gate_stdout.txt": 8,
    "scratch/native_a11y/native_a11y_verification.json": 445,
    "scratch/native_build_baseline/HOST_COMMANDS.json": 102,
    "scratch/native_build_baseline/SMOKE_RESULT.json": 66,
    "scratch/native_display/blocker_vbox_guestprops.txt": 7,
    "scratch/native_display/blocker_vbox_runningvms.txt": 1,
    "scratch/native_display/probe_result.json": 428,
    "scratch/native_display/probe_result_RED_base.json": 288,
    "scratch/native_dock_geometry/measurements/geometry.json": 346,
    "scratch/native_launcher/plasma_launch_evidence.json": 374,
    "scratch/native_launcher/synthetic_verify_report.json": 11,
    "scratch/native_multimonitor/fixtures.json": 906,
    "scratch/native_notifications/evidence/m3_evidence.json": 106,
    "scratch/native_perf/raw/canopy_idle.json": 189,
    "scratch/native_perf/raw/stock_idle.json": 189,
    "scratch/native_quick_controls/evidence/runtime_verdicts.json": 94,
    "scratch/native_stability/raw/pilot.json": 202,
    "scratch/native_stability/raw/pilot2.json": 189,
    "scratch/native_stability/raw/report_stdout.txt": 23,
    "scratch/native_stability/raw/soak.json": 304,
    "scratch/native_stability/raw/soak_remediated.json": 462,
    "scratch/native_suspend/evidence/after_observe.txt": 18,
    "scratch/native_suspend/evidence/before_observe.txt": 18,
    "scratch/native_suspend/evidence/runtime_verdicts.json": 104,
    "scratch/native_tasks_model/evidence/runtime_report.json": 254,
    "scratch/pr749_incident/vm/vbox_correlation.txt": 13,
}

#: Files this change converted from CRLF to LF, path -> (CRLF lines removed,
#: SHA-256 of the blob as committed before the conversion). The rows are not a
#: claim in a commit message: the real-tree test below re-derives them on every
#: run. The committed blob must carry no CR, its line count must equal the
#: pinned number, and re-inserting CR before every LF must reproduce the
#: pre-conversion digest byte for byte. That is the whole proof -- the only
#: difference between the two blobs is the removed carriage returns.
CONVERTED_FROM_CRLF = {
    "docs/ROADMAP.md": (
        121, "a14596fd126d89122168fcd000750da6e69d6e23dffbfe7e658522574bb13b18"),
    "scratch/native_dev_artifact/DEV_ARTIFACT.json": (
        85, "99bf978efa77dbae8d80bf5a40d2e950c082691d2db3e1c0dc13c604b018803b"),
    "scratch/native_host_events/evidence.json": (
        56, "1a59f1b5783fd0b72af5f9a3c4ab1c4bfcca3f0606c1a095c700b6a7f76d501f"),
}

#: CRLF files this change deliberately left alone because a tracked file pins
#: their bytes: path -> the file that records the digest. Converting one would
#: invalidate that pin, and the pin is the evidence's provenance, so a stale
#: digest is worse than the CRLF. ``tests/test_native_soak_remediation.py``
#: re-hashes every name in ``scratch/native_stability/raw/SHA256SUMS.txt``, so
#: those four are the sharpest case: a conversion there is a red test.
PINNED_CRLF_EVIDENCE = {
    "scratch/lacos_atomic_updates/evidence/fixture_gate_stdout.txt":
        "scratch/lacos_atomic_updates/SHA256SUMS.txt",
    "scratch/native_a11y/native_a11y_verification.json":
        "docs/NATIVE_ACCESSIBILITY.md",
    "scratch/native_build_baseline/HOST_COMMANDS.json":
        "scratch/native_build_baseline/SHA256SUMS",
    "scratch/native_build_baseline/SMOKE_RESULT.json":
        "scratch/native_build_baseline/SHA256SUMS",
    "scratch/native_display/blocker_vbox_guestprops.txt":
        "scratch/native_display/SHA256SUMS.txt",
    "scratch/native_display/blocker_vbox_runningvms.txt":
        "scratch/native_display/SHA256SUMS.txt",
    "scratch/native_display/probe_result.json":
        "scratch/native_display/SHA256SUMS.txt",
    "scratch/native_display/probe_result_RED_base.json":
        "scratch/native_display/SHA256SUMS.txt",
    "scratch/native_dock_geometry/measurements/geometry.json":
        "scratch/native_dock_geometry/SHA256SUMS",
    "scratch/native_launcher/plasma_launch_evidence.json":
        "scratch/native_launcher/SHA256SUMS.sha256",
    "scratch/native_launcher/synthetic_verify_report.json":
        "scratch/native_launcher/SHA256SUMS.sha256",
    "scratch/native_multimonitor/fixtures.json":
        "scratch/native_multimonitor/SHA256SUMS.txt",
    "scratch/native_notifications/evidence/m3_evidence.json":
        "scratch/native_notifications/evidence/SHA256SUMS.txt",
    "scratch/native_perf/raw/canopy_idle.json":
        "scratch/native_perf/SHA256SUMS.txt",
    "scratch/native_perf/raw/stock_idle.json":
        "scratch/native_perf/SHA256SUMS.txt",
    "scratch/native_quick_controls/evidence/runtime_verdicts.json":
        "scratch/native_quick_controls/evidence/SHA256SUMS",
    "scratch/native_stability/raw/pilot.json":
        "scratch/native_stability/raw/SHA256SUMS.txt",
    "scratch/native_stability/raw/pilot2.json":
        "scratch/native_stability/raw/SHA256SUMS.txt",
    "scratch/native_stability/raw/report_stdout.txt":
        "scratch/native_stability/raw/SHA256SUMS.txt",
    "scratch/native_stability/raw/soak.json":
        "scratch/native_stability/raw/SHA256SUMS.txt",
    "scratch/native_stability/raw/soak_remediated.json":
        "scratch/native_stability/raw/SOAK_REMEDIATED_SHA256SUMS.txt",
    "scratch/native_suspend/evidence/after_observe.txt":
        "scratch/native_suspend/evidence/SHA256SUMS.txt",
    "scratch/native_suspend/evidence/before_observe.txt":
        "scratch/native_suspend/evidence/SHA256SUMS.txt",
    "scratch/native_suspend/evidence/runtime_verdicts.json":
        "scratch/native_suspend/evidence/SHA256SUMS.txt",
    "scratch/native_tasks_model/evidence/runtime_report.json":
        "scratch/native_tasks_model/evidence/SHA256SUMS",
    "scratch/pr749_incident/vm/vbox_correlation.txt":
        "scratch/native_stability/raw/soak_remediated.json",
}

#: Text kinds present in the tree with no eol=lf rule, audited at this branch
#: point. .yaml and .cfg are absent, not unruled. A new unruled kind (or a
#: withdrawn rule) fails the real-tree test below until this set is reviewed.
EXPECTED_UNRULED_KINDS = frozenset({
    ".py", ".qml", ".cpp", ".h", ".md", ".yml", ".json", ".rs", ".toml", ".txt",
})

#: Kind that must always have a rule: a script with CRLF is unrunnable.
REQUIRED_RULE_KIND = ".sh"
REQUIRED_RULE = "*.sh text eol=lf"


class ContractError(RuntimeError):
    """The contract could not be evaluated; fail closed, never skip."""


def _git(root, *args, stdin=None):
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        input=stdin,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ContractError(
            "git " + " ".join(args) + " failed: "
            + proc.stderr.decode("utf-8", "replace").strip()
        )
    return proc.stdout


def tracked_paths(root):
    """Every tracked path, exactly as git spells it (posix separators)."""
    out = _git(root, "ls-files", "-z")
    return tuple(p.decode("utf-8") for p in out.split(b"\0") if p)


def read_index_blobs(root, paths):
    """The bytes of each path's index blob -- what a commit would carry."""
    for path in paths:
        if "\n" in path or ":" in path:
            raise ContractError(f"unsupported tracked path: {path!r}")
    if not paths:
        return {}
    stdin = "".join(f":{p}\n" for p in paths).encode("utf-8")
    out = _git(root, "cat-file", "--batch", stdin=stdin)
    blobs, pos = {}, 0
    for path in paths:
        end = out.index(b"\n", pos)
        header = out[pos:end].decode("utf-8", "replace").split()
        pos = end + 1
        if header[-1] == "missing":
            raise ContractError(
                f"{path}: tracked but its index blob is missing "
                "(is the file staged and not committed?)"
            )
        if len(header) == 3 and header[1] == "blob" and header[2].isdigit():
            size = int(header[2])
            blobs[path] = out[pos:pos + size]
            pos += size + 1
        else:
            raise ContractError(f"{path}: index object is not a blob: {header}")
    return blobs


def suffix_of(path):
    return posixpath.splitext(posixpath.basename(path))[1].lower()


@dataclass(frozen=True)
class Violation:
    path: str
    kind: str
    crlf: int
    bare_cr: int

    def describe(self):
        parts = []
        if self.crlf:
            parts.append(f"{self.crlf} CRLF line ending{'' if self.crlf == 1 else 's'}")
        if self.bare_cr:
            parts.append(f"{self.bare_cr} bare CR")
        return f"{self.path} ({self.kind}): " + " and ".join(parts)


@dataclass(frozen=True)
class Scan:
    tracked: tuple
    text_by_kind: dict
    skipped_by_kind: dict
    violations: tuple
    bom: tuple

    @property
    def text_total(self):
        return sum(self.text_by_kind.values())


def scan(root, kinds=TEXT_KINDS, binary_kinds=BINARY_KINDS):
    """Classify tracked files by suffix and read the text kinds as bytes."""
    paths = tracked_paths(root)
    text, skipped, violations, bom = Counter(), Counter(), [], []
    readable = [p for p in paths if suffix_of(p) in kinds and suffix_of(p) not in binary_kinds]
    blobs = read_index_blobs(root, readable)
    for path in paths:
        kind = suffix_of(path)
        if kind not in kinds or kind in binary_kinds:
            skipped[kind or "<no suffix>"] += 1
            continue
        text[kind] += 1
        data = blobs[path]
        if data.startswith(UTF8_BOM):
            bom.append(path)
        crlf = data.count(b"\r\n")
        bare_cr = data.count(b"\r") - crlf
        if crlf or bare_cr:
            violations.append(Violation(path, kind, crlf, bare_cr))
    return Scan(paths, dict(text), dict(skipped), tuple(violations), tuple(bom))


def parse_gitattributes(text):
    """Minimal .gitattributes reader: (pattern, {attribute: value|True})."""
    rules = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        attributes = {}
        for field in fields[1:]:
            if "=" in field:
                name, value = field.split("=", 1)
                attributes[name] = value.strip().lower()
            else:
                attributes[field] = True
        rules.append((fields[0], attributes))
    return rules


def lf_kinds(rules, kinds=TEXT_KINDS):
    """Text kinds an eol=lf rule covers."""
    covered = set()
    for pattern, attributes in rules:
        if attributes.get("eol") != "lf":
            continue
        if pattern == "*":
            covered.update(kinds)
        elif pattern.startswith("*.") and "/" not in pattern:
            covered.add(pattern[1:].lower())
    return covered


def attribute_errors(root, kinds=TEXT_KINDS):
    """(errors, covered kinds) for the tree's .gitattributes declaration."""
    path = Path(root) / ".gitattributes"
    if not path.is_file():
        return ([" .gitattributes is missing: no line-ending rule is declared".strip()], set())
    covered = lf_kinds(parse_gitattributes(path.read_text(encoding="utf-8")), kinds)
    errors = []
    if REQUIRED_RULE_KIND not in covered:
        errors.append(
            f".gitattributes must declare `{REQUIRED_RULE}`: a shell script "
            "with CRLF cannot run under GNU bash"
        )
    return errors, covered


def audit(result, covered, allowlist=ALLOWLIST, ledger=None):
    """(errors, notes) for a scan against the declared rules and the ledger."""
    ledger = LEGACY_CRLF_DEBT if ledger is None else ledger
    errors, notes = [], []
    tracked = set(result.tracked)
    reasons = {}
    for path, reason in allowlist:
        reasons[path] = reason
        if path not in tracked:
            errors.append(f"allowlisted file is missing from the tree: {path} ({reason})")

    for violation in result.violations:
        if violation.kind in covered:
            errors.append(
                f"{violation.describe()}: kind {violation.kind} declares eol=lf, "
                "so LF is mandatory"
            )
        elif violation.path in reasons:
            notes.append(f"allowed CRLF: {violation.describe()} -- {reasons[violation.path]}")
        elif violation.bare_cr:
            errors.append(f"{violation.describe()}: a bare CR is never a line ending in text")
        elif violation.path in ledger:
            pinned = ledger[violation.path]
            if violation.crlf > pinned:
                errors.append(
                    f"{violation.describe()}: pinned legacy debt is {pinned} line(s); "
                    "a CRLF file may only shrink"
                )
            else:
                notes.append(f"legacy CRLF debt: {violation.describe()} (pinned {pinned})")
        else:
            errors.append(
                f"{violation.describe()}: new CRLF in {violation.kind}; commit it with LF only"
            )

    seen = {v.path for v in result.violations}
    for path in sorted(set(ledger) - seen):
        notes.append(f"prunable debt entry: {path} is now LF; delete it from LEGACY_CRLF_DEBT")
    return errors, notes


class GitFixture:
    """A throwaway repository whose index holds the fixture bytes."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="canopy-eol-"))
        _git(self.root, "init", "-q")
        # This host's global config has core.autocrlf=true (MSYS), which would
        # normalise a CRLF fixture to LF at `git add` and make every negative
        # fixture silently pass. The repo under test sets it false; pin the
        # fixture repo the same way so the bytes written are the bytes staged.
        _git(self.root, "config", "core.autocrlf", "false")

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def stage(self, *paths):
        _git(self.root, "add", "-A", "--", *(paths or (".",)))
        return self

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FixtureContractTests(unittest.TestCase):
    """The contract proves itself on temporary git fixtures."""

    def test_clean_tree_passes_and_counts_by_kind(self):
        with GitFixture() as repo:
            repo.write("module.py", "print('ok')\n")
            repo.write("deploy.sh", "#!/usr/bin/env bash\necho ok\n")
            repo.write("README.md", "# Title\n")
            repo.write("icon.png", b"\x89PNG\r\n\x1a\n")
            repo.write("build.log", "noise\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            errors, covered = attribute_errors(repo.root)
            gate_errors, notes = audit(result, covered, allowlist=(), ledger={})

        self.assertEqual(result.tracked.__len__(), 6)
        self.assertEqual(result.text_by_kind, {".py": 1, ".sh": 1, ".md": 1})
        self.assertEqual(result.skipped_by_kind, {".png": 1, ".log": 1, "<no suffix>": 1})
        self.assertEqual(result.violations, ())
        self.assertEqual(result.bom, ())
        self.assertEqual(errors, [])
        self.assertIn(".sh", covered)
        self.assertEqual(gate_errors, [])
        self.assertEqual(notes, [])

    def test_crlf_script_fails_naming_file_and_line_count(self):
        with GitFixture() as repo:
            # The script is staged BEFORE the rule exists: `*.sh text eol=lf`
            # normalises at add time, so a CRLF blob can only predate the
            # rule, be written by a tool that bypasses filters, or come from a
            # host ignoring it. That blob is exactly what the gate must catch.
            repo.write("deploy.sh", "#!/usr/bin/env bash\r\necho one\r\necho two\r\necho three\n")
            repo.stage()
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage(".gitattributes")
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(result, covered, allowlist=(), ledger={})

        self.assertEqual(len(result.violations), 1)
        violation = result.violations[0]
        self.assertEqual(violation.path, "deploy.sh")
        self.assertEqual(violation.crlf, 3)
        self.assertEqual(len(gate_errors), 1)
        self.assertIn("deploy.sh", gate_errors[0])
        self.assertIn("3 CRLF line endings", gate_errors[0])
        self.assertIn("eol=lf", gate_errors[0])

    def test_crlf_outside_a_rule_is_a_new_violation(self):
        with GitFixture() as repo:
            repo.write("module.py", "x = 1\r\ny = 2\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(result, covered, allowlist=(), ledger={})

        self.assertEqual(len(gate_errors), 1)
        self.assertIn("module.py", gate_errors[0])
        self.assertIn("new CRLF in .py", gate_errors[0])
        self.assertEqual(result.violations[0].crlf, 2)

    def test_bom_is_reported_and_does_not_fail(self):
        with GitFixture() as repo:
            repo.write("bom_module.py", UTF8_BOM + b"value = 1\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(result, covered, allowlist=(), ledger={})

        self.assertEqual(result.bom, ("bom_module.py",))
        self.assertEqual(result.violations, ())
        self.assertEqual(gate_errors, [])

    def test_bom_does_not_mask_crlf(self):
        with GitFixture() as repo:
            repo.write("bom_module.py", UTF8_BOM + b"value = 1\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(result, covered, allowlist=(), ledger={})

        self.assertEqual(result.bom, ("bom_module.py",))
        self.assertEqual(len(gate_errors), 1)
        self.assertIn("bom_module.py", gate_errors[0])

    def test_binary_suffix_is_skipped_not_read(self):
        with GitFixture() as repo:
            repo.write("shot.png", b"\x89PNG\r\n\x1a\n\r\n\r\n")
            repo.write("pack.kpackage", b"\r\n")
            repo.write("module.py", "x = 1\n")
            repo.stage()
            result = scan(repo.root)

        self.assertEqual(result.violations, ())
        self.assertEqual(result.text_by_kind, {".py": 1})
        self.assertEqual(result.skipped_by_kind, {".png": 1, ".kpackage": 1})

    def test_allowlisted_crlf_fixture_is_tolerated(self):
        with GitFixture() as repo:
            repo.write("tests/fixtures/windows/notes.txt", "one\r\ntwo\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, notes = audit(
                result,
                covered,
                allowlist=(("tests/fixtures/windows/notes.txt", "Windows Notepad fixture"),),
                ledger={},
            )

        self.assertEqual(gate_errors, [])
        self.assertEqual(len(notes), 1)
        self.assertIn("allowed CRLF", notes[0])
        self.assertIn("Windows Notepad fixture", notes[0])

    def test_missing_allowlist_entry_fails(self):
        with GitFixture() as repo:
            repo.write("tests/fixtures/windows/notes.txt", "one\r\ntwo\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(
                result,
                covered,
                allowlist=(("tests/fixtures/windows/gone.txt", "Windows CRLF fixture"),),
                ledger={},
            )

        messages = " | ".join(gate_errors)
        self.assertIn("allowlisted file is missing from the tree", messages)
        self.assertIn("gone.txt", messages)
        self.assertIn("new CRLF in .txt", messages)

    def test_allowlist_cannot_exempt_a_declared_kind(self):
        with GitFixture() as repo:
            repo.write("deploy.sh", "#!/usr/bin/env bash\r\n")
            repo.stage()
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage(".gitattributes")
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(
                result, covered, allowlist=(("deploy.sh", "pretend fixture"),), ledger={}
            )

        self.assertEqual(len(gate_errors), 1)
        self.assertIn("eol=lf", gate_errors[0])

    def test_missing_gitattributes_fails(self):
        with GitFixture() as repo:
            repo.write("module.py", "x = 1\n")
            repo.stage()
            errors, covered = attribute_errors(repo.root)

        self.assertEqual(len(errors), 1)
        self.assertIn(".gitattributes is missing", errors[0])
        self.assertEqual(covered, set())

    def test_gitattributes_must_declare_the_sh_rule(self):
        for body in ("*.py text eol=lf\n", "*.sh text eol=crlf\n", "*.sh text\n"):
            with self.subTest(body=body):
                with GitFixture() as repo:
                    repo.write("module.py", "x = 1\n")
                    repo.write(".gitattributes", body)
                    repo.stage()
                    errors, covered = attribute_errors(repo.root)
                self.assertEqual(len(errors), 1)
                self.assertIn(REQUIRED_RULE, errors[0])
                self.assertNotIn(".sh", covered)

    def test_crlf_rule_is_read_and_unruled_kinds_reported(self):
        with GitFixture() as repo:
            repo.write("a.py", "x = 1\n")
            repo.write("b.md", "# b\n")
            repo.write("c.json", "{}\n")
            repo.write("d.sh", "#!/usr/bin/env bash\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            errors, covered = attribute_errors(repo.root)

        self.assertEqual(errors, [])
        self.assertEqual(covered, {".sh"})
        self.assertEqual(sorted(set(result.text_by_kind) - covered), [".json", ".md", ".py"])

    def test_ledger_pins_debt_and_fails_growth(self):
        with GitFixture() as repo:
            repo.write("legacy.py", "a = 1\r\nb = 2\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            pinned_errors, pinned_notes = audit(
                result, covered, allowlist=(), ledger={"legacy.py": 2}
            )
            grown_errors, _ = audit(result, covered, allowlist=(), ledger={"legacy.py": 1})

        self.assertEqual(pinned_errors, [])
        self.assertEqual(len(pinned_notes), 1)
        self.assertIn("legacy CRLF debt", pinned_notes[0])
        self.assertEqual(len(grown_errors), 1)
        self.assertIn("pinned legacy debt is 1", grown_errors[0])

    def test_improved_ledger_entry_is_prunable_not_a_failure(self):
        with GitFixture() as repo:
            repo.write("legacy.py", "a = 1\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, notes = audit(result, covered, allowlist=(), ledger={"legacy.py": 2})

        self.assertEqual(gate_errors, [])
        self.assertEqual(len(notes), 1)
        self.assertIn("prunable debt entry", notes[0])

    def test_bare_cr_is_a_violation(self):
        with GitFixture() as repo:
            repo.write("module.py", "a = 1\rb = 2\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            result = scan(repo.root)
            _, covered = attribute_errors(repo.root)
            gate_errors, _ = audit(
                result, covered, allowlist=(), ledger={"module.py": 1}
            )

        self.assertEqual(result.violations[0].bare_cr, 1)
        self.assertEqual(result.violations[0].crlf, 0)
        self.assertEqual(len(gate_errors), 1)
        self.assertIn("bare CR", gate_errors[0])

    def test_committed_bytes_are_read_not_the_worktree(self):
        # A developer normalises the file on disk and forgets to re-stage: the
        # index still carries CRLF, so the gate must stay red.
        with GitFixture() as repo:
            path = repo.write("module.py", "a = 1\r\nb = 2\r\n")
            repo.write(".gitattributes", REQUIRED_RULE + "\n")
            repo.stage()
            path.write_bytes(b"a = 1\nb = 2\n")
            result = scan(repo.root)

        self.assertEqual(len(result.violations), 1)
        self.assertEqual(result.violations[0].crlf, 2)


class RealTreeContractTests(unittest.TestCase):
    """The audited tree: counts, declarations, coverage gaps and the gate."""

    @classmethod
    def setUpClass(cls):
        cls.result = scan(ROOT)
        cls.attribute_errors, cls.covered = attribute_errors(ROOT)

    def test_every_tracked_file_is_classified(self):
        result = self.result
        self.assertEqual(len(result.tracked), len(set(result.tracked)))
        self.assertEqual(result.text_total + sum(result.skipped_by_kind.values()), len(result.tracked))
        self.assertGreater(result.text_total, 1000)
        for kind in (".py", ".sh", ".md", ".json", ".txt", ".qml", ".cpp", ".h", ".rs", ".yml", ".toml"):
            self.assertGreater(result.text_by_kind.get(kind, 0), 0, kind)
        print("\nline-ending scan: %d tracked, %d text, skipped %s" % (
            len(result.tracked), result.text_total, dict(sorted(result.skipped_by_kind.items()))))
        print("text files by kind: %s" % dict(sorted(result.text_by_kind.items())))

    def test_real_gitattributes_declares_the_sh_rule(self):
        self.assertEqual(self.attribute_errors, [])
        self.assertIn(".sh", self.covered)
        self.assertTrue((ROOT / ".gitattributes").is_file())
        self.assertIn(REQUIRED_RULE, (ROOT / ".gitattributes").read_text(encoding="utf-8"))

    def test_real_unruled_kinds_are_reported(self):
        gaps = frozenset(set(self.result.text_by_kind) - self.covered)
        self.assertNotIn(".sh", gaps)
        print("\ntext kinds with no eol=lf rule: %s" % sorted(gaps))
        self.assertEqual(
            gaps,
            EXPECTED_UNRULED_KINDS,
            "A text kind's eol coverage changed. Add the rule to .gitattributes "
            "and shrink EXPECTED_UNRULED_KINDS, or extend it because a new "
            "unruled kind appeared.",
        )

    def test_real_tree_has_no_new_crlf(self):
        gate_errors, notes = audit(self.result, self.covered)
        for note in notes:
            if note.startswith("prunable"):
                print("\n" + note)
        if gate_errors:
            print("\nCRLF files in the real tree:\n  " + "\n  ".join(
                sorted(v.describe() for v in self.result.violations)))
        self.assertEqual(
            gate_errors, [],
            "Committed CRLF text files. Fix the file or, for pre-gate debt, "
            "lower its LEGACY_CRLF_DEBT row: " + " | ".join(gate_errors),
        )

    def test_real_tree_scripts_are_lf(self):
        scripts = [v for v in self.result.violations if v.kind == ".sh"]
        self.assertEqual(scripts, [])
        self.assertGreater(self.result.text_by_kind.get(".sh", 0), 0)

    def test_real_allowlist_entries_exist(self):
        for path, reason in ALLOWLIST:
            self.assertTrue(reason.strip(), path)
            self.assertIn(path, set(self.result.tracked))

    def test_real_bom_inventory_is_reported(self):
        print("\nUTF-8 BOM files (reported, not failed): %s" % list(self.result.bom))
        for path in self.result.bom:
            data = read_index_blobs(ROOT, [path])[path]
            self.assertTrue(data.startswith(UTF8_BOM))
            self.assertNotIn(b"\r\n", data, path)

    def test_converted_files_are_byte_identical_modulo_crlf(self):
        """Re-prove every conversion: only the CRs in front of LF went away."""
        for path, (crlf_lines, before) in CONVERTED_FROM_CRLF.items():
            with self.subTest(path=path):
                blob = read_index_blobs(ROOT, [path])[path]
                self.assertNotIn(b"\r", blob, f"{path}: a CR survived the conversion")
                self.assertEqual(blob.count(b"\n"), crlf_lines,
                                 f"{path}: the line count changed")
                recovered = blob.replace(b"\n", b"\r\n")
                self.assertEqual(
                    hashlib.sha256(recovered).hexdigest(), before,
                    f"{path}: re-inserting CR does not reproduce the pre-conversion "
                    "bytes, so the commit changed more than the line endings")
                self.assertEqual(len(recovered) - len(blob), crlf_lines,
                                 f"{path}: the byte delta is not one CR per line")

    def test_converted_files_are_retired_from_the_ledger(self):
        violations = {v.path for v in self.result.violations}
        for path, (crlf_lines, _) in CONVERTED_FROM_CRLF.items():
            with self.subTest(path=path):
                self.assertGreater(crlf_lines, 0)
                self.assertIn(suffix_of(path), TEXT_KINDS)
                self.assertNotIn(path, LEGACY_CRLF_DEBT)
                self.assertNotIn(path, violations)

    def test_converted_files_are_not_pinned_elsewhere(self):
        """Nothing else in the tree records their CRLF bytes or wants CRLF."""
        text = {p: b for p, b in read_index_blobs(
            ROOT, [p for p in self.result.tracked if suffix_of(p) in TEXT_KINDS]
        ).items()}
        for path, (_, before) in CONVERTED_FROM_CRLF.items():
            with self.subTest(path=path):
                references = [
                    p for p, blob in text.items()
                    if path.encode() in blob
                    and p not in (path, "tests/test_c100_line_endings.py")
                ]
                self.assertEqual(
                    [p for p in references if before.encode() in text[p]], [],
                    f"{path}: a tracked file pins the pre-conversion bytes; update "
                    "the pin before converting")
                offenders = [
                    f"{p}: {line.strip()}"
                    for p in references
                    for line in text[p].decode("utf-8", "replace").splitlines()
                    if path in line and re.search(r"crlf|\\r\\n", line, re.IGNORECASE)
                ]
                self.assertEqual(
                    offenders, [],
                    f"{path}: another file expects CRLF from it: {offenders}")

    def test_pinned_evidence_rows_still_hold_their_pin(self):
        """A skip reason is a fact about the tree, so it is re-checked."""
        wanted = sorted(set(PINNED_CRLF_EVIDENCE.values()))
        pins = read_index_blobs(ROOT, wanted)
        violations = {v.path for v in self.result.violations}
        hashes = {p: hashlib.sha256(b).hexdigest()
                  for p, b in read_index_blobs(ROOT, list(PINNED_CRLF_EVIDENCE)).items()}
        for path, pin in PINNED_CRLF_EVIDENCE.items():
            with self.subTest(path=path, pin=pin):
                self.assertIn(path, LEGACY_CRLF_DEBT,
                              "a pinned file stays a ledger row, not a conversion")
                self.assertIn(path, violations, f"{path} is already LF; drop the row")
                self.assertNotIn(path, CONVERTED_FROM_CRLF)
                self.assertIn(
                    hashes[path], pins[pin].decode("utf-8", "replace"),
                    f"{pin} no longer records the digest of {path}, so the reason "
                    "to leave the CRLF alone is stale")


if __name__ == "__main__":
    unittest.main(verbosity=2)
