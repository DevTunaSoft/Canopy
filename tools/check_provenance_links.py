#!/usr/bin/env python3
"""Dependency-free provenance link and hash gate for the restored records.

Checks the local Markdown links of the in-scope artwork docs, the ZIP digest
shared by the manifest / docs / reconstruction record, all eight master
SHA-256 values and alpha boxes, the explicit ABSENT / NOT_PROVEN labels, and
any scratch evidence that happens to be on disk. Missing scratch evidence is
an advisory (scratch is prunable), never a pass by itself.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("prototype/classic/assets/owner_icons_20261126/manifest.json")
RECORD = Path("docs/normalization_square.json")
PROVENANCE_DOC = Path("docs/VISUAL_REFERENCE_PROVENANCE.md")
OPTIN_DOC = Path("docs/CLASSIC_OWNER_ICONS_OPTIN.md")
REGISTER = Path("prototype/classic/assets/ARTWORK_REGISTER.md")
README = Path("prototype/classic/README.md")
OPTICS_DOC = Path("docs/ICON_OPTICAL_REVIEW.md")
FIVE_DOCK_DOC = Path("docs/CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md")
WALLPAPER_DOC = Path("docs/WALLPAPER_CHANGE_PATH_CONTRACT.md")
LINKED_DOCS = (
    PROVENANCE_DOC, OPTIN_DOC, REGISTER, README, OPTICS_DOC,
    FIVE_DOCK_DOC, WALLPAPER_DOC,
)
LOCAL_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
EXPECTED_NAMES = frozenset(
    {"Browser", "Mail", "Files", "Calendar", "Photos", "Music", "Terminal", "Settings"}
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def check_links(root: Path, errors: list[str], checks: list[str]) -> None:
    root_resolved = root.resolve()
    for relative in LINKED_DOCS:
        path = root / relative
        if not path.is_file():
            errors.append(f"Missing in-scope doc: {relative}")
            continue
        for match in LOCAL_LINK.finditer(_read(path)):
            target = match.group(1).split("#", 1)[0].strip()
            if not target or target.startswith(("https://", "http://", "mailto:", "data:")):
                continue
            candidate = path.parent / target
            try:
                resolved = candidate.resolve()
                exists = candidate.exists() and not candidate.is_symlink()
                in_repo = resolved.is_relative_to(root_resolved)
            except (OSError, RuntimeError, ValueError):
                exists, in_repo = False, False
            if not exists or not in_repo:
                errors.append(f"Broken local link in {relative}: {target}")
    if not any("Broken local link" in item for item in errors):
        checks.append("LOCAL_MARKDOWN_LINKS_PASS")


def _load_json(path: Path, errors: list[str]) -> dict | None:
    try:
        value = json.loads(_read(path))
    except (OSError, ValueError, UnicodeError) as exc:
        errors.append(f"Unreadable JSON {path.as_posix()}: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"Expected JSON object in {path.as_posix()}")
        return None
    return value


def check_all(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    errors: list[str] = []
    checks: list[str] = []
    advisories: list[str] = []

    check_links(root, errors, checks)

    manifest_path = root / MANIFEST
    record_path = root / RECORD
    manifest = _load_json(manifest_path, errors)
    record = _load_json(record_path, errors)
    if manifest is None or record is None:
        return {"ok": False, "errors": errors, "checks": checks, "advisories": advisories}

    # The recorded manifest digest must match the real tracked blob bytes.
    recorded_manifest_sha = record.get("authoritative_master_manifest", {}).get("sha256")
    actual_manifest_sha = sha256_file(manifest_path)
    if recorded_manifest_sha != actual_manifest_sha:
        errors.append(
            "Manifest SHA mismatch: record="
            f"{recorded_manifest_sha} actual={actual_manifest_sha}"
        )
    else:
        checks.append("MANIFEST_SHA256_PASS")

    zip_sha = manifest.get("source_zip_sha256")
    zip_errors_start = len(errors)
    if not isinstance(zip_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", zip_sha):
        errors.append("Manifest source_zip_sha256 is absent or malformed")
    else:
        record_zip = record.get("source_zip", {}).get("sha256")
        provenance_text = _read(root / PROVENANCE_DOC) if (root / PROVENANCE_DOC).is_file() else ""
        optin_text = _read(root / OPTIN_DOC) if (root / OPTIN_DOC).is_file() else ""
        if record_zip != zip_sha:
            errors.append(f"Record ZIP SHA mismatch: {record_zip} != {zip_sha}")
        if zip_sha not in provenance_text:
            errors.append("Restored provenance doc omits the pinned ZIP SHA")
        if zip_sha not in optin_text:
            errors.append("Owner-icons opt-in doc omits the pinned ZIP SHA")
        if len(errors) == zip_errors_start:
            checks.append("SOURCE_ZIP_SHA_CROSSCHECK_PASS")

    label_errors_start = len(errors)
    original = record.get("original_scratch_record", {})
    if original.get("state") != "ABSENT" or original.get("sha256") is not None:
        errors.append("Original scratch record must be labelled ABSENT with sha256=null")
    norm = record.get("normalization", {})
    if norm.get("byte_level_rederivation") != "NOT_PROVEN":
        errors.append("ZIP -> master byte-level re-derivation must be labelled NOT_PROVEN")
    if record.get("status") != "RECONSTRUCTED_NOT_ORIGINAL":
        errors.append("Record must be labelled RECONSTRUCTED_NOT_ORIGINAL")
    if norm.get("canvas") != {"width": 1254, "height": 1254, "offset": 67}:
        errors.append("Normalization canvas pin (1254 square, offset 67) changed")
    if norm.get("resize") != {"width": 1120, "height": 1120}:
        errors.append("Normalization 1120x1120 square pin changed")
    if norm.get("alpha_threshold") != 8:
        errors.append("Normalization alpha threshold pin changed")
    if len(errors) == label_errors_start:
        checks.append("ABSENT_AND_NOT_PROVEN_LABELS_PASS")

    claim_errors_start = len(errors)
    if (root / REGISTER).is_file() and "NOT DESIGN-APPROVED" not in _read(root / REGISTER):
        errors.append("Artwork register lost its NOT DESIGN-APPROVED status")
    provenance_text = _read(root / PROVENANCE_DOC) if (root / PROVENANCE_DOC).is_file() else ""
    if "AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE" not in provenance_text:
        errors.append("Restored provenance doc omits owner visual acceptance gate")
    optin_text = _read(root / OPTIN_DOC) if (root / OPTIN_DOC).is_file() else ""
    if re.search(r"scratch\s+`normalization_square\.json`", optin_text, re.IGNORECASE):
        errors.append("Opt-in doc still cites the absent scratch record as a live path")
    if len(errors) == claim_errors_start:
        checks.append("NO_APPROVAL_OR_ABSENT_PATH_CLAIM_PASS")

    manifest_icons = manifest.get("icons")
    record_icons = record.get("icons")
    if not isinstance(manifest_icons, list) or not isinstance(record_icons, list):
        errors.append("Manifest or record icon list missing")
        return {"ok": False, "errors": errors, "checks": checks, "advisories": advisories}
    manifest_by_name = {item.get("name"): item for item in manifest_icons}
    record_by_name = {item.get("name"): item for item in record_icons}
    if set(manifest_by_name) != EXPECTED_NAMES or set(record_by_name) != EXPECTED_NAMES:
        errors.append("Icon name set must be exactly the eight owner-supplied masters")
    else:
        checks.append("EIGHT_MASTER_NAME_SET_PASS")

    for name in sorted(EXPECTED_NAMES):
        entry = manifest_by_name.get(name)
        rec = record_by_name.get(name)
        if entry is None or rec is None:
            continue
        icon_path = manifest_path.parent / str(entry.get("path", ""))
        if icon_path.is_symlink() or not icon_path.is_file():
            errors.append(f"Master missing or is a symlink: {name}")
            continue
        actual = sha256_file(icon_path)
        if actual != entry.get("sha256"):
            errors.append(f"Master SHA mismatch for {name}: {actual} != {entry.get('sha256')}")
        elif actual != rec.get("master_sha256"):
            errors.append(f"Record SHA mismatch for {name}: {rec.get('master_sha256')} != {actual}")
        elif entry.get("alpha_bbox") != rec.get("alpha_bbox"):
            errors.append(f"Alpha bbox mismatch for {name}")
        else:
            checks.append(f"MASTER_{name.upper()}_PASS")

    for item in record.get("evidence", []):
        path = Path(str(item.get("path", "")))
        expected = item.get("sha256")
        if path.is_file():
            if sha256_file(path) != expected:
                errors.append(f"Scratch evidence hash mismatch: {path}")
            else:
                checks.append(f"EVIDENCE_{item.get('name', path.name).upper()}_PASS")
        else:
            advisories.append(f"SCRATCH_EVIDENCE_NOT_ON_DISK: {path} (sha256 recorded in JSON)")

    return {"ok": not errors, "errors": errors, "checks": checks, "advisories": advisories}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]).resolve() if argv else ROOT
    result = check_all(root)
    for item in result["checks"]:
        print("PASS:", item)
    for item in result["advisories"]:
        print("ADVISORY:", item)
    for item in result["errors"]:
        print("FAIL:", item, file=sys.stderr)
    if result["ok"]:
        print(
            f"PASS: provenance links and hashes ({len(result['checks'])} checks, "
            f"{len(result['advisories'])} scratch advisories)"
        )
        return 0
    print("FAIL: provenance gate", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
