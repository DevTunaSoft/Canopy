#!/usr/bin/env python3
"""Pure, fail-closed helpers for the CUP-01 Plasma/Containment vertical slice.

SYNTHETIC / source-contract scope. This module stages two template files into
a temporary KPackage-shaped directory and checks the staged bytes. It never
installs a package, edits Plasma config, starts plasmashell, launches a VM,
compiles a binary or claims a native session. Stock Plasma remains the shell;
the documented, reversible fallback is ``org.kde.plasma.folder``.

The working panel-launcher applet keeps its own plugin id, templates and CI
shard. This is an additive second package, not a retype of the applet.
"""
from __future__ import annotations

import json
from pathlib import Path

from baseline_common import (
    collect_files,
    is_hex40,
    make_sha256sums,
    parse_sha256sums,
    sha256_file,
)

CONTAINMENT_PACKAGE_ID = "org.kde.plasma.canopycontainment"
CONTAINMENT_ROLE = "DESKTOP_CONTAINMENT_VERTICAL_SLICE"
CONTAINMENT_TEMPLATES = ("containment-metadata.json.template", "containment-main.qml")
PACKAGE_STRUCTURE = "Plasma/Containment"
CONTAINMENT_TYPE = "Desktop"
STOCK_FALLBACK_PLUGIN = "org.kde.plasma.folder"
# Inert consumer contracts. They declare what a later, owner-gated build would
# wire; they do not host wallpaper, applets, a launcher or notifications now.
CONSUMER_CONTRACT_TOKENS = (
    "WALLPAPER_HOST", "APPLET_HOST", "LAUNCHER", "NOTIFICATION_CONSUMER",
)
CONSUMER_SCOPE_TOKENS = ("SOURCE_CONTRACT_ONLY", "NOT_RUN")
NON_CLAIM_TOKENS = (
    "NOT_A_SHELL", "NOT_A_SESSION", "NO_RELEASE", "NO_VISUAL_APPROVAL", "NO_NATIVE_CLAIM",
)

# The QML must instantiate the root type plasmashell requires, keep the
# plasmoid import the historical failure proved necessary, and carry the stock
# fallback and NOT_RUN disclosure in its header.
CONTAINMENT_QML_REQUIRED = (
    "ContainmentItem {",
    "import org.kde.plasma.plasmoid",
    'packageId: "org.kde.plasma.canopycontainment"',
    'fallbackPlugin: "org.kde.plasma.folder"',
    'wallpaperConsumer: "PLASMA_WALLPAPER_HOST;NOT_RUN"',
    'appletHostConsumer: "PLASMA_APPLET_HOST;NOT_RUN"',
    'launcherConsumer: "PANEL_LAUNCHER_APPLET;NOT_RUN"',
    'notificationConsumer: "PLASMA_NOTIFICATION_CONSUMER;NOT_RUN"',
    "must be of type ContainmentItem",
    "NOT_RUN",
    "stock Plasma",
)
# Code (after the header comment) must not reach for a process, a shell, a
# second compositor or a process-table poll. Whole-line comments are stripped
# before this check so the disclosure prose is not mistaken for code.
CONTAINMENT_QML_FORBIDDEN = (
    "/proc/", "ps -e", "pgrep", "pidof", "/bin/sh",
    'engine: "executable"', "connectSource", "QProcess", "ApplicationWindow",
)


class ContainmentSliceError(ValueError):
    """A staged slice failed a fail-closed source-contract check."""


def fallback_config_line(index: int = 1) -> str:
    """The exact stock-Plasma recovery line, as a pure string (no file I/O)."""
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise ContainmentSliceError("containment index must be a positive integer")
    return "[Containments][%d]\nplugin=%s\n" % (index, STOCK_FALLBACK_PLUGIN)


def stage_containment_package(tools: Path, out: Path, *, version: str,
                              source_sha: str, tree_sha: str) -> Path:
    """Stage the minimal containment KPackage into ``out/stage/<plugin id>``.

    Only metadata.json, contents/ui/main.qml and SHA256SUMS are written: this
    is a source-contract slice, not a binary or asset package. A pre-existing
    stage directory is refused rather than silently reused.
    """
    tools, out = Path(tools), Path(out)
    if not is_hex40(source_sha) or not is_hex40(tree_sha):
        raise ContainmentSliceError("source_sha and tree_sha must be 40-hex")
    if not isinstance(version, str) or not version:
        raise ContainmentSliceError("version must be a non-empty string")
    for name in CONTAINMENT_TEMPLATES:
        candidate = tools / "templates" / name
        if not candidate.is_file() or candidate.is_symlink():
            raise ContainmentSliceError("missing or linked containment template: %s" % name)

    stage = out / "stage"
    if stage.exists():
        raise ContainmentSliceError("stage directory already exists: %s" % stage)
    root = stage / CONTAINMENT_PACKAGE_ID
    (root / "contents/ui").mkdir(parents=True)

    text = (tools / "templates/containment-metadata.json.template").read_text(encoding="utf-8")
    for token, value in {
        "@PACKAGE_VERSION@": version,
        "@SOURCE_SHA@": source_sha,
        "@TREE_SHA@": tree_sha,
    }.items():
        text = text.replace(token, value)
    if "@" in text:
        raise ContainmentSliceError("unsubstituted token in containment metadata")
    metadata = json.loads(text)
    (root / "metadata.json").write_text(
        json.dumps(metadata, indent=4, sort_keys=True) + "\n", encoding="utf-8")
    (root / "contents/ui/main.qml").write_text(
        (tools / "templates/containment-main.qml").read_text(encoding="utf-8"),
        encoding="utf-8")
    (root / "SHA256SUMS").write_text(make_sha256sums(root), encoding="utf-8")
    return root


