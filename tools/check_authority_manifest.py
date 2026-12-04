#!/usr/bin/env python3
"""Verify the in-repo Rev3 directive copy against docs/authority/MANIFEST.sha256.

Stdlib only. Exit 0 when every manifest entry matches; exit 1 on mismatch,
missing file or malformed manifest. This proves the copy was not edited.
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path

MANIFEST = Path("docs/authority/MANIFEST.sha256")
ENTRY = re.compile(r"^([0-9a-f]{64})\s+\*?(\S.*)$")
REQUIRED_META = ("source:", "copied:")


def digest(path):
    """SHA-256 of a small authority document (directive is 69 KB)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(path):
    entries, meta, errors = [], [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            meta.append(line.lower())
            continue
        match = ENTRY.match(line)
        if match:
            entries.append((match.group(1), match.group(2).strip()))
        else:
            errors.append(f"malformed manifest line: {raw!r}")
    for key in REQUIRED_META:
        if not any(key in item for item in meta):
            errors.append(f"manifest missing required metadata {key!r}")
    if not entries:
        errors.append("manifest lists no files")
    return entries, errors


def verify(root):
    root = root.resolve()
    manifest = root / MANIFEST
    if not manifest.is_file():
        return [f"missing manifest: {MANIFEST.as_posix()}"]
    entries, errors = read_manifest(manifest)
    for expected, rel in entries:
        target = (root / rel).resolve()
        if root != target and root not in target.parents:
            errors.append(f"entry escapes repository root: {rel}")
        elif not target.is_file():
            errors.append(f"missing file: {rel}")
        else:
            actual = digest(target)
            if actual != expected:
                errors.append(f"hash mismatch: {rel} expected {expected} actual {actual}")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=Path(__file__).resolve().parents[1], type=Path)
    errors = verify(parser.parse_args(argv).root)
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("OK authority manifest verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
