#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 Canopy contributors
"""Dependency-free foundation check for Canopy's FOSS evidence files.

Verifies only source-tree evidence: required files exist, are non-empty, the
verbatim GNU license texts match their published SHA-256 digests, and the
machine-readable SBOM keeps UNKNOWN markers where no license was verified.
It never builds, installs, edits assets, touches a VM or makes a release claim.

Usage:
    python tools/check_foss_evidence.py [--root PATH]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FILES = (
    "LICENSE",
    "LICENSE.GPL-3.0",
    "NOTICE",
    "SBOM.json",
)
LICENSE_SHA256 = {
    "LICENSE": "edaef632cbb643e4e7a221717a6c441a4c1a7c918e6e4d56debc3d8739b233f6",
    "LICENSE.GPL-3.0": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
}
EXPECTED_BASE_COMMIT = "f1186683a0bc35d12870fcf87555841ec031e96b"
EXPECTED_SBOM_SCHEMA = "canopy.foss-sbom/1"
DECLARED_FIRST_PARTY = frozenset({
    "org.kde.plasma.canopyclassic",
    "org.kde.plasma.canopyclassic.nativetasks",
})
UNKNOWN_MARKER = "UNKNOWN"


def validate(root: Path = ROOT) -> list[str]:
    """Return fail-closed problems for *root*; an empty list means PASS."""
    root = Path(root)
    problems: list[str] = []
    contents: dict[str, str] = {}

    for relative in REQUIRED_FILES:
        path = root / relative
        if path.is_symlink():
            problems.append("symlinked required evidence file: " + relative)
            continue
        if not path.is_file():
            problems.append("Missing required evidence file: " + relative)
            continue
        try:
            raw = path.read_bytes()
        except OSError as exc:
            problems.append(
                "Unreadable required evidence file: %s (%s)"
                % (relative, type(exc).__name__)
            )
            continue
        if not raw.strip():
            problems.append("Empty required evidence file: " + relative)
            continue
        expected = LICENSE_SHA256.get(relative)
        if expected is not None:
            actual = hashlib.sha256(raw).hexdigest()
            if actual != expected:
                problems.append(
                    "SHA-256 mismatch for %s: %s != %s"
                    % (relative, actual, expected)
                )
        try:
            contents[relative] = raw.decode("utf-8")
        except UnicodeDecodeError:
            problems.append("Required evidence file is not UTF-8: " + relative)

    notice = contents.get("NOTICE", "")
    if notice:
        if "GPL-2.0-or-later" not in notice:
            problems.append("NOTICE lacks the declared first-party license identifier")
        if UNKNOWN_MARKER not in notice:
            problems.append("NOTICE lacks explicit UNKNOWN markers")
        if "SHIPPED_ARCHIVE" not in notice and "KNOWN GAP" not in notice:
            problems.append("NOTICE lacks the shipped-archive evidence gap")

    sbom_text = contents.get("SBOM.json", "")
    if sbom_text:
        try:
            sbom = json.loads(sbom_text)
        except json.JSONDecodeError as exc:
            problems.append("SBOM.json is not valid JSON: %s" % exc.msg)
            return problems
        if not isinstance(sbom, dict):
            problems.append("SBOM.json must contain an object")
            return problems
        if sbom.get("schema") != EXPECTED_SBOM_SCHEMA:
            problems.append("SBOM.json has an unsupported schema")
        if sbom.get("status") != "DRAFT_EVIDENCE_NOT_RELEASE":
            problems.append("SBOM.json does not carry the draft/no-release status")
        generated = sbom.get("generated_for")
        if not isinstance(generated, dict) or generated.get("base_commit") != EXPECTED_BASE_COMMIT:
            problems.append("SBOM.json is not pinned to the reviewed base commit")

        texts = sbom.get("license_texts")
        if not isinstance(texts, list):
            problems.append("SBOM.json lacks license_texts")
        else:
            recorded = {}
            for entry in texts:
                if not isinstance(entry, dict):
                    problems.append("SBOM.json license_texts member is not an object")
                    continue
                recorded[entry.get("path")] = entry.get("sha256")
            for relative, expected in LICENSE_SHA256.items():
                if recorded.get(relative) != expected:
                    problems.append("SBOM.json license digest mismatch: " + relative)

        components = sbom.get("components")
        if not isinstance(components, list) or not components:
            problems.append("SBOM.json lacks components")
        else:
            for component in components:
                if not isinstance(component, dict):
                    problems.append("SBOM.json component is not an object")
                    continue
                name = component.get("name")
                license_info = component.get("license")
                if not isinstance(license_info, dict):
                    problems.append("SBOM.json component lacks license metadata: %s" % name)
                    continue
                license_id = license_info.get("id")
                status = license_info.get("status")
                if name in DECLARED_FIRST_PARTY:
                    if license_id != "GPL-2.0-or-later":
                        problems.append("first-party license claim changed: %s" % name)
                elif license_id != UNKNOWN_MARKER:
                    problems.append("unverified license asserted as fact: %s / %s" % (name, license_id))
                if license_id == UNKNOWN_MARKER and status != UNKNOWN_MARKER:
                    problems.append("UNKNOWN license lacks an UNKNOWN status: %s" % name)

        gaps = sbom.get("gaps")
        if not isinstance(gaps, list) or not any(
            isinstance(gap, dict)
            and gap.get("id") == "SHIPPED_ARCHIVE_HAS_NO_LICENSE_NOTICE_SBOM"
            for gap in gaps
        ):
            problems.append("SBOM.json lacks the shipped-archive evidence gap")

    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    issues = validate(args.root)
    for issue in issues:
        print("FAIL:", issue, file=sys.stderr)
    if issues:
        return 1
    print("PASS: FOSS evidence files present, license texts verified, UNKNOWN preserved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
