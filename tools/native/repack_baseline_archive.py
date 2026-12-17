#!/usr/bin/env python3
"""Rebuild the shipped Linux KPackage with the FOSS documents from #800.

The merged #800 builders add four byte-pinned FOSS documents at package stage,
but the tracked shipped KPackage predates that change. This helper restages the
already verified, pinned Linux binary and approved assets from that shipped
archive with the #800 staging helpers, regenerates SHA256SUMS and the manifest,
and writes two byte-identical deterministic tarballs. It never recompiles: the
shipped executable is a Linux ELF produced in the original Plasma guest, and a
recompile on another host would change its identity and platform.

``--verify-only`` checks an existing package archive without rebuilding it:
outer digest (optional pin), inner SHA256SUMS, the four byte-pinned FOSS
documents, package metadata identity and the pinned compiled binary. No
installation, VM mutation, approval, merge or release claim is made.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import io
import json
import os
import platform
import shutil
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
NATIVE_TOOLS = HERE
if str(NATIVE_TOOLS) not in sys.path:
    sys.path.insert(0, str(NATIVE_TOOLS))
ARTIFACT_TOOLS = HERE / "artifact"
if str(ARTIFACT_TOOLS) not in sys.path:
    sys.path.insert(0, str(ARTIFACT_TOOLS))

import baseline_common as bc  # noqa: E402
import build_baseline as bb  # noqa: E402
import build_dev_artifact as bda  # noqa: E402

WORKTREE_DEFAULT = HERE.parents[2]
ARCHIVE_NAME = "%s-%s.tar.gz" % (bc.PACKAGE_ID, bc.PACKAGE_VERSION)
BUILD_DIR_DEFAULT = WORKTREE_DEFAULT / "scratch" / "native_build_baseline" / "build"
LEGACY_BINARY_SHA256 = "4950fd793d067aa722a64ea8b09f0c1c65a55263b7f96c8fd418bf579e9f4a32"
# The pre-rebuild shipped archive has exactly four executable regular-file
# members. Their tar modes, not the host filesystem's chmod semantics, are the
# identity that this repack must preserve.
EXECUTABLE_MEMBERS = frozenset({
    "contents/bin/canopy-classic-spike",
    "install.sh",
    "uninstall.sh",
    "verify.sh",
})
# The three user-facing scripts are source-controlled templates. A repack must
# take their bytes from HEAD, never from the shipped archive it is restaging:
# the shipped verify.sh predates the user-scope fix (#1387) and a bare run
# wrote diagnostics at /.  Rebuilt packages are verified against these bytes by
# tests/test_native_archive_template_parity.py.
SCRIPT_TEMPLATES = ("install.sh", "uninstall.sh", "verify.sh")


class RepackError(RuntimeError):
    """Fail closed on any identity, staging or determinism violation."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_text(path: Path, text: str) -> None:
    """Write canonical LF bytes on every host (evidence JSON/SHA256SUMS)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((text + "\n").encode("utf-8"))


def _root_from_dir(directory: Path) -> Path:
    root = Path(directory)
    if (root / "metadata.json").is_file() or (root / "SHA256SUMS").is_file():
        return root
    nested = root / bc.PACKAGE_ID
    if (nested / "metadata.json").is_file():
        return nested
    raise RepackError("archive root lacks the KPackage metadata/SHA256SUMS")


def _extract(archive: Path, destination: Path) -> Path:
    if not archive.is_file():
        raise RepackError("archive is missing: %s" % bc.path_string(archive))
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        if any(item.issym() or item.islnk() for item in members):
            raise RepackError("archive contains a link member")
        bundle.extractall(destination, filter="data")
    return _root_from_dir(destination)


def _executable_map(archive: Path) -> dict[str, bool]:
    with tarfile.open(archive, "r:gz") as bundle:
        return {item.name.rstrip("/"): bool(item.mode & 0o111)
                for item in bundle.getmembers() if item.isfile()}


def _source_executables(archive: Path) -> set[str]:
    """Fail closed unless the source archive has exactly the pinned exec set."""
    executables = {name for name, flagged in _executable_map(archive).items()
                   if flagged}
    if executables != set(EXECUTABLE_MEMBERS):
        raise RepackError("unexpected source executable member set: %s"
                          % sorted(executables))
    return executables


def write_tarball_with_modes(root: Path, destination: Path,
                             executables: set[str]) -> str:
    """Deterministic GNU tar.gz with explicit tar member modes.

    ``os.chmod`` cannot set POSIX execute bits on a Win32 host, so deriving
    modes from the staged filesystem would silently turn 0755 members into
    0644. The source archive's member map is authoritative instead.
    """
    root = Path(root)
    entries = bc.collect_files(root)
    seen_dirs: set[str] = set()
    for relative, _ in entries:
        parts = relative.split("/")
        for depth in range(1, len(parts)):
            seen_dirs.add("/".join(parts[:depth]))
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as archive:
        for directory in sorted(seen_dirs):
            archive.addfile(bc._dir_info(directory))
        for relative, source in entries:
            data = source.read_bytes()
            archive.addfile(
                bc._tar_info(relative, data, relative in executables),
                io.BytesIO(data),
            )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "wb") as stream:
        with gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                           mtime=0, fileobj=stream) as zipped:
            zipped.write(raw.getvalue())
    return bc.sha256_file(destination)


def _check_archive_modes(archive: Path) -> dict[str, str]:
    """Verify every tar member's mode/metadata against the shipped baseline."""
    files: dict[str, str] = {}
    with tarfile.open(archive, "r:gz") as bundle:
        for item in bundle.getmembers():
            name = item.name.rstrip("/")
            if item.isdir():
                expected = 0o755
            elif item.isfile():
                expected = 0o755 if name in EXECUTABLE_MEMBERS else 0o644
                files[name] = "%04o" % (item.mode & 0o7777)
            else:
                raise RepackError("unexpected tar member type: %s" % name)
            if item.mode & 0o7777 != expected:
                raise RepackError("tar member mode regression: %s is %04o, expected %04o"
                                  % (name, item.mode & 0o7777, expected))
            if (item.mtime, item.uid, item.gid, item.uname, item.gname) != (0, 0, 0, "", ""):
                raise RepackError("tar member metadata drift: %s" % name)
    executables = {name for name, mode in files.items() if mode != "0644"}
    if executables != set(EXECUTABLE_MEMBERS):
        raise RepackError("archive executable member set mismatch: %s"
                          % sorted(executables))
    return files


