"""Human entry point for the Canopy Shell Pack install state.

``loader`` decides, ``installer`` performs and ``host`` reports; until now
none of the three could be reached from a terminal. This module is the thin
caller that answers one question a person actually asks:

    is the pack installed at this root sound?

Four verbs, each printing one fact per line in a fixed order:

``status <install-root>``
    The host probe record: pack id, version, API floor, trust, file count,
    bytes, and on failure the refusal code and offending pack-relative path.
    Read-only.
``verify <install-root>``
    The same record as a gate: exit 0 only for ``present-verified``.
``install <pack-root> <install-root> --trust ...``
    The pack root must hold a ``manifest.json``. Calls the installer, then
    prints the journal path and the state the probe finds afterwards.
``recover <journal>``
    Calls the installer's ``recover`` entry point when this revision has one
    and renders its ``RecoveryReport``; a refusal carries the report's own
    bounded sentence. The recovery record adds ``state_found`` and ``kept``
    after the install fields, matching the installer's own ``--recover``
    output. With no entry point, refuses with ``RECOVERY_UNAVAILABLE`` instead
    of pretending that resuming an install is the same thing as recovering it.

Contracts kept deliberately narrow: argparse only, no third-party package, no
shell, no subprocess, no colour, no emoji. A refusal is an expected outcome,
so it is printed as data and exits 1; it never escapes as a stack trace.
``--json`` prints one object and nothing else.

Field order is stable across runs and between the text and JSON forms.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import host as host_module
from . import installer as installer_module
from .loader import MAX_MANIFEST_BYTES, parse_manifest

__all__ = [
    "HOST_API_MAX",
    "MANIFEST_NAME",
    "RECOVERY_UNAVAILABLE",
    "build_parser",
    "main",
]

#: The shell API floor this command speaks for the host. The loader compares
#: ``api_minimum`` against it; it is the CLI's declared half of the contract.
HOST_API_MAX = 2

#: The manifest a pack root must carry. The loader never names a file.
MANIFEST_NAME = "manifest.json"

#: Refusal when recovery cannot be performed: no entry point in this revision,
#: or an installer ``RecoveryReport`` that refuses the journal it was given.
RECOVERY_UNAVAILABLE = "RECOVERY_UNAVAILABLE"

EXIT_OK = 0
EXIT_REFUSED = 1

_CHUNK = 65_536
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class _Refusal(Exception):
    """One bounded, expected outcome: a code, a path and a printable sentence."""

    def __init__(self, code: str, path: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.path = path
        self.message = message


# ---------------------------------------------------------------------------
# Paths and manifest bytes
# ---------------------------------------------------------------------------


def _absolute(value: str) -> str:
    """Absolute, forward-slash path; the installer refuses anything else."""

    return os.path.abspath(value).replace("\\", "/")


def _child(root: str, name: str) -> str:
    return root + "/" + name if not root.endswith("/") else root + name


def _read_manifest(pack_root: str) -> bytes:
    """Read ``manifest.json`` bounded, without following a symlink."""

    if not os.path.isdir(pack_root):
        raise _Refusal(
            "PACK_ROOT_UNAVAILABLE",
            "-",
            "pack root is missing or not a directory",
        )
    path = _child(pack_root, MANIFEST_NAME)
    try:
        observed = os.lstat(path)
    except FileNotFoundError:
        raise _Refusal(
            "MANIFEST_UNAVAILABLE",
            MANIFEST_NAME,
            "pack root has no %s" % MANIFEST_NAME,
        )
    except OSError:
        raise _Refusal(
            "IO_ERROR",
            MANIFEST_NAME,
            "manifest could not be inspected",
        )
    if stat.S_ISLNK(observed.st_mode):
        raise _Refusal(
            "MANIFEST_SYMLINK",
            MANIFEST_NAME,
            "manifest is a symlink and was not followed",
        )
    if not stat.S_ISREG(observed.st_mode):
        raise _Refusal(
            "MANIFEST_NOT_REGULAR",
            MANIFEST_NAME,
            "manifest is not a regular file",
        )
    if observed.st_size > MAX_MANIFEST_BYTES:
        raise _Refusal(
            "MANIFEST_TOO_LARGE",
            MANIFEST_NAME,
            "manifest exceeds %d bytes" % MAX_MANIFEST_BYTES,
        )
    try:
        descriptor = os.open(
            path, os.O_RDONLY | _O_BINARY | _O_NOFOLLOW
        )
    except OSError:
        raise _Refusal(
            "IO_ERROR",
            MANIFEST_NAME,
            "manifest could not be opened for reading",
        )
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise _Refusal(
                "MANIFEST_NOT_REGULAR",
                MANIFEST_NAME,
                "manifest is not a regular file",
            )
        chunks: List[bytes] = []
        remaining = MAX_MANIFEST_BYTES + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(_CHUNK, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    finally:
        os.close(descriptor)
    raw = b"".join(chunks)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise _Refusal(
            "MANIFEST_TOO_LARGE",
            MANIFEST_NAME,
            "manifest exceeds %d bytes" % MAX_MANIFEST_BYTES,
        )
    return raw


def _declared_paths(raw: bytes) -> Tuple[str, ...]:
    """The manifest's paths, using the loader's own decision, for attribution."""

    parsed = parse_manifest(raw)
    if not parsed.ok or parsed.manifest is None:
        return ()
    return tuple(item.path for item in parsed.manifest.files)


def _attribution(
    message: str, declared: Sequence[str], install_root: str
) -> str:
    """Name the path a refusal sentence already names, without parsing syntax.

    Declared paths are known values, so a substring test is exact. Otherwise
    the installer names the install root for target-side refusals. Anything
    unattributed (a bound or a policy decision) is reported as ``-``.
    """

    for path in sorted(declared, key=len, reverse=True):
        if path and path in message:
            return path
    if install_root and install_root in message:
        return install_root
    return "-"


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _print_rows(rows: Sequence[Tuple[str, Any]]) -> None:
    for name, value in rows:
        print("%s: %s" % (name, value))


def _emit_json(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _state_rows(state: host_module.ShellPackState) -> List[Tuple[str, Any]]:
    return [
        ("status", state.status.value),
        ("pack", state.pack_id or "-"),
        ("version", state.version or "-"),
        ("api", "-" if state.api_minimum is None else state.api_minimum),
        ("trust", state.trust or "-"),
        ("files", state.file_count),
        ("bytes", state.total_bytes),
        ("refusal", state.refusal_code or "-"),
        ("path", state.offending_path or "-"),
        ("message", state.message or "-"),
    ]


def _state_payload(
    verb: str, state: host_module.ShellPackState
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"verb": verb}
    payload.update(state.as_dict())
    return payload


def _probe(install_root: str) -> host_module.ShellPackState:
    try:
        return host_module.probe(install_root, host_api_max=HOST_API_MAX)
    except ValueError:
        raise _Refusal(
            "ROOT_INVALID",
            "-",
            "install root must be an absolute clean path",
        )


def _install_rows(
    result: "installer_module.InstallResult",
    state: Optional[host_module.ShellPackState],
    path: str,
    journal: str,
) -> List[Tuple[str, Any]]:
    ok = result.ok and state is not None and state.verified
    if result.failure is not None:
        refusal = result.failure.value
    elif result.reason is not None:
        refusal = result.reason.value
    elif not ok and state is not None and state.refusal_code:
        refusal = state.refusal_code
    else:
        refusal = "-"
    return [
        ("outcome", result.outcome.value),
        ("pack", result.pack_id or (state.pack_id if state else None) or "-"),
        (
            "version",
            result.version or (state.version if state else None) or "-",
        ),
        ("status", state.status.value if state is not None else "-"),
        ("files", state.file_count if state is not None else 0),
        ("bytes", state.total_bytes if state is not None else 0),
        ("refusal", refusal),
        ("reason", result.reason.value if result.reason is not None else "-"),
        ("path", path),
        ("journal", result.journal_path or journal or "-"),
        ("applied", len(result.applied)),
        ("message", result.message),
    ]


def _install_payload(
    result: "installer_module.InstallResult",
    state: Optional[host_module.ShellPackState],
    path: str,
    journal: str,
    verb: str = "install",
) -> Dict[str, Any]:
    rows = dict(_install_rows(result, state, path, journal))
    return {
        "verb": verb,
        "ok": result.ok and state is not None and state.verified,
        "outcome": rows["outcome"],
        "pack": None if rows["pack"] == "-" else rows["pack"],
        "version": None if rows["version"] == "-" else rows["version"],
        "status": rows["status"],
        "files": rows["files"],
        "bytes": rows["bytes"],
        "refusal": None if rows["refusal"] == "-" else rows["refusal"],
        "reason": None if rows["reason"] == "-" else rows["reason"],
        "path": None if rows["path"] == "-" else rows["path"],
        "journal": None if rows["journal"] == "-" else rows["journal"],
        "applied": list(result.applied),
        "message": result.message,
    }


def _recover_rows(
    result: "installer_module.RecoveryReport",
    state: Optional[host_module.ShellPackState],
    path: str,
    journal: str,
) -> List[Tuple[str, Any]]:
    """Recovery adds the two facts the installer's own ``--recover`` prints.

    The install record stays byte-for-byte in place; ``state_found`` and
    ``kept`` are appended, so a reader of the first twelve lines sees the same
    order as before the carry.
    """
    rows = _install_rows(result, state, path, journal)
    state_found = result.state_found.value if result.state_found is not None else "-"
    return rows + [("state_found", state_found), ("kept", len(result.kept))]


def _recover_payload(
    result: "installer_module.RecoveryReport",
    state: Optional[host_module.ShellPackState],
    path: str,
    journal: str,
) -> Dict[str, Any]:
    payload = _install_payload(result, state, path, journal, verb="recover")
    payload["state_found"] = (
        result.state_found.value if result.state_found is not None else None
    )
    payload["kept"] = list(result.kept)
    return payload


# ---------------------------------------------------------------------------
# Verbs
# ---------------------------------------------------------------------------


def _run_probe(args: argparse.Namespace) -> int:
    install_root = _absolute(args.install_root)
    state = _probe(install_root)
    if args.json:
        _emit_json(_state_payload(args.verb, state))
    else:
        _print_rows(_state_rows(state))
    return EXIT_OK if state.verified else EXIT_REFUSED


def _run_install(args: argparse.Namespace) -> int:
    pack_root = _absolute(args.pack_root)
    install_root = _absolute(args.install_root)
    journal = install_root + ".journal"
    raw = _read_manifest(pack_root)
    declared = _declared_paths(raw)
    request = installer_module.InstallRequest(
        manifest_bytes=raw,
        pack_root=pack_root,
        install_root=install_root,
        host_api_max=HOST_API_MAX,
        provenance=installer_module.ProvenanceDecision(args.trust),
    )
    result = installer_module.install(request)
    try:
        state: Optional[host_module.ShellPackState] = _probe(install_root)
    except _Refusal:
        state = None
    if not result.ok:
        path = _attribution(result.message, declared, install_root)
        if args.json:
            _emit_json(_install_payload(result, state, path, journal))
        else:
            _print_rows(_install_rows(result, state, path, journal))
        return EXIT_REFUSED
    if args.json:
        _emit_json(_install_payload(result, state, "-", journal))
    else:
        _print_rows(_install_rows(result, state, "-", journal))
    return EXIT_OK if state is not None and state.verified else EXIT_REFUSED


def _run_recover(args: argparse.Namespace) -> int:
    journal = _absolute(args.journal)
    entry = getattr(installer_module, "recover", None)
    if not callable(entry):
        message = (
            "recovery is not available: this installer exposes no "
            "recovery entry point"
        )
        if args.json:
            _emit_json({
                "verb": "recover",
                "ok": False,
                "outcome": installer_module.Outcome.REFUSED.value,
                "refusal": RECOVERY_UNAVAILABLE,
                "path": journal,
                "message": message,
            })
        else:
            _print_rows([
                ("outcome", installer_module.Outcome.REFUSED.value),
                ("refusal", RECOVERY_UNAVAILABLE),
                ("path", journal),
                ("message", message),
            ])
        return EXIT_REFUSED
    result = entry(journal)
    if not isinstance(result, installer_module.RecoveryReport):
        return _emit_refusal(
            args,
            _Refusal(
                RECOVERY_UNAVAILABLE,
                journal,
                "recovery is not available: the installer returned no result",
            ),
        )
    if not result.ok:
        # The entry point now exists; a refused report still means recovery is
        # unavailable for this journal. Keep the refusal code, carry the
        # installer's own bounded sentence in the message.
        return _emit_refusal(
            args,
            _Refusal(
                RECOVERY_UNAVAILABLE,
                result.journal_path or journal,
                "recovery is not available: " + result.message,
            ),
        )
    state: Optional[host_module.ShellPackState] = None
    journal_path = result.journal_path or ""
    if result.ok and journal_path.endswith(".journal"):
        try:
            state = _probe(journal_path[: -len(".journal")])
        except _Refusal:
            state = None
    if args.json:
        _emit_json(_recover_payload(result, state, "-", journal))
    else:
        _print_rows(_recover_rows(result, state, "-", journal))
    return EXIT_OK if result.ok and state is not None and state.verified else (
        EXIT_REFUSED
    )


def _emit_refusal(args: argparse.Namespace, refusal: _Refusal) -> int:
    if args.json:
        _emit_json({
            "verb": args.verb,
            "ok": False,
            "outcome": "REFUSED",
            "refusal": refusal.code,
            "path": refusal.path,
            "message": refusal.message,
        })
    else:
        _print_rows([
            ("outcome", "REFUSED"),
            ("refusal", refusal.code),
            ("path", refusal.path),
            ("message", refusal.message),
        ])
    return EXIT_REFUSED


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="canopy-shellpack",
        description=(
            "Report, verify and install a Canopy Shell Pack. "
            "Read-only except for install."
        ),
        allow_abbrev=False,
    )
    verbs = parser.add_subparsers(dest="verb", metavar="VERB")
    verbs.required = True

    status = verbs.add_parser(
        "status",
        help="print the installed pack record",
        description="Print the read-only host probe record for an install root.",
    )
    status.add_argument("install_root", metavar="INSTALL_ROOT")
    status.add_argument("--json", action="store_true", help="print one object")
    status.set_defaults(handler=_run_probe)

    verify = verbs.add_parser(
        "verify",
        help="exit 0 only when the pack is present-verified",
        description=(
            "Print the same record as status and exit 0 only when the pack "
            "is present-verified."
        ),
    )
    verify.add_argument("install_root", metavar="INSTALL_ROOT")
    verify.add_argument("--json", action="store_true", help="print one object")
    verify.set_defaults(handler=_run_probe)

    install = verbs.add_parser(
        "install",
        help="install a pack root into an install root",
        description=(
            "Install the pack rooted at PACK_ROOT (which must hold "
            "manifest.json) into INSTALL_ROOT."
        ),
    )
    install.add_argument("pack_root", metavar="PACK_ROOT")
    install.add_argument("install_root", metavar="INSTALL_ROOT")
    install.add_argument(
        "--trust",
        required=True,
        choices=("first-party", "third-party"),
        help="authenticated provenance decision for this pack",
    )
    install.add_argument("--json", action="store_true", help="print one object")
    install.set_defaults(handler=_run_install)

    recover = verbs.add_parser(
        "recover",
        help="recover an interrupted install from its journal",
        description=(
            "Ask the installer to recover an interrupted install from "
            "JOURNAL. Refuses when this revision has no recovery entry point."
        ),
    )
    recover.add_argument("journal", metavar="JOURNAL")
    recover.add_argument("--json", action="store_true", help="print one object")
    recover.set_defaults(handler=_run_recover)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except _Refusal as refusal:
        return _emit_refusal(args, refusal)
    except OSError:
        return _emit_refusal(
            args,
            _Refusal("IO_ERROR", "-", "the operation failed before it finished"),
        )


if __name__ == "__main__":
    raise SystemExit(main())
