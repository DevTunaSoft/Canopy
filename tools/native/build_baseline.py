#!/usr/bin/env python3
"""Build and deterministically package the Canopy Classic native Plasma 6 baseline.

The tool is deliberately narrow: it consumes a source tree whose content is
pinned by SOURCE_ID.json (generated from an exact git commit by this same
tool), proves the checkout is exactly the requested commit (clean, not
shallow, commit object present), compiles the real Classic C++ target with
CMake/Ninja, stages a Plasma user-scope KPackage with byte-for-byte approved
assets, writes an exact SHA-256 manifest and checks that two independent
packagings are byte-identical.

Every manifest carries the source commit and tree, the binary, wallpaper and
icon hashes, the icon-set digest and the tool versions used. The builder
refuses to write a manifest with a missing or null required field, and refuses
to stage when the staged binary's SHA-256 does not appear in the manifest.

``--verify PACKAGE`` proves an existing package (a build output directory, or
the archive with its sibling MANIFEST.json) without rebuilding it: archive
digest, member digests, inner SHA256SUMS, binary, wallpaper, icons and
icon-set digest all have to agree, and any disagreement fails closed with a
named reason such as ``verify:member_sha256_mismatch:<path>``.

Nothing here installs into a desktop, mutates a VM, changes approved artwork,
merges a branch or makes a release/visual-approval claim.

The package it stages is a panel launcher applet, not a desktop containment and
not a shell: plasmashell loads a containment's contents/ui/main.qml as the
containment root and rejects any other type with "The root item of
.../contents/ui/main.qml must be of type ContainmentItem". The generated QML
root is PlasmoidItem, so the package can only ever be a panel applet.

Example (on the Linux reference guest):
    python3 tools/native/build_baseline.py \
        --source /home/canopy/native_build_baseline/source \
        --out /home/canopy/native_build_baseline/out
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from baseline_common import (
    APPROVED_WALLPAPER_SHA256,
    LEGACY_WALLPAPER_SHA256,
    PACKAGE_ID,
    PACKAGE_VERSION,
    WALLPAPER_NAME,
    canonical_sha256,
    check_manifest_pins,
    collect_files,
    is_hex40,
    make_sha256sums,
    parse_sha256sums,
    path_string,
    sha256_bytes,
    sha256_file,
    write_deterministic_tarball,
)

TOOL_FILES = ("baseline_common.py", "build_baseline.py", "smoke_test.py",
              "guest_smoke.sh", "__init__.py")
TEMPLATES = ("metadata.json.template", "main.qml", "install.sh",
             "uninstall.sh", "verify.sh")
# The applet's panel mark. This is an existing Canopy brand asset, not new
# artwork: it is byte-identical to the file Canopy Classic's own QML renders
# (prototype/classic/Main.qml -> qrc:/Canopy/Classic/assets/brand/). The
# package shipped no Canopy mark before, so its panel item had nothing to show.
# The SHA-256 is a content identity, not an artwork approval.
CANOPY_MARK = {
    "source": "prototype/classic/assets/brand/penguin-launcher.svg",
    "staged": "contents/approved/brand/penguin-launcher.svg",
    "sha256": "f18a2123a8ed5b3895deee1595ba471c67780f3b724dd3de722796506fa9c9af",
}
# Tokens the generated applet QML must contain: the packaged binary it starts,
# the in-package mark it paints, and the engine that starts it. A package that
# loses any of these is a placeholder again (the blocker this gate closes).
APPLET_QML_REQUIRED = (
    "../bin/canopy-classic-spike",
    "../approved/brand/penguin-launcher.svg",
    'engine: "executable"',
    # The honest running state: an explicit flag, a visible in-panel state,
    # a second-click no-op, a one-second single-shot readiness tick, and the
    # sentence that admits the applet cannot see processes it did not start.
    "property bool appRunning: false",
    "canopy-launcher: already running; click ignored",
    "interval: 1000",
    "repeat: false",
    "it cannot see processes it did not start",
)
# The QML body must not reach for the process table or poll faster than 1 Hz.
# Only comments may mention /proc; code that reads it is rejected.
APPLET_QML_FORBIDDEN_CODE = ("/proc/", "ps -e", "pgrep", "pidof")
APPLET_TIMER_MIN_INTERVAL_MS = 1000

# FOSS delivery documents are pinned to the exact bytes at the builder tip.
# They are taken from the tool's own worktree: the older pinned source snapshot
# predates these files. SHA-256 values are content identities, not approvals.
LEGAL_FILES = {
    "LICENSE": "edaef632cbb643e4e7a221717a6c441a4c1a7c918e6e4d56debc3d8739b233f6",
    "LICENSE.GPL-3.0": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "NOTICE": "ec55a10075700000bfa77a016c1b5ea013ef8bd21fc452458ff17c826ed21206",
    "SBOM.json": "e84962c02961de9bc986849b3349edb68217457ac621968a5f60684543ae4446",
}

SOURCE_ID_SCHEMA = "canopy.native.source_id/1"
MANIFEST_SCHEMA = "canopy.native.build_manifest/2"
BUILDER_ID = "canopy.native.build_baseline/2"


class SourcePin(NamedTuple):
    """The one place the packaged source commit is named.

    Advancing the package pin is one edit to ``DEFAULT_SOURCE_PIN`` plus an
    entry in the PR/evidence record; every default (--source-sha, the emitted
    manifest's ``source.pin`` block and the pin match field) derives from it.
    """

    commit: str
    chosen_utc: str
    reason: str


# Pin history:
#   ec910d7a7275296ecbc8b5e5c459d356205165d1  baseline cut 2026-11-18; left the
#     packaged applet starting a binary from before the trunk's Plasma work.
# Current pin below: the trunk tip named by the 2026-12-03 advancement task.
DEFAULT_SOURCE_PIN = SourcePin(
    commit="8eb66b2ed2b957116f243ed044b006905658a1c1",
    chosen_utc="2026-12-03",
    reason=(
        "Trunk tip of integration/canopy-plasma6-20261127 at 'Merge PR #864: "
        "the applet becomes a panel launcher' (2026-12-03). The previous "
        "ec910d7a pin predates the Plasma applet work, so the packaged binary "
        "did not match the trunk; this pin is the commit the package's binary "
        "must be built from until the next explicit advance."
    ),
)
DEFAULT_SOURCE_COMMIT = DEFAULT_SOURCE_PIN.commit

# Every manifest must carry these fields with a non-empty value. A build that
# cannot fill one refuses to write a manifest instead of writing nulls.
REQUIRED_MANIFEST_FIELDS = (
    "schema",
    "artifact",
    "verdict",
    "generated_utc",
    "host",
    "source.commit",
    "source.tree",
    "source.file_count",
    "source.source_id_sha256",
    "source.checkout.proof",
    "source.pin.commit",
    "source.pin.chosen_utc",
    "source.pin.reason",
    "binary.path",
    "binary.sha256",
    "binary.origin",
    "approved_assets.wallpaper.path",
    "approved_assets.wallpaper.sha256",
    "approved_assets.icons",
    "approved_assets.iconset_sha256",
    "tool_versions.builder",
    "tool_versions.python",
    "tool_versions.cmake",
    "tool_versions.ninja",
    "tool_versions.git",
    "tool_versions.host_platform",
    "package.archive",
    "package.archive_sha256",
    "package.archive_bytes",
    "package.members",
    "gates",
)

_SHA256_FIELDS = (
    "source.source_id_sha256",
    "binary.sha256",
    "approved_assets.wallpaper.sha256",
    "approved_assets.iconset_sha256",
    "package.archive_sha256",
)
_SHA1_FIELDS = ("source.commit", "source.tree", "source.pin.commit")


class BuildError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(command, *, cwd=None, env=None, timeout=1800):
    started = utc_now()
    completed = subprocess.run(
        [str(part) for part in command], cwd=str(cwd) if cwd else None,
        env=env, capture_output=True, text=True, errors="replace",
        timeout=timeout,
    )
    return {
        "command": [str(part) for part in command],
        "cwd": path_string(cwd) if cwd else None,
        "started_utc": started,
        "rc": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def command_text(command) -> str:
    return " ".join(str(part) if " " not in str(part) else '"%s"' % part
                    for part in command)


def _git(source: Path, *args, timeout=120) -> dict:
    return run(["git", "-C", str(source), *args], timeout=timeout)


def _tool_version(command) -> str:
    try:
        result = run(command, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise BuildError("tool version probe failed: %s (%s)"
                         % (command_text(command), error))
    if result["rc"] != 0:
        raise BuildError("tool version probe failed: %s" % command_text(command))
    lines = (result["stdout"] or result["stderr"]).strip().splitlines()
    if not lines or not lines[0].strip():
        raise BuildError("tool version probe produced no version: %s"
                         % command_text(command))
    return lines[0].strip()


def collect_tool_versions(*, cmake: str = "cmake", ninja: str = "ninja") -> dict:
    """Return the non-empty tool versions recorded in the manifest.

    Probes fail closed: a missing tool is a BuildError, never a null field.
    """
    versions = {
        "builder": BUILDER_ID,
        "python": platform.python_version(),
        "cmake": _tool_version([cmake, "--version"]),
        "ninja": _tool_version([ninja, "--version"]),
        "git": _tool_version(["git", "--version"]),
        "host_platform": platform.platform(),
    }
    missing = sorted(name for name, value in versions.items()
                     if not isinstance(value, str) or not value.strip())
    if missing:
        raise BuildError("tool version probe left empty fields: %s" % missing)
    return versions


def _source_inventory(source: Path) -> dict[str, str]:
    """Per-file SHA-256 of a source tree; VCS metadata and the sidecar excluded."""
    root = Path(source).resolve()
    inventory: dict[str, str] = {}
    for relative, path in collect_files(root):
        parts = relative.split("/")
        if relative == "SOURCE_ID.json" or parts[0] == ".git":
            continue
        inventory[relative] = sha256_file(path)
    return inventory


def write_source_id(source: Path, commit: str, tree: str, destination: Path) -> dict:
    """Write content identity of a source tree; SOURCE_ID.json and .git excluded."""
    source = Path(source).resolve()
    if not (is_hex40(commit) and is_hex40(tree)):
        raise BuildError("source id requires 40-hex commit and tree")
    files = _source_inventory(source)
    payload = {
        "schema": SOURCE_ID_SCHEMA,
        "commit": commit.lower(),
        "tree": tree.lower(),
        "file_count": len(files),
        "files": files,
        "note": "content identity of the pinned source plus the native tooling; not an approval",
    }
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    return payload


def resolve_git_tree(source: Path, commit: str) -> str:
    result = _git(source, "rev-parse", "%s^{tree}" % commit, timeout=60)
    tree = result["stdout"].strip().lower()
    if result["rc"] != 0 or not is_hex40(tree):
        raise BuildError("cannot resolve git tree for commit %s" % commit)
    return tree


def _load_source_id(source: Path) -> dict:
    sidecar_path = Path(source) / "SOURCE_ID.json"
    if not sidecar_path.is_file():
        raise BuildError("missing SOURCE_ID.json; generate it with --emit-source-id")
    try:
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise BuildError("SOURCE_ID.json is not valid JSON: %s" % error)
    if sidecar.get("schema") != SOURCE_ID_SCHEMA:
        raise BuildError("unsupported SOURCE_ID schema")
    return sidecar


def _dirty_entries(status_text: str) -> list[str]:
    """Porcelain status lines minus the tool-generated SOURCE_ID.json."""
    entries = []
    for line in status_text.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip()
        if path == "SOURCE_ID.json" or path.endswith("/SOURCE_ID.json"):
            continue
        entries.append(line.strip())
    return entries


def verify_checkout(source: Path, commit: str, tree_sha: str | None = None) -> dict:
    """Prove the checkout is exactly ``commit`` before anything is staged.

    Refuses: a malformed commit, a SOURCE_ID commit/tree mismatch, content
    drift, a shallow checkout that cannot prove the commit, a commit object
    absent from the checkout, a HEAD or tree that differs, and a dirty tree.
    The tool-generated SOURCE_ID.json is the only untracked file tolerated.
    """
    source = Path(source).resolve()
    if not is_hex40(commit):
        raise BuildError("requested source commit is not a 40-hex git SHA-1: %r" % commit)
    commit = commit.lower()
    sidecar = _load_source_id(source)
    if sidecar.get("commit") != commit:
        raise BuildError("SOURCE_ID commit %r != requested commit %r"
                         % (sidecar.get("commit"), commit))
    sidecar_tree = sidecar.get("tree")
    if not is_hex40(sidecar_tree):
        raise BuildError("SOURCE_ID tree is not a 40-hex SHA-1")
    sidecar_tree = sidecar_tree.lower()
    if tree_sha is not None:
        if not is_hex40(tree_sha) or sidecar_tree != tree_sha.lower():
            raise BuildError("SOURCE_ID tree %s != --tree-sha %s"
                             % (sidecar_tree, tree_sha))

    clean = True
    shallow = False
    head = None
    proof = "source_id_content_hashes"
    if (source / ".git").exists():
        depth = _git(source, "rev-parse", "--is-shallow-repository", timeout=60)
        if depth["rc"] != 0:
            raise BuildError("cannot determine whether the checkout is shallow")
        shallow = depth["stdout"].strip().lower() == "true"
        if shallow:
            raise BuildError("shallow checkout at %s cannot prove commit %s"
                             % (path_string(source), commit))
        present = _git(source, "cat-file", "-e", "%s^{commit}" % commit, timeout=60)
        if present["rc"] != 0:
            raise BuildError("commit %s is not present in the checkout" % commit)
        head_result = _git(source, "rev-parse", "HEAD", timeout=60)
        head = head_result["stdout"].strip().lower()
        if head_result["rc"] != 0 or head != commit:
            raise BuildError("checkout HEAD %s is not the requested commit %s"
                             % (head or "?", commit))
        tree_result = _git(source, "rev-parse", "HEAD^{tree}", timeout=60)
        head_tree = tree_result["stdout"].strip().lower()
        if tree_result["rc"] != 0 or head_tree != sidecar_tree:
            raise BuildError("checkout tree %s != SOURCE_ID tree %s"
                             % (head_tree or "?", sidecar_tree))
        status = _git(source, "status", "--porcelain", "--untracked-files=normal",
                      timeout=300)
        if status["rc"] != 0:
            raise BuildError("cannot read checkout status")
        entries = _dirty_entries(status["stdout"])
        if entries:
            raise BuildError("checkout is dirty (%d entr%s): %s"
                             % (len(entries), "y" if len(entries) == 1 else "ies",
                                entries[:5]))
        clean = True
        proof = "git_head_tree_and_clean_status"

    files = sidecar.get("files")
    if not isinstance(files, dict) or not files:
        raise BuildError("SOURCE_ID files must be a non-empty object")
    actual = _source_inventory(source)
    if actual != files:
        missing = sorted(set(files) - set(actual))
        extra = sorted(set(actual) - set(files))
        changed = sorted(k for k in set(files) & set(actual) if files[k] != actual[k])
        raise BuildError("source content drift: missing=%s extra=%s changed=%s"
                         % (missing[:8], extra[:8], changed[:8]))

    gates = [
        ("source_commit_verified", "PASS", commit),
        ("source_tree_verified", "PASS", sidecar_tree),
        ("checkout_shallow", "PASS", "false"),
        ("checkout_clean", "PASS", "clean" if (source / ".git").exists()
         else "no-git-checkout;content-hashes-only"),
        ("source_files_byte_identical", "PASS", "%d files" % len(actual)),
    ]
    return {
        "commit": commit, "tree": sidecar_tree, "file_count": len(actual),
        "file_count_claimed": sidecar.get("file_count"),
        "proof": proof, "head": head, "clean": clean, "shallow": shallow,
        "gates": gates,
    }


# Backwards-compatible name: older callers expect (sidecar, gates).
def _verify_source(source: Path, source_sha: str, tree_sha: str | None) -> tuple[dict, list]:
    info = verify_checkout(source, source_sha, tree_sha)
    sidecar = _load_source_id(source)
    return sidecar, info["gates"]


def _verify_assets(source: Path) -> tuple[dict, list]:
    approved = source / "prototype/classic/assets/approved"
    manifest_path = approved / "manifest.json"
    if not manifest_path.is_file():
        raise BuildError("missing approved manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    icon_pins = check_manifest_pins(manifest, approved)
    wallpaper = approved / "wallpaper" / WALLPAPER_NAME
    if not wallpaper.is_file():
        raise BuildError("missing approved master wallpaper")
    wallpaper_sha = sha256_file(wallpaper)
    if wallpaper_sha != APPROVED_WALLPAPER_SHA256:
        raise BuildError("approved wallpaper SHA-256 mismatch: %s" % wallpaper_sha)
    legacy = approved / "wallpaper/canopy-wave-preview.png"
    if not legacy.is_file() or sha256_file(legacy) != LEGACY_WALLPAPER_SHA256:
        raise BuildError("legacy wave reference is not byte-identical")
    gates = [
        ("approved_icons_eight_exact", "PASS", "%d icons" % len(icon_pins)),
        ("approved_wallpaper_sha256", "PASS", wallpaper_sha),
        ("legacy_wave_asset_unmodified", "PASS", LEGACY_WALLPAPER_SHA256),
    ]
    return {"manifest": manifest, "icon_pins": icon_pins,
            "wallpaper_sha256": wallpaper_sha}, gates


def iconset_sha256(icon_pins: dict[str, str]) -> str:
    """One digest over the canonical icon path/hash map, so a set is one field."""
    if not isinstance(icon_pins, dict) or not icon_pins:
        raise BuildError("icon pins must be a non-empty object")
    lines = []
    for relative in sorted(icon_pins):
        digest = canonical_sha256(icon_pins[relative])
        if digest is None:
            raise BuildError("icon pin for %s is not a SHA-256" % relative)
        lines.append("%s  %s" % (digest, relative))
    return sha256_bytes("\n".join(lines).encode("utf-8"))


def verify_legal_docs(source: Path) -> dict[str, str]:
    """Return pinned digests only if all four FOSS documents are byte-exact."""
    source = Path(source).resolve()
    checked: dict[str, str] = {}
    for name, pin in sorted(LEGAL_FILES.items()):
        candidate = source / name
        if not candidate.is_file() or candidate.is_symlink():
            raise BuildError("missing or linked FOSS document: %s" % name)
        digest = sha256_file(candidate)
        if canonical_sha256(digest) != canonical_sha256(pin):
            raise BuildError("FOSS document byte drift: %s %s != %s"
                             % (name, digest, pin))
        checked[name] = digest
    return checked


def stage_legal_docs(source: Path, root: Path) -> dict[str, str]:
    """Copy the four pinned FOSS documents into the package root, fail closed."""
    checked = verify_legal_docs(source)
    for name in sorted(checked):
        shutil.copyfile(Path(source).resolve() / name, Path(root) / name)
    return checked


def stage_canopy_mark(source: Path, root: Path) -> str:
    """Copy the existing Canopy mark into the package, fail closed on drift."""
    candidate = Path(source).resolve() / CANOPY_MARK["source"]
    if not candidate.is_file() or candidate.is_symlink():
        raise BuildError("missing or linked Canopy mark: %s" % CANOPY_MARK["source"])
    digest = sha256_file(candidate)
    if canonical_sha256(digest) != canonical_sha256(CANOPY_MARK["sha256"]):
        raise BuildError("Canopy mark byte drift: %s != %s"
                         % (digest, CANOPY_MARK["sha256"]))
    target = Path(root) / CANOPY_MARK["staged"]
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(candidate, target)
    return digest


CONTAINMENT_SLICE_ROLE = "DESKTOP_CONTAINMENT_VERTICAL_SLICE"


def containment_type_guard(metadata: dict, *, role: str) -> bool:
    """Guard containment-type metadata by package role.

    The shipped panel-launcher applet keeps its own role and archive bytes: a
    containment type there is still refused. The inert source-contract slice
    declares a Desktop containment type at source scope only. This is a guard
    on metadata, not a stage/install/build action: it stages nothing, installs
    nothing, starts no process and makes no native or visual claim.
    """
    if not isinstance(metadata, dict):
        raise BuildError("containment guard needs a metadata object")
    has_type = "X-Plasma-ContainmentType" in metadata
    if role == CONTAINMENT_SLICE_ROLE:
        if has_type and metadata.get("X-Plasma-ContainmentType") != "Desktop":
            raise BuildError("slice containment type must be Desktop")
        return has_type
    if has_type:
        raise BuildError("metadata still claims a containment type")
    return False


def verify_applet_launcher(root: Path) -> int:
    """Fail closed when the staged applet is a placeholder again."""
    qml = (Path(root) / "contents/ui/main.qml").read_text(encoding="utf-8")
    missing = [token for token in APPLET_QML_REQUIRED if token not in qml]
    if missing:
        raise BuildError("applet QML lost its launcher wiring: %s" % missing)
    # Comments may explain why the process table is not read; code must not
    # read it. Only the executable engine's own exit callback may drive state.
    code = qml.split("*/", 1)[-1]
    # Whole-line comments only: a '//' inside a URL or regex string is code.
    code = "\n".join(line for line in code.splitlines()
                     if not line.strip().startswith("//"))
    forbidden = [token for token in APPLET_QML_FORBIDDEN_CODE if token in code]
    if forbidden:
        raise BuildError("applet QML reaches for the process table: %s" % forbidden)
    fast = sorted({int(value) for value in re.findall(r"\binterval\s*:\s*(\d+)", code)
                   if int(value) < APPLET_TIMER_MIN_INTERVAL_MS})
    if fast:
        raise BuildError("applet QML timers poll faster than 1 Hz: %s" % fast)
    metadata = json.loads((Path(root) / "metadata.json").read_text(encoding="utf-8"))
    if metadata.get("X-Canopy-Role") != "PANEL_LAUNCHER_APPLET":
        raise BuildError("metadata does not declare the launcher-applet role")
    containment_type_guard(metadata, role=metadata.get("X-Canopy-Role"))
    if metadata.get("X-Canopy-Running-Signal") != "LAUNCHED_CHILD_EXIT_CALLBACK":
        raise BuildError("metadata does not declare the in-session running signal")
    if "OWN_CHILD_ONLY" not in metadata.get("X-Canopy-Process-Visibility", ""):
        raise BuildError("metadata does not limit running state to the applet's own child")
    if metadata.get("X-Canopy-Running-Poll-Max-Hz") != "1":
        raise BuildError("metadata does not cap running-state polling at 1 Hz")
    return len(APPLET_QML_REQUIRED)


def _stage(source: Path, tools: Path, out: Path, binary: Path,
           binary_sha: str, assets: dict, logs: list) -> Path:
    stage = out / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    root = stage / PACKAGE_ID
    for directory in ("contents/ui", "contents/bin", "contents/approved/icons",
                      "contents/approved/wallpaper"):
        (root / directory).mkdir(parents=True, exist_ok=True)

    approved = source / "prototype/classic/assets/approved"
    commit = assets.get("commit") or DEFAULT_SOURCE_COMMIT
    template_text = (tools / "templates/metadata.json.template").read_text(encoding="utf-8")
    for token, value in {
        "@PACKAGE_VERSION@": PACKAGE_VERSION,
        "@SOURCE_SHA@": commit,
        "@TREE_SHA@": assets["tree_sha"],
        "@BINARY_SHA@": binary_sha,
        "@WALLPAPER_SHA@": assets["wallpaper_sha256"],
    }.items():
        template_text = template_text.replace(token, value)
    metadata = json.loads(template_text)
    (root / "metadata.json").write_text(
        json.dumps(metadata, indent=4, sort_keys=True) + "\n", encoding="utf-8")

    shutil.copyfile(tools / "templates/main.qml", root / "contents/ui/main.qml")
    shutil.copyfile(binary, root / "contents/bin/canopy-classic-spike")
    os.chmod(root / "contents/bin/canopy-classic-spike", 0o755)
    shutil.copyfile(approved / "manifest.json", root / "contents/approved/manifest.json")
    for relative in sorted(assets["icon_pins"]):
        shutil.copyfile(approved / relative, root / "contents/approved" / relative)
    for name in (WALLPAPER_NAME, "canopy-wave-preview.png"):
        shutil.copyfile(approved / "wallpaper" / name,
                        root / "contents/approved/wallpaper" / name)
    stage_canopy_mark(source, root)
    for script in ("install.sh", "uninstall.sh", "verify.sh"):
        target = root / script
        shutil.copyfile(tools / "templates" / script, target)
        os.chmod(target, 0o755)
    stage_legal_docs(Path(__file__).resolve().parents[2], root)
    (root / "SHA256SUMS").write_text(make_sha256sums(root), encoding="utf-8")
    logs.append({"step": "stage", "files": len(collect_files(root))})
    return root


def _lookup(manifest: dict, dotted: str):
    value = manifest
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _null_paths(value, prefix="") -> list[str]:
    found: list[str] = []
    if value is None:
        return [prefix or "<root>"]
    if isinstance(value, dict):
        for key in sorted(value):
            found.extend(_null_paths(value[key],
                                     "%s.%s" % (prefix, key) if prefix else key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_null_paths(item, "%s[%d]" % (prefix, index)))
    return found


def require_manifest_complete(manifest: dict,
                              *, prefix: str = "manifest field missing or empty: ") -> None:
    """Fail closed on a missing/empty required field or an invalid hash shape."""
    if not isinstance(manifest, dict):
        raise BuildError("manifest is not an object")
    missing = [field for field in REQUIRED_MANIFEST_FIELDS
               if _empty(_lookup(manifest, field))]
    if missing:
        raise BuildError(prefix + ",".join(missing))
    nulls = _null_paths(manifest)
    if nulls:
        raise BuildError("%s%s" % (prefix, ",".join(nulls)))
    for field in _SHA256_FIELDS:
        if canonical_sha256(_lookup(manifest, field)) is None:
            raise BuildError("%sinvalid SHA-256 at %s" % (prefix, field))
    for field in _SHA1_FIELDS:
        if not is_hex40(_lookup(manifest, field)):
            raise BuildError("%sinvalid git SHA-1 at %s" % (prefix, field))
    icons = manifest["approved_assets"]["icons"]
    if not isinstance(icons, dict) or not icons:
        raise BuildError("%sapproved_assets.icons must be a non-empty object" % prefix)
    for relative, digest in icons.items():
        if not isinstance(relative, str) or canonical_sha256(digest) is None:
            raise BuildError("%sinvalid icon pin: %r" % (prefix, relative))
    members = manifest["package"]["members"]
    if not isinstance(members, list) or not members:
        raise BuildError("%spackage.members must be a non-empty list" % prefix)
    for item in members:
        if not isinstance(item, dict):
            raise BuildError("%spackage.members entry is not an object" % prefix)
        if not isinstance(item.get("path"), str) or validate_member_path(item["path"]) is None:
            raise BuildError("%sinvalid member path: %r" % (prefix, item.get("path")))
        if canonical_sha256(item.get("sha256")) is None:
            raise BuildError("%sinvalid member SHA-256: %r" % (prefix, item.get("path")))
        if not isinstance(item.get("bytes"), int) or item["bytes"] < 0:
            raise BuildError("%sinvalid member size: %r" % (prefix, item.get("path")))
    versions = manifest["tool_versions"]
    for name, value in versions.items():
        if not isinstance(name, str) or not isinstance(value, str) or not value.strip():
            raise BuildError("%stool_versions.%s is empty" % (prefix, name))


def validate_member_path(relative: str) -> str | None:
    """Canonical relative POSIX path or None for anything unsafe (fail closed)."""
    if not isinstance(relative, str) or not relative or relative.startswith("/"):
        return None
    if "\\" in relative or "\x00" in relative:
        return None
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return relative


def verify_staged_binary(root: Path, manifest: dict) -> str:
    """Refuse when the staged binary's SHA-256 is not what the manifest says."""
    relative = manifest["binary"]["path"]
    if validate_member_path(relative) is None:
        raise BuildError("manifest binary path is not a safe relative path")
    staged = Path(root) / relative
    if not staged.is_file() or staged.is_symlink():
        raise BuildError("staged binary missing: %s" % relative)
    digest = sha256_file(staged)
    if digest != manifest["binary"]["sha256"]:
        raise BuildError("staged binary SHA-256 %s does not appear in the manifest (%s)"
                         % (digest, manifest["binary"]["sha256"]))
    member = {item["path"]: item["sha256"]
              for item in manifest["package"]["members"]}.get(relative)
    if member is None:
        raise BuildError("binary %s does not appear in package.members" % relative)
    if member != digest:
        raise BuildError("package.members binary SHA-256 %s != staged %s"
                         % (member, digest))
    return digest


def build_manifest(*, commit: str, tree: str, file_count: int,
                   source_id_sha256: str, checkout: dict, assets: dict,
                   binary_sha: str, binary_origin: str, archive_name: str,
                   archive_sha: str, archive_bytes: int, rebuild_sha: str,
                   members: list, tool_versions: dict, legal: dict,
                   applet: dict, gates: list, commands: dict,
                   pin: SourcePin = DEFAULT_SOURCE_PIN,
                   generated_utc: str | None = None) -> dict:
    icon_pins = dict(assets["icon_pins"])
    return {
        "schema": MANIFEST_SCHEMA,
        "artifact": "canopy-classic-native-plasma6-development-baseline",
        "verdict": "PASS",
        "scope": "DEVELOPMENT_BASELINE_ONLY;NO_RELEASE;NO_VISUAL_APPROVAL;NO_MERGE",
        "generated_utc": generated_utc or utc_now(),
        "host": platform.platform(),
        "source": {
            "commit": commit.lower(),
            "tree": tree.lower(),
            "file_count": file_count,
            "source_id_sha256": source_id_sha256,
            "checkout": {
                "proof": checkout["proof"],
                "clean": bool(checkout["clean"]),
                "shallow": bool(checkout["shallow"]),
            },
            "pin": {
                "commit": pin.commit,
                "chosen_utc": pin.chosen_utc,
                "reason": pin.reason,
                "matches_default": commit.lower() == pin.commit,
            },
        },
        "approved_assets": {
            "wallpaper": {"path": WALLPAPER_NAME,
                          "sha256": assets["wallpaper_sha256"]},
            "icons": icon_pins,
            "iconset_sha256": iconset_sha256(icon_pins),
        },
        "legal_docs": {
            "source": "builder_worktree",
            "files": legal,
            "note": ("FOSS delivery documents are byte-pinned from the "
                     "builder worktree; the older pinned source snapshot "
                     "predates them. Identity only, not an approval."),
        },
        "binary": {"path": "contents/bin/canopy-classic-spike",
                   "sha256": binary_sha, "origin": binary_origin},
        "applet": applet,
        "tool_versions": dict(tool_versions),
        "package": {
            "id": PACKAGE_ID, "version": PACKAGE_VERSION,
            "structure": "Plasma/Applet", "plasma_api_minimum": "6.0",
            "archive": archive_name, "archive_sha256": archive_sha,
            "archive_bytes": archive_bytes,
            "rebuild_sha256": rebuild_sha,
            "determinism": {"mtime": 0, "uid_gid": 0, "uname_gname": "empty",
                            "tar_format": "GNU", "gzip_mtime": 0,
                            "gzip_filename": "empty", "member_order": "sorted POSIX",
                            "rebuild_byte_identical": True},
            "members": members,
        },
        "gates": gates,
        "commands": commands,
        "note": ("SHA-256 values are content identities; SOURCE commit/tree are "
                 "git SHA-1 identities. A manifest with a missing field is never written."),
    }


def write_manifest(out: Path, manifest: dict) -> Path:
    """Validate completeness, then write. No null field ever reaches disk."""
    require_manifest_complete(manifest)
    destination = Path(out) / "MANIFEST.json"
    destination.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    return destination


def _members_from_sums(root: Path) -> list:
    sums = parse_sha256sums((Path(root) / "SHA256SUMS").read_text(encoding="utf-8"))
    members = [{"path": name, "sha256": sums[name],
                "bytes": (Path(root) / name).stat().st_size}
               for name in sorted(sums)]
    if any(canonical_sha256(item["sha256"]) != item["sha256"]
           for item in members):
        raise BuildError("non-canonical SHA in package SHA256SUMS")
    return members


def package_artifact(*, source: Path, tools: Path, out: Path, binary: Path,
                     binary_sha: str, binary_origin: str, assets: dict,
                     checkout: dict, tool_versions: dict, logs: list,
                     commands: dict) -> dict:
    """Stage, package twice, assemble and write the manifest with proofs."""
    gates = list(checkout["gates"])
    gates.extend(assets.pop("_gates", []))
    root = _stage(source, tools, out, binary, binary_sha, assets, logs)
    legal = verify_legal_docs(root)
    gates.append(("legal_docs_four_exact", "PASS", "%d files" % len(legal)))
    mark_sha = sha256_file(root / CANOPY_MARK["staged"])
    gates.append(("canopy_mark_staged_byte_identical", "PASS", mark_sha))
    wired = verify_applet_launcher(root)
    gates.append(("applet_launcher_wired", "PASS", "%d qml tokens" % wired))
    gates.append(("binary_provenance", "PASS", binary_origin))

    dist = Path(out) / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir(parents=True, exist_ok=True)
    archive_name = "%s-%s.tar.gz" % (PACKAGE_ID, PACKAGE_VERSION)
    archive = dist / archive_name
    archive_sha = write_deterministic_tarball(root, archive)

    second = Path(out) / "rebuild-check" / archive_name
    second_sha = write_deterministic_tarball(root, second)
    if archive_sha != second_sha:
        raise BuildError("package is not byte-identical on rebuild: %s != %s"
                         % (archive_sha, second_sha))
    (Path(out) / "rebuild-check/sha256").write_text(second_sha + "\n", encoding="utf-8")
    gates.append(("package_rebuild_byte_identical", "PASS", archive_sha))

    members = _members_from_sums(root)
    applet = {
        "role": "PANEL_LAUNCHER_APPLET",
        "not": "DESKTOP_CONTAINMENT;NOT_A_SHELL",
        "containment_note": (
            "A Plasma desktop containment's contents/ui/main.qml root "
            "item must be of type ContainmentItem; this package's root "
            "is PlasmoidItem and is only ever installed as a panel applet."
        ),
        "mark": {"path": CANOPY_MARK["staged"], "sha256": mark_sha,
                 "note": ("existing Canopy brand asset copied "
                          "byte-identically; not an artwork approval")},
        "launch_program": "contents/bin/canopy-classic-spike",
        "launch_argv": ["contents/bin/canopy-classic-spike"],
        "launch_mechanism": ("Plasma5Support executable data engine "
                             "(KProcess::setShellCommand)"),
        "running": {
            "signal": "launched_child_exit_callback",
            "visibility": "OWN_CHILD_ONLY;SESSION_LOCAL",
            "poll_max_hz": 1,
            "timer": "single_shot_readiness_tick",
            "note": ("No process-table access. The applet reports Running only "
                     "for a launch it started in this session, and the running "
                     "tooltip says it cannot see processes it did not start."),
        },
    }
    manifest = build_manifest(
        commit=checkout["commit"], tree=checkout["tree"],
        file_count=checkout["file_count"],
        source_id_sha256=sha256_file(Path(source) / "SOURCE_ID.json"),
        checkout=checkout, assets=assets, binary_sha=binary_sha,
        binary_origin=binary_origin, archive_name=archive_name,
        archive_sha=archive_sha, archive_bytes=archive.stat().st_size,
        rebuild_sha=second_sha, members=members,
        tool_versions=tool_versions, legal=legal, applet=applet,
        gates=gates, commands=commands,
    )
    # Prove the staged binary before the manifest exists on disk.
    verify_staged_binary(root, manifest)
    manifest_path = write_manifest(out, manifest)
    out_sums = ["%s  MANIFEST.json" % sha256_file(manifest_path),
                "%s  dist/%s" % (archive_sha, archive_name)]
    for log_name in ("configure.log", "compile.log"):
        log_path = Path(out) / log_name
        if log_path.is_file():
            out_sums.append("%s  %s" % (sha256_file(log_path), log_name))
    (Path(out) / "SHA256SUMS").write_text("\n".join(out_sums) + "\n", encoding="utf-8")
    result = {"verdict": "PASS", "manifest": path_string(manifest_path),
              "archive_sha256": archive_sha, "binary_sha256": binary_sha,
              "wallpaper_sha256": assets["wallpaper_sha256"],
              "iconset_sha256": manifest["approved_assets"]["iconset_sha256"],
              "legal_files": len(legal), "gates": gates}
    (Path(out) / "BUILD_RESULT.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for gate in gates:
        print("GATE|%s|%s|%s" % gate)
    print("BUILD_PASS: archive=%s sha256=%s commit=%s"
          % (archive_name, archive_sha, checkout["commit"]))
    return {"manifest": manifest, "manifest_path": manifest_path,
            "archive": archive, "archive_sha256": archive_sha, "root": root,
            "binary_sha256": binary_sha, "result": result}


def _safe_extract(archive: Path, destination: Path) -> None:
    """Extract only safe regular files/directories; anything else fails closed."""
    destination = Path(destination)
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        for item in members:
            if not item.isfile() and not item.isdir():
                raise BuildError("verify:archive_member_type_unsupported:%s" % item.name)
            if validate_member_path(item.name.rstrip("/")) is None:
                raise BuildError("verify:archive_member_path_invalid:%s" % item.name)
        try:
            bundle.extractall(destination, filter="data")
        except TypeError:  # Python < 3.12
            base = destination.resolve()
            for item in members:
                target = (destination / item.name).resolve()
                if base not in target.parents and target != base:
                    raise BuildError("verify:archive_member_path_invalid:%s" % item.name)
                bundle.extract(item, destination)


def verify_package(package: Path, *, expected_commit: str | None = None,
                   expected_tree: str | None = None) -> dict:
    """Prove an existing package against its manifest; fail closed by name."""
    package = Path(package).resolve()
    checks: list[tuple[str, str, str]] = []

    def fail(reason: str, detail: str = "") -> None:
        raise BuildError("verify:%s%s" % (reason, ":" + detail if detail else ""))

    if package.is_dir():
        manifest_path = package / "MANIFEST.json"
    elif package.is_file():
        # The builder writes dist/<archive> with MANIFEST.json one level up;
        # accept a sibling too so a hand-assembled package still verifies.
        manifest_path = package.parent / "MANIFEST.json"
        if not manifest_path.is_file():
            manifest_path = package.parent.parent / "MANIFEST.json"
    else:
        raise BuildError("verify:package_missing:%s" % path_string(package))
    if not manifest_path.is_file():
        fail("manifest_missing", path_string(manifest_path))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        fail("manifest_unreadable", path_string(manifest_path))
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        fail("manifest_schema",
             repr(manifest.get("schema") if isinstance(manifest, dict) else None))
    try:
        require_manifest_complete(manifest, prefix="")
    except BuildError as error:
        fail("manifest_incomplete", str(error))
    checks.append(("manifest_fields_complete", "PASS",
                   "%d fields" % len(REQUIRED_MANIFEST_FIELDS)))

    commit = manifest["source"]["commit"]
    tree = manifest["source"]["tree"]
    if expected_commit is not None and commit != expected_commit.lower():
        fail("source_commit_mismatch", "%s != %s" % (commit, expected_commit.lower()))
    if expected_tree is not None and tree != expected_tree.lower():
        fail("source_tree_mismatch", "%s != %s" % (tree, expected_tree.lower()))
    checks.append(("source_commit", "PASS", commit))

    archive_rel = manifest["package"]["archive"]
    if validate_member_path(archive_rel) is None or "/" in archive_rel:
        fail("archive_path_invalid", repr(archive_rel))
    if package.is_file():
        archive = package
        if archive.name != archive_rel:
            fail("archive_name_mismatch", archive.name)
    else:
        archive = package / "dist" / archive_rel
        if not archive.is_file():
            archive = package / archive_rel
    if not archive.is_file():
        fail("archive_missing", path_string(archive))
    actual_sha = sha256_file(archive)
    if actual_sha != manifest["package"]["archive_sha256"]:
        fail("archive_sha256_mismatch", "%s != %s"
             % (actual_sha, manifest["package"]["archive_sha256"]))
    actual_bytes = archive.stat().st_size
    if actual_bytes != manifest["package"]["archive_bytes"]:
        fail("archive_bytes_mismatch", "%s != %s"
             % (actual_bytes, manifest["package"]["archive_bytes"]))
    checks.append(("archive_digest", "PASS", actual_sha))

    members = {item["path"]: item for item in manifest["package"]["members"]}
    with tempfile.TemporaryDirectory(prefix="canopy-verify-") as temporary:
        root = Path(temporary) / "root"
        root.mkdir()
        _safe_extract(archive, root)
        actual_files = {relative: path for relative, path in collect_files(root)
                        if relative != "SHA256SUMS"}
        missing = sorted(set(members) - set(actual_files))
        extra = sorted(set(actual_files) - set(members))
        if missing:
            fail("member_missing", missing[0])
        if extra:
            fail("member_extra", extra[0])
        for relative in sorted(members):
            actual = sha256_file(actual_files[relative])
            if actual != members[relative]["sha256"]:
                fail("member_sha256_mismatch", relative)
            if actual_files[relative].stat().st_size != members[relative]["bytes"]:
                fail("member_bytes_mismatch", relative)
        checks.append(("archive_members", "PASS", "%d members" % len(members)))

        try:
            inner = parse_sha256sums((root / "SHA256SUMS").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            fail("sha256sums_unreadable", str(error))
        if inner != {name: item["sha256"] for name, item in members.items()}:
            fail("sha256sums_mismatch")
        checks.append(("inner_sha256sums", "PASS", "%d entries" % len(inner)))

        binary_rel = manifest["binary"]["path"]
        if validate_member_path(binary_rel) is None or binary_rel not in actual_files:
            fail("binary_missing", binary_rel)
        if binary_rel not in members:
            fail("binary_not_in_members", binary_rel)
        binary_sha = sha256_file(actual_files[binary_rel])
        if binary_sha != manifest["binary"]["sha256"]:
            fail("binary_sha256_mismatch", binary_sha)
        if members[binary_rel]["sha256"] != binary_sha:
            fail("binary_not_in_members", binary_rel)
        checks.append(("binary_digest", "PASS", binary_sha))

        wallpaper = manifest["approved_assets"]["wallpaper"]
        wallpaper_rel = "contents/approved/wallpaper/%s" % wallpaper["path"]
        if wallpaper_rel not in actual_files:
            fail("wallpaper_missing", wallpaper_rel)
        wallpaper_sha = sha256_file(actual_files[wallpaper_rel])
        if wallpaper_sha != wallpaper["sha256"]:
            fail("wallpaper_sha256_mismatch", wallpaper_sha)
        checks.append(("wallpaper_digest", "PASS", wallpaper_sha))

        icon_pins = manifest["approved_assets"]["icons"]
        for relative in sorted(icon_pins):
            staged = "contents/approved/%s" % relative
            if validate_member_path(relative) is None or staged not in actual_files:
                fail("icon_missing", relative)
            digest = sha256_file(actual_files[staged])
            if digest != icon_pins[relative]:
                fail("icon_sha256_mismatch", relative)
        if iconset_sha256(icon_pins) != manifest["approved_assets"]["iconset_sha256"]:
            fail("iconset_sha256_mismatch")
        checks.append(("icons", "PASS", "%d icons" % len(icon_pins)))

        mark = manifest["applet"]["mark"]
        mark_rel = mark["path"]
        if validate_member_path(mark_rel) is None or mark_rel not in actual_files:
            fail("mark_missing", mark_rel)
        if sha256_file(actual_files[mark_rel]) != mark["sha256"]:
            fail("mark_sha256_mismatch", mark_rel)
        checks.append(("mark_digest", "PASS", mark["sha256"]))

    return {"verdict": "PASS", "manifest": path_string(manifest_path),
            "archive_sha256": actual_sha, "source_commit": commit,
            "source_tree": tree, "checks": checks}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="native path of the pinned source checkout")
    parser.add_argument("--out", help="native scratch output directory")
    parser.add_argument("--source-sha", default=DEFAULT_SOURCE_COMMIT,
                        help="exact git commit the source checkout must be "
                             "(default: the named DEFAULT_SOURCE_PIN)")
    parser.add_argument("--tree-sha", default=None, help="optional pinned git tree SHA-1")
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--ninja", default="ninja")
    parser.add_argument("--binary", metavar="PATH",
                        help="stage this already-built binary instead of compiling; "
                             "the manifest records origin=prebuilt")
    parser.add_argument("--emit-source-id", metavar="PATH",
                        help="write SOURCE_ID.json for --source and exit")
    parser.add_argument("--verify", metavar="PACKAGE",
                        help="prove an existing package directory or archive; do not build")
    parser.add_argument("--expect-source-commit", default=None,
                        help="with --verify: require this manifest source commit")
    parser.add_argument("--expect-tree", default=None,
                        help="with --verify: require this manifest source tree")
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    verify_mode = args.verify is not None
    try:
        if verify_mode:
            summary = verify_package(Path(args.verify),
                                     expected_commit=args.expect_source_commit,
                                     expected_tree=args.expect_tree)
            for name, status, detail in summary["checks"]:
                print("CHECK|%s|%s|%s" % (name, status, detail))
            print("VERIFY_PASS: commit=%s archive_sha256=%s manifest=%s"
                  % (summary["source_commit"], summary["archive_sha256"],
                     summary["manifest"]))
            return 0

        if not args.source:
            raise BuildError("--source is required")
        source = Path(args.source).resolve()
        if not is_hex40(args.source_sha):
            raise BuildError("--source-sha must be a 40-hex git commit")

        if args.emit_source_id:
            tree = args.tree_sha or resolve_git_tree(source, args.source_sha)
            write_source_id(source, args.source_sha, tree,
                            Path(args.emit_source_id))
            print("SOURCE_ID_EMITTED: %s" % path_string(Path(args.emit_source_id)))
            return 0

        if not args.out:
            raise BuildError("--out is required to build")
        out = Path(args.out).resolve()

        if not source.is_dir() or out == source or source in out.parents or out in source.parents:
            raise BuildError("--out must be a scratch directory outside --source")
        if not (source / "prototype/classic/CMakeLists.txt").is_file():
            raise BuildError("source lacks prototype/classic/CMakeLists.txt")
        tools = Path(__file__).resolve().parent
        for name in TOOL_FILES:
            candidate = tools / name
            if not candidate.is_file() or candidate.is_symlink():
                raise BuildError("missing or linked native tool file: %s" % name)
        for name in TEMPLATES:
            candidate = tools / "templates" / name
            if not candidate.is_file() or candidate.is_symlink():
                raise BuildError("missing or linked native template file: %s" % name)

        # Prove the checkout before anything is compiled, staged or written.
        checkout = verify_checkout(source, args.source_sha, args.tree_sha)
        assets, asset_gates = _verify_assets(source)
        assets["_gates"] = asset_gates
        assets["tree_sha"] = checkout["tree"]
        assets["commit"] = checkout["commit"]
        tool_versions = collect_tool_versions(cmake=args.cmake, ninja=args.ninja)

        out.mkdir(parents=True, exist_ok=True)
        logs: list = []
        build_dir = out / "build"
        if args.binary:
            binary = Path(args.binary).resolve()
            if not binary.is_file() or binary.is_symlink():
                raise BuildError("--binary must be a regular file: %s"
                                 % path_string(binary))
            binary_sha = sha256_file(binary)
            binary_origin = "prebuilt"
            (out / "configure.log").write_text(
                "skipped: --binary %s\n" % path_string(binary), encoding="utf-8")
            (out / "compile.log").write_text(
                "skipped: prebuilt binary %s\n" % path_string(binary), encoding="utf-8")
            commands = {
                "build": "skipped: prebuilt binary",
                "compile": "skipped: prebuilt binary",
                "install": "install.sh <archive> <state-dir>",
                "verify": "verify.sh <state-dir>",
                "uninstall": "uninstall.sh <state-dir>",
            }
        else:
            if build_dir.exists():
                shutil.rmtree(build_dir)
            build_dir.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env["SOURCE_DATE_EPOCH"] = "0"
            configure = run([args.cmake, "-S", source / "prototype/classic",
                             "-B", build_dir, "-G", "Ninja",
                             "-DCMAKE_BUILD_TYPE=Release"], env=env, timeout=600)
            (out / "configure.log").write_text(
                configure["stdout"] + configure["stderr"], encoding="utf-8")
            logs.append(configure)
            if configure["rc"] != 0:
                raise BuildError("cmake configure failed; see configure.log")
            compile_step = run([args.ninja, "-C", build_dir], env=env, timeout=1500)
            (out / "compile.log").write_text(
                compile_step["stdout"] + compile_step["stderr"], encoding="utf-8")
            logs.append(compile_step)
            if compile_step["rc"] != 0:
                raise BuildError("ninja compile failed; see compile.log")
            binary = build_dir / "canopy-classic-spike"
            if not binary.is_file() or binary.is_symlink():
                raise BuildError("compiled binary missing or linked")
            binary_sha = sha256_file(binary)
            binary_origin = "compiled"
            commands = {
                "build": command_text([args.cmake, "-S", source / "prototype/classic",
                                       "-B", build_dir, "-G", "Ninja"]),
                "compile": command_text([args.ninja, "-C", build_dir]),
                "install": "install.sh <archive> <state-dir>",
                "verify": "verify.sh <state-dir>",
                "uninstall": "uninstall.sh <state-dir>",
            }

        package_artifact(source=source, tools=tools, out=out, binary=binary,
                         binary_sha=binary_sha, binary_origin=binary_origin,
                         assets=assets, checkout=checkout,
                         tool_versions=tool_versions, logs=logs, commands=commands)
        return 0
    except (BuildError, ValueError, OSError, json.JSONDecodeError,
            subprocess.SubprocessError) as error:
        print("%s: %s" % ("VERIFY_FAIL" if verify_mode else "BUILD_FAIL", error),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