def verify_containment_package(root: Path) -> dict:
    """Fail closed on a staged slice that lost a containment token or bytes.

    The returned verdict is explicitly scoped: a PASS here is a source-contract
    PASS, not a native, visual or release PASS.
    """
    root = Path(root)
    metadata_path = root / "metadata.json"
    qml_path = root / "contents/ui/main.qml"
    sums_path = root / "SHA256SUMS"
    for path in (metadata_path, qml_path, sums_path):
        if path.is_symlink() or not path.is_file():
            raise ContainmentSliceError("missing or linked containment file: %s" % path.name)
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContainmentSliceError("metadata is not JSON: %s" % exc) from exc

    if metadata.get("KPackageStructure") != PACKAGE_STRUCTURE:
        raise ContainmentSliceError("KPackageStructure is not Plasma/Containment")
    if metadata.get("X-Plasma-ContainmentType") != CONTAINMENT_TYPE:
        raise ContainmentSliceError("X-Plasma-ContainmentType is not Desktop")
    if metadata.get("X-Canopy-Role") != CONTAINMENT_ROLE:
        raise ContainmentSliceError("X-Canopy-Role is not the vertical-slice role")
    if STOCK_FALLBACK_PLUGIN not in metadata.get("X-Canopy-Fallback", ""):
        raise ContainmentSliceError("stock-Plasma fallback is not declared")
    missing_claims = [token for token in NON_CLAIM_TOKENS
                      if token not in metadata.get("X-Canopy-Not", "")]
    if missing_claims:
        raise ContainmentSliceError("missing non-claim tokens: %s" % missing_claims)
    missing_consumers = [token for token in CONSUMER_CONTRACT_TOKENS
                         if token not in metadata.get("X-Canopy-Consumer-Contracts", "")]
    if missing_consumers:
        raise ContainmentSliceError("missing consumer contracts: %s" % missing_consumers)
    missing_scope = [token for token in CONSUMER_SCOPE_TOKENS
                     if token not in metadata.get("X-Canopy-Consumer-Scope", "")]
    if missing_scope:
        raise ContainmentSliceError("consumer scope is not source-only / NOT_RUN: %s" % missing_scope)
    if not is_hex40(metadata.get("X-Canopy-Source-Commit")):
        raise ContainmentSliceError("X-Canopy-Source-Commit is not a 40-hex commit")

    qml = qml_path.read_text(encoding="utf-8")
    missing = [token for token in CONTAINMENT_QML_REQUIRED if token not in qml]
    if missing:
        raise ContainmentSliceError("containment QML lost its wiring: %s" % missing)
    _head, marker, code = qml.partition("*/")
    if not marker:
        raise ContainmentSliceError("containment QML has no header comment")
    code = "\n".join(line for line in code.splitlines()
                     if not line.strip().startswith("//"))
    forbidden = [token for token in CONTAINMENT_QML_FORBIDDEN if token in code]
    if forbidden:
        raise ContainmentSliceError("containment QML reaches for process/shell: %s" % forbidden)

    sums = parse_sha256sums(sums_path.read_text(encoding="utf-8"))
    checked = 0
    for relative, path in collect_files(root):
        if relative == "SHA256SUMS":
            continue
        if sums.get(relative) != sha256_file(path):
            raise ContainmentSliceError("SHA256SUMS mismatch: %s" % relative)
        checked += 1
    if checked < 2:
        raise ContainmentSliceError("staged package is missing bytes")

    return {
        "scope": "SYNTHETIC",
        "status": "PASS",
        "native": "NOT_RUN",
        "package_id": CONTAINMENT_PACKAGE_ID,
        "qml_tokens": len(CONTAINMENT_QML_REQUIRED),
        "consumer_contracts": len(CONSUMER_CONTRACT_TOKENS),
        "files_checked": checked,
    }
