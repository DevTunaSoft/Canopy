#!/usr/bin/env python3
"""Host-side reproducible beta-package staging recipe (readiness only).

This script is the beta counterpart of the alpha-package evidence in PR #662.
It stages a bounded set of pinned git blobs, writes a deterministic manifest,
checksums and tarball, and verifies them from scratch. It does not compile,
download, install, touch a VM, use SSH, publish a release, or claim visual or
guest acceptance.

Every invocation must be serialized through the shared wrapper and use one
build slot::

    bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 \
      python tools/build/beta_package_recipe.py plan \
        --source <pinned worktree> --source-sha <40-hex> \
        --staging <fresh absolute scratch dir> \
        --tarball <fresh absolute .gz path> \
        --package-id <token> --jobs 1

Modes:
  plan    stage pinned bytes and emit MANIFEST.json, CHECKSUMS.sha256,
          TARBALL_SHA256.txt and a deterministic tarball (gzip mtime 0).
  verify  re-derive every byte from the pinned tree and re-check the tarball.
  recipe  print the exact gated recipe; it runs no command.

The manifest records ``build.status = COMPILE_NOT_RUN`` and
``payload.path = null``. A real installable beta needs a Linux-built binary
with terminal-success compile evidence at the same source pin; that gate is
not satisfied by this host-side plan and is listed in
``docs/BETA_READINESS_20261214.md``.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repro_build_helper as rbh  # noqa: E402

SCHEMA = 1
STABLE_EPOCH = 0
MANIFEST_NAME = "MANIFEST.json"
CHECKSUMS_NAME = "CHECKSUMS.sha256"
TARBALL_SIDECAR = "TARBALL_SHA256.txt"
SOURCE_FILES = (
    "docs/BETA_READINESS_20261214.md",
    "tools/build/BETA_PACKAGE_RECIPE.md",
    "tools/build/beta_package_recipe.py",
    "tools/build/classic_release_build.py",
    "tools/build/repro_build_helper.py",
    "tools/build/REPRO_HELPER.md",
)
MANIFEST_MODE = "0644"
CHECKSUMS_MODE = "0644"
STAGED_MODE = "0644"
BLOCKER_TOKENS = (
    "COMPILE_NOT_RUN",
    "NO_LINUX_BINARY",
    "NO_SSH_KEY",
    "NO_VM_LEASE",
    "GUEST_ACCEPTANCE_NOT_RUN",
    "OWNER_VISUAL_ACCEPTANCE_NOT_RUN",
    "RELEASE_NOT_PUBLISHED",
)
TOKEN = __import__("re").compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")


class RecipeError(ValueError):
    """A fail-closed staging or verification gate refused the request."""


def native(path: Path) -> str:
    return str(path).replace("\\", "/")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _jobs(value):
    if value != 1:
        raise RecipeError("--jobs must be 1 (one build slot)")
    return 1


def _package_id(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise RecipeError("--package-id must be a bounded token")
    return value


def _absolute(value, name):
    path = Path(value)
    if not path.is_absolute():
        raise RecipeError(name + " must be an absolute path")
    return path


def _fresh_dir(path: Path, name):
    if path.exists():
        if not path.is_dir() or any(path.iterdir()):
            raise RecipeError(name + " already exists and is not empty")
    else:
        path.mkdir(parents=True)
    return path


def _fresh_file(path: Path, name):
    if path.exists():
        raise RecipeError(name + " already exists; refusing to overwrite")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _source_pin(source: Path, source_sha: str):
    expected = rbh.canonical_sha(source_sha)
    if expected is None:
        raise RecipeError("--source-sha must be a 40-character hex commit")
    head = rbh.git(source, "rev-parse", "HEAD")
    if head.returncode != 0 or head.stdout.decode().strip() != expected:
        raise RecipeError("source HEAD does not match --source-sha")
    tree = rbh.git(source, "rev-parse", "HEAD^{tree}")
    if tree.returncode != 0:
        raise RecipeError("source tree could not be resolved")
    for args in (("diff", "--quiet"), ("diff", "--cached", "--quiet")):
        if rbh.git(source, *args).returncode:
            raise RecipeError("source has tracked or staged changes")
    return expected, tree.stdout.decode().strip()


def _source_files(source: Path, source_sha: str):
    entries = {path: (mode, oid) for mode, oid, path in rbh._tracked_entries(source)}
    missing = [rel for rel in SOURCE_FILES if rel not in entries]
    if missing:
        raise RecipeError("pinned tree lacks: " + ", ".join(missing))
    blobs = rbh._read_blobs(source, [entries[rel][1] for rel in SOURCE_FILES])
    files = {}
    data = {}
    for rel in SOURCE_FILES:
        mode, oid = entries[rel]
        raw = blobs[oid]
        data[rel] = raw
        files[rel] = {
            "sha256": sha256_bytes(raw),
            "size": len(raw),
            "mode": STAGED_MODE if mode == "100644" else "0755",
        }
    return files, data


def _canonical_json(doc) -> bytes:
    return (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _manifest(package_id, source_sha, tree, files):
    return {
        "schema": SCHEMA,
        "package_id": package_id,
        "source_sha": source_sha,
        "source_tree_sha": tree,
        "build": {
            "status": "COMPILE_NOT_RUN",
            "binary_sha256": None,
            "compile_evidence_sha256": None,
            "artifact": None,
        },
        "payload": {"path": None, "sha256": None, "size": None, "mode": None},
        "installable": False,
        "release_ready": False,
        "visual_acceptance": "NOT_RUN",
        "guest_acceptance": "NOT_RUN",
        "ssh_key": "NOT_AVAILABLE",
        "vm_lease": "NONE",
        "blocker_tokens": list(BLOCKER_TOKENS),
        "reproducibility": {
            "source_date_epoch": STABLE_EPOCH,
            "tz": "UTC",
            "lang": "C",
            "gzip_mtime": STABLE_EPOCH,
            "tar_mtime": STABLE_EPOCH,
            "jobs": 1,
            "serializer": "C:/Users/X1/canopy-work/onlyone.sh --wait 2400",
        },
        "hash_alg": "sha256",
        "files": files,
    }


def _checksum_lines(entries):
    return "".join("%s  %s\n" % (entries[rel]["sha256"], rel)
                   for rel in sorted(entries))


def _checksums(manifest_bytes, files):
    entries = dict(files)
    entries[MANIFEST_NAME] = {"sha256": sha256_bytes(manifest_bytes)}
    return _checksum_lines(entries)


def _write_tarball(staging: Path, tarball: Path, files, manifest_bytes,
                   checksums_bytes):
    entries = {}
    for rel, record in files.items():
        entries[rel] = int(record["mode"], 8)
    entries[MANIFEST_NAME] = int(MANIFEST_MODE, 8)
    entries[CHECKSUMS_NAME] = int(CHECKSUMS_MODE, 8)
    directories = sorted({"/".join(rel.split("/")[:-1]) for rel in entries
                          if "/" in rel})
    raw = {}
    for rel in files:
        raw[rel] = (staging.joinpath(*PurePosixPath(rel).parts)).read_bytes()
    raw[MANIFEST_NAME] = manifest_bytes
    raw[CHECKSUMS_NAME] = checksums_bytes
    with tarball.open("xb") as handle:
        with gzip.GzipFile(filename="", mode="wb", fileobj=handle,
                           mtime=STABLE_EPOCH) as compressed:
            with tarfile.open(fileobj=compressed, mode="w",
                              format=tarfile.USTAR_FORMAT) as archive:
                for name in sorted(set(directories) | set(entries)):
                    if name in directories:
                        info = tarfile.TarInfo(name + "/")
                        info.type = tarfile.DIRTYPE
                        info.mode = 0o755
                    else:
                        data = raw[name]
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        info.mode = entries[name]
                    info.mtime = STABLE_EPOCH
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    archive.addfile(info, io.BytesIO(data) if name in raw else None)
    return sha256_file(tarball), tarball.stat().st_size


def _verify_tarball(tarball: Path, files, manifest_bytes, checksums_bytes):
    expected = dict(files)
    expected[MANIFEST_NAME] = {"sha256": sha256_bytes(manifest_bytes),
                               "size": len(manifest_bytes)}
    expected[CHECKSUMS_NAME] = {"sha256": sha256_bytes(checksums_bytes),
                                "size": len(checksums_bytes)}
    with gzip.open(tarball, "rb") as compressed:
        with tarfile.open(fileobj=compressed, mode="r:") as archive:
            members = {member.name: member for member in archive.getmembers()
                       if member.isfile()}
            if set(members) != set(expected):
                raise RecipeError("tarball file set mismatch")
            for rel, record in expected.items():
                member = members[rel]
                data = archive.extractfile(member).read()
                if (member.mtime != STABLE_EPOCH or member.uid != 0
                        or member.gid != 0 or len(data) != record["size"]):
                    raise RecipeError("tarball metadata mismatch: " + rel)
                if sha256_bytes(data) != record["sha256"]:
                    raise RecipeError("tarball digest mismatch: " + rel)


def plan(args):
    _jobs(args.jobs)
    package_id = _package_id(args.package_id)
    source = Path(args.source).resolve()
    staging = _fresh_dir(_absolute(args.staging, "--staging"), "--staging")
    tarball = _fresh_file(_absolute(args.tarball, "--tarball"), "--tarball")
    source_sha, tree = _source_pin(source, args.source_sha)
    files, data = _source_files(source, source_sha)
    for rel, raw in data.items():
        target = staging.joinpath(*PurePosixPath(rel).parts)
        if target.is_symlink():
            raise RecipeError("staged path is a symlink: " + rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(raw)
        os.utime(target, (STABLE_EPOCH, STABLE_EPOCH))
    doc = _manifest(package_id, source_sha, tree, files)
    manifest_bytes = _canonical_json(doc)
    (staging / MANIFEST_NAME).write_bytes(manifest_bytes)
    checksums_bytes = _checksums(manifest_bytes, files).encode("utf-8")
    (staging / CHECKSUMS_NAME).write_bytes(checksums_bytes)
    tarball_hash, tarball_size = _write_tarball(
        staging, tarball, files, manifest_bytes, checksums_bytes)
    # The sidecar is staged beside the tarball, not inside it: a tarball cannot
    # contain its own digest. CHECKSUMS.sha256 covers the pinned source files
    # plus MANIFEST.json only, so every recorded digest stays re-derivable.
    sidecar_bytes = ("%s  %s\n" % (tarball_hash, tarball.name)).encode("utf-8")
    (staging / TARBALL_SIDECAR).write_bytes(sidecar_bytes)
    _verify_tarball(tarball, files, manifest_bytes, checksums_bytes)
    for rel in list(files) + [MANIFEST_NAME, CHECKSUMS_NAME, TARBALL_SIDECAR]:
        os.utime(staging.joinpath(*PurePosixPath(rel).parts),
                 (STABLE_EPOCH, STABLE_EPOCH))
    print("SOURCE sha=%s tree=%s" % (source_sha, tree))
    print("PACKAGE id=%s files=%d jobs=1" % (package_id, len(files)))
    print("MANIFEST sha256=%s" % sha256_bytes(manifest_bytes))
    print("STAGED_CHECKSUMS sha256=%s" % sha256_bytes(checksums_bytes))
    print("TARBALL path=%s sha256=%s size=%d" %
          (native(tarball), tarball_hash, tarball_size))
    print("BUILD_STATUS COMPILE_NOT_RUN installable=false")
    print("BLOCKERS " + " ".join(BLOCKER_TOKENS))
    print("PLAN_PASS")
    return 0


def verify(args):
    _jobs(args.jobs)
    source = Path(args.source).resolve()
    staging = Path(args.staging).resolve()
    tarball = _absolute(args.tarball, "--tarball")
    source_sha, tree = _source_pin(source, args.source_sha)
    files, data = _source_files(source, source_sha)
    problems = []
    for rel, raw in data.items():
        target = staging.joinpath(*PurePosixPath(rel).parts)
        if not target.is_file() or target.read_bytes() != raw:
            problems.append(rel)
    manifest_path = staging / MANIFEST_NAME
    if not manifest_path.is_file():
        raise RecipeError("staged MANIFEST.json is missing")
    manifest_bytes = manifest_path.read_bytes()
    doc = json.loads(manifest_bytes.decode("utf-8"))
    if (doc.get("source_sha") != source_sha
            or doc.get("source_tree_sha") != tree
            or doc.get("files") != files
            or doc.get("build", {}).get("status") != "COMPILE_NOT_RUN"
            or doc.get("payload", {}).get("path") is not None
            or doc.get("release_ready") is not False):
        problems.append(MANIFEST_NAME)
    checksums_path = staging / CHECKSUMS_NAME
    if not checksums_path.is_file():
        raise RecipeError("staged CHECKSUMS.sha256 is missing")
    checksums_bytes = checksums_path.read_bytes()
    expected_lines = _checksums(manifest_bytes, files).encode("utf-8")
    if checksums_bytes != expected_lines:
        problems.append(CHECKSUMS_NAME)
    sidecar_path = staging / TARBALL_SIDECAR
    if not sidecar_path.is_file():
        raise RecipeError("staged TARBALL_SHA256.txt is missing")
    sidecar_bytes = sidecar_path.read_bytes()
    if not tarball.is_file():
        raise RecipeError("tarball is missing")
    digest = sha256_file(tarball)
    if sidecar_bytes != ("%s  %s\n" % (digest, tarball.name)).encode("utf-8"):
        problems.append(TARBALL_SIDECAR)
    try:
        _verify_tarball(tarball, files, manifest_bytes, checksums_bytes)
    except (RecipeError, OSError, tarfile.TarError, EOFError) as exc:
        problems.append("tarball: %s" % exc)
    if problems:
        print("VERIFY_FAIL " + "; ".join(problems[:8]))
        return 1
    print("VERIFY source_sha=%s files=%d tarball_sha256=%s" %
          (source_sha, len(files), digest))
    print("VERIFY_STATUS COMPILE_NOT_RUN guest_acceptance=NOT_RUN release_ready=false")
    print("VERIFY_PASS")
    return 0


def recipe(args):
    _jobs(args.jobs)
    print("# Beta package readiness recipe — host only, no release")
    print("bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 \\")
    print("  python tools/build/beta_package_recipe.py plan \\")
    print("  --source <pinned worktree> --source-sha <40-hex> \\")
    print("  --staging <fresh absolute scratch dir> \\")
    print("  --tarball <fresh absolute .gz path> \\")
    print("  --package-id <token> --jobs 1")
    print("bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 \\")
    print("  python tools/build/beta_package_recipe.py verify \\")
    print("  --source <pinned worktree> --source-sha <40-hex> \\")
    print("  --staging <staging dir> --tarball <tarball> --jobs 1")
    print("# A real installable beta additionally requires a Linux-built binary")
    print("# with terminal-success compile evidence at the exact source pin,")
    print("# an owner-authorized guest lease/SSH key, guest acceptance and owner")
    print("# visual acceptance. None of those gates is run or claimed here.")
    print("# BLOCKERS " + " ".join(BLOCKER_TOKENS))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "verify", "recipe"):
        command = commands.add_parser(name)
        command.add_argument("--jobs", type=int, default=1,
                             help="build slots; only 1 is accepted")
        if name == "recipe":
            continue
        command.add_argument("--source", required=True,
                             help="native path of the pinned worktree")
        command.add_argument("--source-sha", required=True,
                             help="exact 40-hex commit the caller trusts")
        if name == "plan":
            command.add_argument("--staging", required=True,
                                 help="fresh absolute scratch staging directory")
            command.add_argument("--tarball", required=True,
                                 help="fresh absolute .gz output path")
            command.add_argument("--package-id", required=True,
                                 help="bounded token included in the manifest")
        else:
            command.add_argument("--staging", required=True,
                                 help="existing staged directory")
            command.add_argument("--tarball", required=True,
                                 help="tarball produced by plan")
    args = parser.parse_args(argv)
    try:
        stable = rbh.stable_env({}, epoch=STABLE_EPOCH)
        if (stable.get("TZ") != "UTC" or stable.get("LANG") != "C"
                or stable.get("SOURCE_DATE_EPOCH") != "0"):
            raise RecipeError("stable environment is unavailable")
        if args.command == "plan":
            return plan(args)
        if args.command == "verify":
            return verify(args)
        return recipe(args)
    except (RecipeError, ValueError, OSError, json.JSONDecodeError,
            tarfile.TarError, EOFError) as exc:
        print("RECIPE_FAIL: %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
