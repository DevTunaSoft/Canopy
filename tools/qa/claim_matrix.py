#!/usr/bin/env python3
"""Keep documentation claims bound to the tests that prove them.

A claim register lists, one entry per claim, what the document says, where it
says it, and which test proves it. This checker answers four questions:

* does every line of a document's declared claim surface belong to the register
  (so a new claim cannot be written without an entry)?
* does every registered claim still appear at the lines it names (so an edited
  or deleted claim cannot keep its old proof)?
* does every bound test file exist (so a deleted or renamed test cannot leave a
  claim silently "proven")?
* is every claim identifier unique?

A claim may deliberately carry no test. It is then reported as ``unproven``
with a separate count, so the absence of proof is visible instead of assumed.
A register entry that names a missing document or a missing test is a hard
failure: the checker never treats an unreadable target as proven.

Register shape (JSON)::

    {
      "version": 1,
      "documents": {
        "docs/QUALITY.md": {"claim_spans": [[22, 26], [39, 44]]}
      },
      "claims": [
        {
          "id": "quality-status-a11y",
          "claim": "five status labels expose rendered text ...",
          "document": "docs/QUALITY.md",
          "lines": [22, 22],
          "test": "tests/test_classic_status_a11y.py"
        },
        {
          "id": "arch-rust-absence",
          "claim": "No Rust code exists.",
          "document": "docs/ARCHITECTURE.md",
          "lines": [63, 63],
          "test": null,
          "unproven_reason": "no test asserts absence of Rust"
        }
      ]
    }

``claim_spans`` declares the document's claim surface: every non-blank,
non-heading, non-separator line inside a span must be covered by a registered
claim. A span is deliberately narrow - a register cannot infer claims from
general prose, so it enforces coverage only where the repository says claims
live.

What this cannot do: it proves that a test file exists, not that the test
measures the sentence it is bound to. Binding quality is a review property;
the PR that adds or moves a binding is where it is judged.

The seeded register ships inside this module as JSON so the tool stays a single
owned file. ``--emit-register PATH`` writes it out when a repository wants to
carry the register as a standalone file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import NoReturn

ROOT = Path(__file__).resolve().parents[2]
REGISTER_VERSION = 1
CLAIM_KEYS = frozenset({"id", "claim", "document", "lines", "test", "unproven_reason"})
DOCUMENT_KEYS = frozenset({"claim_spans"})
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DESCRIPTION = "Verify the documentation claim register (docs claims vs proving tests)."


class RegisterError(ValueError):
    """The register is unreadable, malformed or structurally invalid."""


@dataclass(frozen=True)
class Claim:
    identifier: str
    text: str
    document: str
    lines: tuple
    test: str | None
    unproven_reason: str | None = None

    @property
    def is_proven(self) -> bool:
        return self.test is not None


@dataclass
class Report:
    claims: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    documents: list = field(default_factory=list)
    verified: set = field(default_factory=set)

    @property
    def proven(self) -> list:
        return [claim for claim in self.claims if claim.identifier in self.verified]

    @property
    def unproven(self) -> list:
        return [claim for claim in self.claims if not claim.is_proven]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> dict:
        return {
            "ok": self.ok,
            "documents": len(self.documents),
            "claims": len(self.claims),
            "proven": len(self.proven),
            "unproven": len(self.unproven),
            "violations": len(self.errors),
        }

    def as_dict(self) -> dict:
        return {
            **self.summary(),
            "unproven_claims": [
                {
                    "id": claim.identifier,
                    "document": claim.document,
                    "line": claim.lines[0],
                    "reason": claim.unproven_reason,
                }
                for claim in self.unproven
            ],
            "violations": list(self.errors),
        }


def _fail(message: str) -> NoReturn:
    raise RegisterError(message)


def _nonempty_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{label} must be a non-empty string")
    return value


def _line_pair(value, label: str) -> tuple:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        _fail(f"{label} must be a two-element [start, end] line range")
    start, end = value
    for number in (start, end):
        if isinstance(number, bool) or not isinstance(number, int):
            _fail(f"{label} must contain integers")
    if start < 1 or end < start:
        _fail(f"{label} must satisfy 1 <= start <= end")
    return (start, end)


def parse_register(data) -> tuple:
    """Validate register structure and return (claim_spans, claims)."""
    if not isinstance(data, dict):
        _fail("register must be a JSON object")
    unknown = set(data) - {"version", "documents", "claims"}
    if unknown:
        _fail(f"unknown top-level keys: {sorted(unknown)}")
    if data.get("version") != REGISTER_VERSION:
        _fail(f"version must be {REGISTER_VERSION}")
    documents = data.get("documents")
    claims = data.get("claims")
    if not isinstance(documents, dict) or not documents:
        _fail("documents must be a non-empty object")
    if not isinstance(claims, list) or not claims:
        _fail("claims must be a non-empty list")

    spans = {}
    for document, entry in documents.items():
        _nonempty_text(document, "document key")
        if not isinstance(entry, dict):
            _fail(f"document {document!r} must map to an object")
        unknown = set(entry) - DOCUMENT_KEYS
        if unknown:
            _fail(f"document {document!r} has unknown keys: {sorted(unknown)}")
        raw_spans = entry.get("claim_spans")
        if not isinstance(raw_spans, list) or not raw_spans:
            _fail(f"document {document!r} needs a non-empty claim_spans list")
        spans[document] = [_line_pair(span, f"{document} claim_span") for span in raw_spans]

    parsed = []
    for index, entry in enumerate(claims):
        label = f"claim[{index}]"
        if not isinstance(entry, dict):
            _fail(f"{label} must be an object")
        missing = {"id", "claim", "document", "lines", "test"} - set(entry)
        if missing:
            _fail(f"{label} is missing keys: {sorted(missing)}")
        unknown = set(entry) - CLAIM_KEYS
        if unknown:
            _fail(f"{label} has unknown keys: {sorted(unknown)}")
        identifier = _nonempty_text(entry["id"], f"{label}.id")
        if not ID_PATTERN.match(identifier):
            _fail(f"{label}.id must match {ID_PATTERN.pattern}")
        text = _nonempty_text(entry["claim"], f"{label}.claim")
        document = _nonempty_text(entry["document"], f"{label}.document")
        lines = _line_pair(entry["lines"], f"{label}.lines")
        test = entry["test"]
        reason = entry.get("unproven_reason")
        if test is None:
            reason = None if reason is None else _nonempty_text(reason, f"{label}.unproven_reason")
        else:
            test = _nonempty_text(test, f"{label}.test")
            if reason is not None:
                _fail(f"{label} names a proving test and an unproven_reason")
        parsed.append(Claim(identifier, text, document, lines, test, reason))
    return spans, parsed


def _resolve(root: Path, relative: str) -> Path | None:
    """Return a contained path under root, or None when the name escapes it."""
    normalised = relative.replace("\\", "/")
    pure = PurePosixPath(normalised)
    if pure.is_absolute() or any(part == ".." for part in pure.parts):
        return None
    candidate = root / normalised
    try:
        resolved_root = root.resolve()
        resolved = candidate.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if not resolved.is_relative_to(resolved_root):
        return None
    return candidate


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _table_separator(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and "-" in stripped and set(stripped) <= set("|-: ")


def _structural(line: str, following: str = "") -> bool:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or stripped.startswith("```"):
        return True
    if stripped.startswith("<!--"):
        return True
    if _table_separator(stripped):
        return True
    # A Markdown table header is structure, not a claim: the following line is
    # the |---|---| separator.
    return stripped.startswith("|") and _table_separator(following)


def _read_document(root: Path, document: str, cache: dict, report: Report) -> list | None:
    if document in cache:
        return cache[document]
    candidate = _resolve(root, document)
    if candidate is None or not candidate.is_file():
        report.errors.append({
            "code": "DOCUMENT_MISSING",
            "document": document,
            "message": "registered document does not exist under the repository root",
        })
        cache[document] = None
        return None
    try:
        text = candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.errors.append({
            "code": "DOCUMENT_MISSING",
            "document": document,
            "message": f"registered document is unreadable: {type(exc).__name__}",
        })
        cache[document] = None
        return None
    lines = text.splitlines()
    cache[document] = lines
    return lines


def _check_claim(root: Path, claim: Claim, spans: dict, cache: dict, report: Report, covered: dict) -> bool:
    """Record every violation for one claim; return True only when fully bound."""
    if claim.document not in spans:
        report.errors.append({
            "code": "DOCUMENT_NOT_DECLARED",
            "document": claim.document,
            "id": claim.identifier,
            "message": "claim document is not declared in the register's documents map",
        })
        return False
    document_spans = spans[claim.document]
    lines = _read_document(root, claim.document, cache, report)
    if lines is None:
        return False
    start, end = claim.lines
    if end > len(lines):
        report.errors.append({
            "code": "LINE_RANGE_INVALID",
            "document": claim.document,
            "line": start,
            "id": claim.identifier,
            "message": f"claim lines [{start}, {end}] exceed the {len(lines)}-line document",
        })
        return False

    bound = True
    if not any(span_start <= start and end <= span_end for span_start, span_end in document_spans):
        report.errors.append({
            "code": "CLAIM_OUTSIDE_SURFACE",
            "document": claim.document,
            "line": start,
            "id": claim.identifier,
            "message": "claim line range is outside the document's declared claim surface",
        })
        bound = False
    covered[claim.document].update(range(start, end + 1))
    if _normalise(claim.text) not in _normalise("\n".join(lines[start - 1:end])):
        report.errors.append({
            "code": "CLAIM_NOT_IN_DOCUMENT",
            "document": claim.document,
            "line": start,
            "id": claim.identifier,
            "message": "registered claim text does not appear at its declared lines",
        })
        bound = False
    test = claim.test
    if test is not None:
        candidate = _resolve(root, test)
        if candidate is None or not candidate.is_file():
            report.errors.append({
                "code": "TEST_MISSING",
                "document": claim.document,
                "line": start,
                "id": claim.identifier,
                "test": test,
                "message": "bound test file does not exist under the repository root",
            })
            bound = False
    return bound and claim.is_proven


def check(root=ROOT, register=None) -> Report:
    """Check a register against a repository tree. Never executes tests."""
    root = Path(root)
    if register is None:
        register = SEED_REGISTER
    spans, claims = parse_register(register)
    report = Report(claims=claims, documents=sorted(spans))

    seen = {}
    for claim in claims:
        if claim.identifier in seen:
            report.errors.append({
                "code": "DUPLICATE_ID",
                "id": claim.identifier,
                "message": f"identifier also used by {seen[claim.identifier].document}",
            })
        else:
            seen[claim.identifier] = claim

    cache = {}
    for document, document_spans in spans.items():
        lines = _read_document(root, document, cache, report)
        if lines is None:
            continue
        for start, end in document_spans:
            if end > len(lines):
                report.errors.append({
                    "code": "CLAIM_SPAN_INVALID",
                    "document": document,
                    "line": end,
                    "message": f"claim span ends at line {end} but the document has {len(lines)} lines",
                })

    covered = {document: set() for document in spans}
    for claim in claims:
        if _check_claim(root, claim, spans, cache, report, covered):
            report.verified.add(claim.identifier)

    for document, document_spans in spans.items():
        lines = cache.get(document)
        if lines is None:
            continue
        covered_lines = covered[document]
        for span_start, span_end in document_spans:
            for line_number in range(span_start, min(span_end, len(lines)) + 1):
                following = lines[line_number] if line_number < len(lines) else ""
                if _structural(lines[line_number - 1], following):
                    continue
                if line_number not in covered_lines:
                    report.errors.append({
                        "code": "UNREGISTERED_CLAIM",
                        "document": document,
                        "line": line_number,
                        "message": "claim-surface line is not covered by any registered claim",
                    })

    report.errors.sort(key=lambda item: (
        item.get("document", ""), item.get("line", 0), item["code"], item.get("id", "")
    ))
    return report


def _reject_duplicate_keys(pairs) -> dict:
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise RegisterError(f"duplicate JSON object key: {key!r}")
        seen.add(key)
    return dict(pairs)


def load_register(path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
        return json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except RegisterError:
        raise
    except OSError as exc:
        raise RegisterError(f"cannot read register: {type(exc).__name__}") from exc
    except ValueError as exc:
        raise RegisterError(f"register is not valid JSON: {type(exc).__name__}") from exc


def _print_text(report: Report, root: Path, stream) -> None:
    summary = report.summary()
    print(f"CLAIM MATRIX  root={root}", file=stream)
    print(
        f"SUMMARY claims={summary['claims']} proven={summary['proven']} "
        f"unproven={summary['unproven']} violations={summary['violations']} "
        f"documents={summary['documents']}",
        file=stream,
    )
    for claim in report.unproven:
        reason = claim.unproven_reason or "no proving test registered"
        print(f"UNPROVEN {claim.identifier} {claim.document}:{claim.lines[0]} - {reason}", file=stream)
    for error in report.errors:
        location = f"{error.get('document', '?')}:{error.get('line', '?')}"
        print(f"VIOLATION {error['code']} {location} {error['message']}", file=stream)
    if report.ok:
        print("PASS: every registered claim is present, bound and uniquely identified", file=stream)
    else:
        print(f"FAIL: {len(report.errors)} violation(s)", file=stream)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--root", default=str(ROOT), help="repository root to check")
    parser.add_argument("--register", default=None, help="standalone JSON register to use")
    parser.add_argument("--emit-register", default=None, metavar="PATH", help="write the register as JSON and exit")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable report")
    args = parser.parse_args(argv)
    root = Path(args.root)

    try:
        register = load_register(args.register) if args.register else SEED_REGISTER
        report = check(root, register)
    except RegisterError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    if args.emit_register:
        try:
            Path(args.emit_register).write_text(
                json.dumps(register, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as exc:
            print(f"FAIL: cannot write register: {type(exc).__name__}", file=sys.stderr)
            return 2
        return 0

    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        _print_text(report, root, sys.stdout)
    return 0 if report.ok else 1


SEED_REGISTER_JSON = r"""{
  "version": 1,
  "documents": {
    "docs/QUALITY.md": {
      "claim_spans": [
        [
          124,
          124
        ],
        [
          125,
          125
        ],
        [
          126,
          126
        ],
        [
          128,
          128
        ],
        [
          129,
          129
        ],
        [
          130,
          130
        ],
        [
          131,
          131
        ],
        [
          132,
          132
        ],
        [
          133,
          133
        ],
        [
          134,
          134
        ],
        [
          137,
          137
        ],
        [
          144,
          144
        ],
        [
          157,
          157
        ],
        [
          199,
          199
        ],
        [
          201,
          201
        ]
      ]
    },
    "docs/ARCHITECTURE.md": {
      "claim_spans": [
        [
          54,
          54
        ],
        [
          55,
          55
        ],
        [
          56,
          56
        ],
        [
          57,
          57
        ],
        [
          58,
          58
        ]
      ]
    },
    "docs/ROADMAP.md": {
      "claim_spans": [
        [
          31,
          32
        ]
      ]
    }
  },
  "claims": [
    {
      "id": "quality-foss-evidence",
      "claim": "an edited licence text passing as the real one, a missing NOTICE/SBOM, an SBOM entry marked known without a verified licence",
      "document": "docs/QUALITY.md",
      "lines": [
        124,
        124
      ],
      "test": "tests/test_foss_evidence.py"
    },
    {
      "id": "quality-tools-smoke",
      "claim": "a tracked tool that does not compile (Python) or parse (shell), a CRLF shell script, a tool with neither a `__main__` guard nor a test",
      "document": "docs/QUALITY.md",
      "lines": [
        125,
        125
      ],
      "test": "tests/test_c100_tools_smoke.py"
    },
    {
      "id": "quality-conflict-markers",
      "claim": "a tracked file left behind as an unresolved merge document, including a workflow GitHub cannot parse at all",
      "document": "docs/QUALITY.md",
      "lines": [
        126,
        126
      ],
      "test": "tests/test_c100_no_conflict_markers.py"
    },
    {
      "id": "quality-pin-kind-contract",
      "claim": "a digest pasted into a table that computes a different kind, and two tables disagreeing about one file",
      "document": "docs/QUALITY.md",
      "lines": [
        128,
        128
      ],
      "test": "tests/test_c100_pin_kind_contract.py"
    },
    {
      "id": "quality-protected-asset-pins",
      "claim": "replaced, shortened or symlinked owner artwork, or an unexpected file added to a protected directory",
      "document": "docs/QUALITY.md",
      "lines": [
        129,
        129
      ],
      "test": "tests/test_protected_asset_guard.py"
    },
    {
      "id": "quality-pin-git-blob",
      "claim": "a committed blob changed for the approved manifest, eight approved PNGs, three wallpaper copies or `DockTile.qml`",
      "document": "docs/QUALITY.md",
      "lines": [
        130,
        130
      ],
      "test": "tests/test_classic_qt_source.py"
    },
    {
      "id": "quality-pin-base-visual-projection",
      "claim": "a rendered byte moving in five Classic QML panels",
      "document": "docs/QUALITY.md",
      "lines": [
        131,
        131
      ],
      "test": "tests/test_classic_status_a11y.py"
    },
    {
      "id": "quality-pin-rendered-visual",
      "claim": "geometry, colour, label or order moving below the first `visible: opened` line in the two status panels",
      "document": "docs/QUALITY.md",
      "lines": [
        132,
        132
      ],
      "test": "tests/test_nd041_native_settings_controls_wiring.py"
    },
    {
      "id": "quality-overlay-order-contract",
      "claim": "a second stacking authority: a tie, a per-file `z`, a competing rank, a third QML file with a literal rank, or an id that names no QML item",
      "document": "docs/QUALITY.md",
      "lines": [
        133,
        133
      ],
      "test": "tests/test_c100_overlay_order_source.py"
    },
    {
      "id": "quality-overlay-registry",
      "claim": "a fifth overlay, or a second declaration of stacking, outside `classicOverlayOrder()`",
      "document": "docs/QUALITY.md",
      "lines": [
        134,
        134
      ],
      "test": "tests/test_c100_overlay_registry_gate.py"
    },
    {
      "id": "quality-bug-pinning-audit",
      "claim": "a test assertion that requires the current implementation line, so the correct fix turns the suite red",
      "document": "docs/QUALITY.md",
      "lines": [
        137,
        137
      ],
      "test": "tests/test_c100_bug_pinning_audit.py"
    },
    {
      "id": "quality-shellpack-manifest-trust",
      "claim": "a manifest of the wrong shape, a path escaping the pack, a symlink, a digest or mode mismatch, an executable untrusted QML, a rollback that would delete unowned content",
      "document": "docs/QUALITY.md",
      "lines": [
        144,
        144
      ],
      "test": "tests/test_check_shell_pack.py"
    },
    {
      "id": "quality-fake-gio-fixture",
      "claim": "a desktop-id mapping or a GIO refusal changing silently, the no-GIO build launching, or the tested production source not being the pinned source",
      "document": "docs/QUALITY.md",
      "lines": [
        157,
        157
      ],
      "test": null,
      "unproven_reason": "the fixture is run by the classic-launch-fixture workflow and a shell script; no unittest module in this tree binds the sentence"
    },
    {
      "id": "quality-qt-execution-gate",
      "claim": "a registered ctest name that never ran, a skipped test, or the SafeUriOpen behaviour matrix skipping because the toolchain was absent",
      "document": "docs/QUALITY.md",
      "lines": [
        199,
        199
      ],
      "test": null,
      "unproven_reason": "the Qt toolchain runs it; tools/ci/run_qt_tests.sh is a gate script, not a unittest module this checker can bind"
    },
    {
      "id": "quality-rust-toolchain-channel",
      "claim": "compiler drift from `rust/rust-toolchain.toml`, a third-party dependency, a fmt or clippy failure, a failing test",
      "document": "docs/QUALITY.md",
      "lines": [
        201,
        201
      ],
      "test": null,
      "unproven_reason": "the pin lives in rust/rust-toolchain.toml and is enforced by the rust.yml workflow, not by a unittest module"
    },
    {
      "id": "arch-host-authority-single-use",
      "claim": "`canopy_core.window_focus_adapter.issue_host_authority()` mints an opaque `HostAuthority`; only host code can construct an adapter.",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        54,
        54
      ],
      "test": "tests/test_core_window_focus_adapter.py"
    },
    {
      "id": "arch-event-trust-boundary",
      "claim": "`canopy_core.event_trust.EventTrustBoundary` admits only pre-granted source identities, refuses oversized or malformed events with fixed tokens, and releases frozen records only on an explicit `drain()`.",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        55,
        55
      ],
      "test": "tests/test_pe034_event_trust_boundary.py"
    },
    {
      "id": "arch-shell-host-switching",
      "claim": "`canopy_core.shell_host.ShellHost` switches trusted `Presentation` adapters through prepare, activate, deactivate and dispose with a bounded audit record",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        56,
        56
      ],
      "test": "tests/test_shell_host.py"
    },
    {
      "id": "arch-registry-delegation",
      "claim": "`canopy_core.registry` discovers pack metadata from a caller-supplied root and delegates manifest validation to `tools.check_shell_pack`; it never imports, executes or installs pack code.",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        57,
        57
      ],
      "test": "tests/test_c100_core_registry.py"
    },
    {
      "id": "arch-capabilities-allowlist",
      "claim": "`canopy_core.capabilities` is a static allowlist of tested callables.",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        58,
        58
      ],
      "test": "tests/test_core_capabilities.py"
    },
    {
      "id": "arch-capability-manifest-ast",
      "claim": "`capability_manifest.verify` parses target files, rejects visual targets and unsafe paths, and never imports or executes feature code.",
      "document": "docs/ARCHITECTURE.md",
      "lines": [
        58,
        58
      ],
      "test": "tests/test_core_capability_manifest.py"
    },
    {
      "id": "roadmap-containment-source-slice",
      "claim": "The inert source slice declares a type-correct `ContainmentItem` root at source-contract scope only",
      "document": "docs/ROADMAP.md",
      "lines": [
        31,
        32
      ],
      "test": "tests/test_c100_native_containment_slice.py"
    }
  ]
}"""

SEED_REGISTER = json.loads(SEED_REGISTER_JSON)


if __name__ == "__main__":
    sys.exit(main())