def _check_inner(root: Path) -> dict[str, str]:
    sums_path = root / "SHA256SUMS"
    if not sums_path.is_file():
        raise RepackError("package lacks SHA256SUMS")
    try:
        sums = bc.parse_sha256sums(sums_path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise RepackError("invalid inner SHA256SUMS: %s" % error) from error
    present = {relative for relative, _ in bc.collect_files(root)}
    present.discard("SHA256SUMS")
    if set(sums) != present:
        raise RepackError("inner SHA256SUMS does not cover exactly the package files")
    for relative, digest in sums.items():
        target = root / relative
        if not target.is_file() or bc.sha256_file(target) != digest:
            raise RepackError("inner SHA256SUMS failure: %s" % relative)
    return sums


def _check_identity(root: Path, sums: dict[str, str]) -> None:
    try:
        metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RepackError("unreadable package metadata: %s" % error) from error
    expected = (
        ("KPackageStructure", "Plasma/Applet"),
        ("X-Plasma-API-Minimum-Version", "6.0"),
        ("X-Canopy-Binary-SHA256", LEGACY_BINARY_SHA256),
    )
    for key, value in expected:
        if metadata.get(key) != value:
            raise RepackError("metadata %s mismatch: %r" % (key, metadata.get(key)))
    if metadata.get("KPlugin", {}).get("Id") != bc.PACKAGE_ID:
        raise RepackError("metadata KPlugin.Id mismatch")
    binary = "contents/bin/canopy-classic-spike"
    if sums.get(binary) != LEGACY_BINARY_SHA256:
        raise RepackError("pinned Linux binary digest mismatch")
    wallpaper = "contents/approved/wallpaper/" + bc.WALLPAPER_NAME
    if sums.get(wallpaper) != bc.APPROVED_WALLPAPER_SHA256:
        raise RepackError("approved wallpaper digest mismatch")


def stage_from_archive(archive: Path, stage: Path, worktree: Path) -> Path:
    """Restage a shipped package with the four #800 FOSS documents."""
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    executables = _executable_map(archive)
    with tempfile.TemporaryDirectory() as temporary:
        root = _extract(archive, Path(temporary))
        _check_inner(root)
        for relative, source in bc.collect_files(root):
            if relative == "SHA256SUMS":
                continue
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            os.chmod(target, 0o755 if executables.get(relative, False) else 0o644)
    # Source templates are authoritative for the user-facing scripts.  A
    # repack from an older shipped archive must pick up fixes made in source
    # (notably the user-scope verify.sh), so overwrite their restaged bytes
    # here and keep their pinned executable tar modes.
    for name in SCRIPT_TEMPLATES:
        template = worktree / "tools" / "native" / "templates" / name
        if not template.is_file():
            raise RepackError("missing script template: %s"
                              % bc.path_string(template))
        (stage / name).write_bytes(template.read_bytes())
        os.chmod(stage / name, 0o755)
    legal = bb.stage_legal_docs(worktree, stage)
    for name in legal:
        os.chmod(stage / name, 0o644)
    (stage / "SHA256SUMS").write_bytes(
        bc.make_sha256sums(stage, frozenset({"SHA256SUMS"})).encode("utf-8"))
    return stage


def _manifest_from(base_manifest: dict, stage: Path, sums: dict[str, str],
                   archive_sha: str, archive_bytes: int, rebuild_sha: str,
                   legal: dict[str, str], source_archive_sha: str,
                   member_modes: dict[str, str]) -> dict:
    manifest = copy.deepcopy(base_manifest)
    manifest["generated_utc"] = utc_now()
    manifest["host"] = platform.platform()
    manifest["legal_docs"] = {
        "source": "builder_worktree",
        "files": legal,
        "note": ("FOSS delivery documents are byte-pinned from the builder "
                 "worktree by the merged #800 builders; identity only, not an approval."),
    }
    package = manifest["package"]
    package["archive_sha256"] = archive_sha
    package["archive_bytes"] = archive_bytes
    package["rebuild_sha256"] = rebuild_sha
    package["members"] = [{"path": name, "sha256": sums[name],
                           "bytes": (stage / name).stat().st_size}
                          for name in sorted(sums)]
    gates = [list(gate) for gate in manifest.get("gates", [])
             if gate[0] != "legal_docs_four_exact"]
    gates = [gate[:2] + [archive_sha] if gate[0] == "package_rebuild_byte_identical"
             else gate for gate in gates]
    gates.append(["legal_docs_four_exact", "PASS", "%d files" % len(legal)])
    gates.append(["member_modes_preserved", "PASS",
                  "%d executable files" % len(EXECUTABLE_MEMBERS)])
    manifest["gates"] = gates
    manifest["repack"] = {
        "source_archive_sha256": source_archive_sha,
        "compiled_binary_sha256": LEGACY_BINARY_SHA256,
        "compile": "NOT_RUN_ON_THIS_HOST",
        "member_modes": {
            "verdict": "PASS",
            "executable_files": sorted(EXECUTABLE_MEMBERS),
            "mode_map": member_modes,
            "note": ("Tar member modes come from the pinned source archive and "
                     "are written explicitly; Win32 chmod cannot set exec bits."),
        },
        "note": ("No recompile: the pinned Linux ELF and approved assets are "
                 "preserved byte-for-byte from the shipped archive. Only the "
                 "#800 FOSS staging, SHA256SUMS and manifest were regenerated."),
    }
    return manifest


def repack(worktree: Path, source_archive: Path, out: Path) -> dict:
    worktree = Path(worktree).resolve()
    source_archive = Path(source_archive).resolve()
    out = Path(out).resolve()
    base_manifest_path = worktree / BUILD_DIR_DEFAULT.relative_to(WORKTREE_DEFAULT) / "MANIFEST.json"
    base_manifest = json.loads(base_manifest_path.read_text(encoding="utf-8"))
    source_sha = bc.sha256_file(source_archive)
    executables = _source_executables(source_archive)
    stage = out / "stage" / bc.PACKAGE_ID
    stage_from_archive(source_archive, stage, worktree)
    verified = bb.verify_legal_docs(stage)
    sums = _check_inner(stage)
    _check_identity(stage, sums)

    dist = out / "dist"
    archive = dist / ARCHIVE_NAME
    first = write_tarball_with_modes(stage, archive, executables)
    second_path = out / "rebuild-check" / ARCHIVE_NAME
    second = write_tarball_with_modes(stage, second_path, executables)
    if first != second:
        raise RepackError("package is not byte-identical on rebuild: %s != %s" % (first, second))
    member_modes = _check_archive_modes(archive)
    _write_text(out / "rebuild-check" / "sha256", second)

    manifest = _manifest_from(base_manifest, stage, sums, first, archive.stat().st_size,
                              second, verified, source_sha, member_modes)
    (out / "MANIFEST.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "MANIFEST.json").write_bytes(
        (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    result = {
        "verdict": "PASS",
        "manifest": bc.path_string(out / "MANIFEST.json"),
        "archive_sha256": first,
        "rebuild_sha256": second,
        "archive_bytes": archive.stat().st_size,
        "binary_sha256": LEGACY_BINARY_SHA256,
        "inner_members": len(sums),
        "legal_files": len(verified),
        "gates": manifest["gates"],
    }
    _write_text(out / "SHA256SUMS", "\n".join([
        "%s  MANIFEST.json" % bc.sha256_file(out / "MANIFEST.json"),
        "%s  dist/%s" % (first, ARCHIVE_NAME),
        "%s  configure.log" % bc.sha256_file(out / "configure.log"),
        "%s  compile.log" % bc.sha256_file(out / "compile.log"),
    ]))
    result["build_result"] = "PASS"
    _write_text(out / "BUILD_RESULT.json",
                json.dumps(result, indent=2, sort_keys=True))
    verified_archive = verify_only(archive, first)
    return {"archive": archive, "manifest": manifest, "result": result,
            "verified": verified_archive}


def verify_only(archive: Path, expected_sha: str | None = None) -> dict:
    """Verify an existing KPackage archive; never rebuild or mutate it."""
    archive = Path(archive).resolve()
    actual = bc.sha256_file(archive)
    if expected_sha and actual != expected_sha:
        raise RepackError("package SHA-256 differs from the claimed pin: %s != %s"
                          % (actual, expected_sha))
    member_modes = _check_archive_modes(archive)
    with tempfile.TemporaryDirectory() as temporary:
        root = _extract(archive, Path(temporary))
        sums = _check_inner(root)
        try:
            legal = bb.verify_legal_docs(root)
        except bb.BuildError as error:
            raise RepackError("FOSS document check failed: %s" % error) from error
        for name in legal:
            if sums.get(name) != legal[name]:
                raise RepackError("FOSS document not covered by SHA256SUMS: %s" % name)
        _check_identity(root, sums)
    result = {"verdict": "PASS", "sha256": actual, "bytes": archive.stat().st_size,
              "inner_members": len(sums), "legal_docs": legal,
              "binary_sha256": LEGACY_BINARY_SHA256,
              "executable_members": sorted(EXECUTABLE_MEMBERS),
              "member_modes": member_modes}
    print("VERIFY_PASS: sha256=%s inner_members=%d legal_docs=%d modes=%d"
          % (actual, len(sums), len(legal), len(member_modes)))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worktree", type=Path, default=WORKTREE_DEFAULT)
    parser.add_argument("--out", type=Path, default=BUILD_DIR_DEFAULT)
    parser.add_argument("--archive", type=Path, default=None,
                        help="package archive to verify (default: <out>/dist/<archive>)")
    parser.add_argument("--source-archive", type=Path, default=None,
                        help="prior shipped archive used as the staging source")
    parser.add_argument("--expected-sha", default=None)
    parser.add_argument("--repack", action="store_true")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    archive = (args.archive or out / "dist" / ARCHIVE_NAME).resolve()
    try:
        if args.repack:
            source = (args.source_archive or archive).resolve()
            evidence = repack(args.worktree, source, out)
            print("REPACK_PASS: sha256=%s legal_docs=%d"
                  % (evidence["result"]["archive_sha256"], evidence["result"]["legal_files"]))
        else:
            verify_only(archive, args.expected_sha)
        return 0
    except (RepackError, bb.BuildError, OSError, ValueError, json.JSONDecodeError,
            tarfile.TarError, KeyError) as error:
        print("BASELINE_ARCHIVE_FAIL: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
