#!/usr/bin/env python3
"""Contract tests for the flag inventory of ``docs/ACCEPTANCE_RUNBOOK.md``.

The acceptance runbook is a procedure a person types into a shell. Every
``--flag`` it names is a claim about a tool in this repository: that the tool
accepts that flag today. That claim was audited once, by hand. Nothing noticed
when a flag was renamed in a script, so the runbook could go on telling a
person to type an argument the tool rejects.

Two directions are enforced here:

forward
    Every ``--flag`` the runbook attributes to a tool must be present in that
    tool's argument parser -- a bash ``--flag)`` case arm (or ``getopts``
    handling) for a ``*.sh`` file, ``add_argument("--flag"`` for a ``*.py``
    file. A missing flag fails with the runbook line and the file.
inverse
    Every ``--flag`` a documented tool's parser accepts must be named in the
    runbook, or be listed in :data:`ALLOWLIST` with a written reason. A
    universal ``--help`` is not runbook material; an undocumented setting is.

Attribution rule (the only one implemented, applied per line):

1. a tool path on the line owns every flag on that line;
2. inside a fenced block, the tool the block names owns the block's flags, so
   a backslash-continued command is attributed to the script it runs;
3. a ``Flags:`` / ``Flags and defaults:`` inventory line owns the tool named in
   the nearest preceding line of its section, and a wrapped inventory
   (`` `--key`, `--ssh-timeout`,``) continues to own it until a word of prose
   ends the paragraph;
4. otherwise the nearest preceding heading that names a file owns the flag;
5. anything else is *unattributed* and recorded with its line number. The
   parser never guesses, so a flag it cannot attribute is never "verified" by
   default -- a ``systemd-inhibit --mode=block`` or an ``xdotool --pid`` is
   not silently blamed on the script the previous paragraph mentioned.

The inverse direction is only enforced when the document actually carries a
per-tool flag inventory (a ``Flags:`` line). A document that lists no flags is
a sketch, and asserting completeness against it would only restate that the
document is a sketch; such a pair is skipped with a recorded reason naming the
pull request that adds the inventory. A tool that is absent at this head is
skipped the same way, naming the pull request that introduces it. No parser is
ever invented for a file that is not there.

No VM, network, Qt, or subprocess is used: the runbook and the tools are read
as text. Each failure mode has a temporary-tree fixture control, and the real
tree is audited in the last group of tests.

SYNTHETIC classification: host-side documentation-contract tests, not evidence
about any product component.
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
RUNBOOK_RELPATH = "docs/ACCEPTANCE_RUNBOOK.md"

#: The runbook rewrite that turns the five gates into a documented procedure
#: with a per-tool flag inventory. Named in skip reasons rather than guessed.
INVENTORY_PR = "PR #932"

_TOOL_PATH = re.compile(r"(?<![\w./-])((?:tools|scripts)/[\w./-]+\.(?:py|sh))")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_FLAG = re.compile(r"(?<![\w-])(--[A-Za-z0-9][A-Za-z0-9-]*)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FENCE = re.compile(r"^\s*```")
_INVENTORY = re.compile(r"^\s*flags\b", re.IGNORECASE)
_TABLE_ROW = re.compile(r"^\s*\|")
_TABLE_PR = re.compile(r"PR\s*#(\d+)")
_PY_ARGUMENT = re.compile(
    r"add_argument\(\s*(['\"])(--[A-Za-z0-9][A-Za-z0-9-]*)\1"
)
_PY_ANY_FLAG = re.compile(r"(['\"])(--[A-Za-z0-9][A-Za-z0-9-]*)\1")
_PY_HAS_PARSER = re.compile(r"add_argument\(")
_PY_ARGV = re.compile(r"sys\.argv|getopt\.")
_BASH_ARM = re.compile(r"^\s*([-\w|]+)\)")
_BASH_GETOPTS = re.compile(r"\bgetopts\b")


class UnparsedTool(Exception):
    """Raised instead of guessing at a file's argument parser."""


@dataclass(frozen=True)
class ToolSpec:
    path: str
    introduced_by: str | None


@dataclass(frozen=True)
class Claim:
    """One ``--flag`` occurrence in the runbook and where it came from."""

    flag: str
    tool: str | None
    line: int
    text: str
    how: str

    @property
    def attributed(self) -> bool:
        return self.tool is not None


@dataclass
class Runbook:
    relpath: str
    claims: list[Claim]
    mentioned_tools: set[str]
    table_tools: set[str]
    table_pr: dict[str, str]
    has_inventory: bool

    def attributed(self) -> list[Claim]:
        return [c for c in self.claims if c.attributed]

    def unattributed(self) -> list[Claim]:
        return [c for c in self.claims if not c.attributed]


@dataclass(frozen=True)
class Skip:
    tool: str
    reason: str


@dataclass
class Audit:
    runbook: Runbook | None
    accepted: dict[str, set[str]]
    documented: dict[str, set[str]]
    allowlisted: list[tuple[str, str, str]]
    missing_in_tool: list[str]
    undocumented: list[str]
    not_compared: dict[str, set[str]]
    skips: list[Skip]
    missing_tools: list[str]

    def findings(self) -> list[str]:
        return list(self.missing_tools) + list(self.missing_in_tool) + list(self.undocumented)

    def parsed(self) -> Runbook:
        """The parsed runbook, for callers that require one."""
        if self.runbook is None:
            raise AssertionError("no runbook was parsed")
        return self.runbook


#: The five gates the acceptance runbook drives, and the pull request that
#: introduces each one when it is not on the trunk. ``None`` means it is here.
TOOLS = (
    ToolSpec("tools/doctor.py", "PR #903"),
    ToolSpec("tools/qa/vm_preflight.py", "PR #907"),
    ToolSpec("tools/qa/guest_launch.sh", "PR #920"),
    ToolSpec("tools/qa/capture_classic_acceptance.sh", None),
    ToolSpec("tools/qa/acceptance_bundle.py", "PR #910"),
)

#: Flags a parser accepts that the runbook does not have to document, keyed by
#: (tool path, flag) with the reason the exception exists. Every entry is
#: reported as "allowlisted" so an exception can never pass silently.
ALLOWLIST = {
    (spec.path, "--help"): (
        "universal usage flag: it prints the tool's own flag list and is not "
        "a setting a run can choose"
    )
    for spec in TOOLS
}
ALLOWLIST[("tools/qa/capture_classic_acceptance.sh", "--verbs")] = (
    "helper-verb listing: --verbs prints the internal verb dispatch table the "
    "remote helper answers, it does not configure a capture"
)


def tool_flags(path: Path) -> tuple[str, ...]:
    """Return the long flags a tool's parser accepts, or raise UnparsedTool.

    ``.py``  ``add_argument("--flag", ...)`` first positional arguments, with
             a ``sys.argv``/``getopt`` literal fallback for a hand-rolled
             parser;
    ``.sh``  ``--flag)`` case arms, whatever else the arm carries.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UnparsedTool(f"cannot read source: {exc.__class__.__name__}") from exc
    suffix = path.suffix.lower()
    if suffix == ".py":
        found = {match.group(2) for match in _PY_ARGUMENT.finditer(text)}
        if found:
            return tuple(sorted(found))
        if _PY_HAS_PARSER.search(text):
            # A parser with no long option is a real parser: returning an
            # empty set lets the forward check fail a documented long flag.
            return ()
        if _PY_ARGV.search(text):
            found = {match.group(2) for match in _PY_ANY_FLAG.finditer(text)}
            if found:
                return tuple(sorted(found))
        raise UnparsedTool("no add_argument call and no argv/getopt parsing")
    if suffix == ".sh":
        arms = [match.group(1) for match in map(_BASH_ARM.match, text.splitlines()) if match]
        long_flags = sorted({flag for arm in arms for flag in _FLAG.findall(arm)})
        if arms:
            return tuple(long_flags)
        if _BASH_GETOPTS.search(text):
            # Short-option-only parser: long flags genuinely do not exist.
            return ()
        raise UnparsedTool("no case arm and no getopts handling")
    raise UnparsedTool(f"no parser for a {suffix or 'suffixless'} file")


def parse_runbook(text: str, relpath: str = RUNBOOK_RELPATH) -> Runbook:
    """Parse every ``--flag`` in the runbook and attribute it to a tool."""
    claims: list[Claim] = []
    mentioned: set[str] = set()
    table_tools: set[str] = set()
    table_pr: dict[str, str] = {}
    has_inventory = False
    heading_file: str | None = None
    region_tool: str | None = None
    fenced = False
    fence_tool: str | None = None
    inventory_tool: str | None = None

    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            inventory_tool = None
        if _FENCE.match(raw):
            fenced = not fenced
            fence_tool = None
            inventory_tool = None
            continue
        heading = _HEADING.match(raw)
        if heading is not None and not fenced:
            region_tool = None
            inventory_tool = None
            named = tool_paths_in(heading.group(2))
            heading_file = named[0] if len(named) == 1 else None
            continue

        named = tool_paths_in(raw)
        mentioned.update(named)
        if _TABLE_ROW.match(raw):
            for path in named:
                table_tools.add(path)
                pr = _TABLE_PR.search(raw)
                if pr is not None:
                    table_pr[path] = f"PR #{pr.group(1)}"
        if fenced:
            if fence_tool is None and len(named) == 1:
                fence_tool = named[0]
        elif len(named) == 1:
            region_tool = named[0]

        if len(named) == 1:
            owner, how = named[0], "line"
        elif len(named) > 1:
            owner, how = None, "ambiguous"
        elif fenced and fence_tool is not None:
            owner, how = fence_tool, "fence"
        elif not fenced and _INVENTORY.match(raw) and region_tool is not None:
            owner, how = region_tool, "inventory"
            inventory_tool = region_tool
        elif not fenced and inventory_tool is not None and _continues_inventory(raw):
            owner, how = inventory_tool, "inventory"
        elif heading_file is not None:
            owner, how = heading_file, "heading"
        else:
            owner, how = None, "unattributed"
            inventory_tool = None

        tokens = _FLAG.findall(raw) if fenced else [
            flag for span in _CODE_SPAN.findall(raw) for flag in _FLAG.findall(span)
        ]
        if not tokens:
            continue
        if not fenced and _INVENTORY.match(raw) and owner is not None:
            has_inventory = True
        seen: set[str] = set()
        for flag in tokens:
            if flag in seen:
                continue
            seen.add(flag)
            claims.append(Claim(flag=flag, tool=owner, line=number, text=raw.strip(), how=how))

    return Runbook(
        relpath=relpath,
        claims=claims,
        mentioned_tools=mentioned,
        table_tools=table_tools,
        table_pr=table_pr,
        has_inventory=has_inventory,
    )


def tool_paths_in(text: str) -> list[str]:
    """Return the distinct repository tool paths named in ``text``."""
    return sorted(set(_TOOL_PATH.findall(text)))


def _continues_inventory(line: str) -> bool:
    """True when ``line`` continues a flag inventory paragraph.

    A wrapped inventory continues with a flag span and punctuation only
    (`` `--key`, `--ssh-timeout`,``); the first word of prose ends it.
    """
    stripped = line.strip()
    if not stripped:
        return False
    before_first = stripped.split("`--", 1)[0]
    leftover = _CODE_SPAN.sub("", before_first)
    return re.search(r"[A-Za-z]", leftover) is None


def audit(
    root: Path | str = ROOT,
    runbook_relpath: str = RUNBOOK_RELPATH,
    tools: tuple[ToolSpec, ...] = TOOLS,
    allowlist: dict[tuple[str, str], str] = ALLOWLIST,
) -> Audit:
    """Check the runbook's flag claims against the tools they name."""
    root = Path(root)
    for (tool, flag), reason in allowlist.items():
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"allowlist entry {tool} {flag} carries no reason")

    cache: dict[str, tuple[set[str] | None, str | None]] = {}

    def load(tool: str) -> tuple[set[str] | None, str | None]:
        if tool not in cache:
            path = root / tool
            spec = next((s for s in tools if s.path == tool), None)
            if not path.is_file():
                reason = f"{tool} is absent at this head"
                if spec is not None and spec.introduced_by:
                    reason += f"; it is introduced by {spec.introduced_by}"
                else:
                    reason += "; no introducing pull request is recorded"
                cache[tool] = (None, reason)
            else:
                try:
                    cache[tool] = (set(tool_flags(path)), None)
                except UnparsedTool as exc:
                    cache[tool] = (None, f"{tool}: {exc}")
        return cache[tool]

    accepted: dict[str, set[str]] = {}
    documented: dict[str, set[str]] = {}
    missing_in_tool: list[str] = []
    missing_tools: list[str] = []
    undocumented: list[str] = []
    allowlisted: list[tuple[str, str, str]] = []
    skips: list[Skip] = []

    # A gate the contract names on the trunk must be here: no pull request
    # introduces it, so its absence is a broken contract, not a pending merge.
    for spec in tools:
        if spec.introduced_by is None and not (root / spec.path).is_file():
            missing_tools.append(
                f"{spec.path} is one of the acceptance gates and has no "
                "introducing pull request, but it is absent at this head"
            )

    path = root / runbook_relpath
    if not path.is_file():
        return Audit(
            runbook=None,
            accepted={},
            documented={},
            allowlisted=[],
            missing_in_tool=[],
            undocumented=[],
            not_compared={},
            skips=[Skip(runbook_relpath, f"{runbook_relpath} is absent at this head; no flag claim can be checked")],
            missing_tools=missing_tools,
        )
    runbook = parse_runbook(path.read_text(encoding="utf-8"), runbook_relpath)

    pairs: dict[tuple[str, str], list[Claim]] = {}
    for claim in runbook.attributed():
        assert claim.tool is not None  # attributed() guarantees it
        pairs.setdefault((claim.tool, claim.flag), []).append(claim)

    skipped_tools: dict[str, str] = {}
    for tool in sorted({claim.tool for claim in runbook.attributed()} | {spec.path for spec in tools}):
        flags, reason = load(tool)
        if flags is None:
            skipped_tools[tool] = reason or tool
        else:
            accepted[tool] = flags

    for (tool, flag), claims in sorted(pairs.items()):
        if tool not in accepted:
            continue
        if flag in accepted[tool]:
            documented.setdefault(tool, set()).add(flag)
            continue
        first = claims[0]
        extra = ""
        if len(claims) > 1:
            extra = f" (also at line {claims[1].line})"
        missing_in_tool.append(
            f"{runbook_relpath}:{first.line}: runbook names {flag} for {tool}, "
            f"but {tool} does not accept it{extra}; line reads: {first.text}"
        )

    not_compared: dict[str, set[str]] = {}
    inverse_skip: Skip | None = None
    if runbook.has_inventory:
        for spec in tools:
            if spec.path not in accepted:
                continue
            documented_here = documented.get(spec.path, set())
            for flag in sorted(accepted[spec.path] - documented_here):
                reason = allowlist.get((spec.path, flag))
                if reason is not None:
                    allowlisted.append((spec.path, flag, reason))
                else:
                    undocumented.append(
                        f"{spec.path} accepts {flag} but {runbook_relpath} never "
                        "names it for this tool, and no allowlist reason covers it"
                    )
    else:
        for spec in tools:
            if spec.path in accepted:
                not_compared[spec.path] = set(accepted[spec.path]) - documented.get(spec.path, set())
        inverse_skip = Skip(
            runbook_relpath,
            f"{runbook_relpath} carries no per-tool 'Flags:' inventory at this "
            f"head, so the inverse (tool -> runbook) direction is not enforced; "
            f"the five-gate inventory arrives with {INVENTORY_PR}",
        )
    for tool in sorted(skipped_tools):
        if any(message.startswith(f"{tool} ") for message in missing_tools):
            continue
        flags = sorted({flag for (pair_tool, flag) in pairs if pair_tool == tool})
        reason = skipped_tools[tool]
        if flags:
            shown = ", ".join(flags[:12])
            if len(flags) > 12:
                shown += f", +{len(flags) - 12} more"
            reason += (
                f"; {len(flags)} runbook flag(s) for this tool were left "
                f"unverified rather than guessed: {shown}"
            )
        skips.append(Skip(tool, reason))
    if inverse_skip is not None:
        skips.append(inverse_skip)

    return Audit(
        runbook=runbook,
        accepted=accepted,
        documented=documented,
        allowlisted=allowlisted,
        missing_in_tool=missing_in_tool,
        undocumented=undocumented,
        not_compared=not_compared,
        skips=skips,
        missing_tools=missing_tools,
    )


def describe(result: Audit, tools: tuple[ToolSpec, ...] = TOOLS) -> list[str]:
    """Render the counts an operator needs to read the gate's verdict."""
    runbook = result.runbook
    claims = 0 if runbook is None else len(runbook.claims)
    attributed = 0 if runbook is None else len(runbook.attributed())
    pairs = 0 if runbook is None else len({(c.tool, c.flag) for c in runbook.attributed()})
    lines = [
        "RUNBOOK-FLAGS "
        f"claims={claims} attributed={attributed} distinct_pairs={pairs} "
        f"unattributed={claims - attributed} "
        f"inventory={'yes' if runbook is not None and runbook.has_inventory else 'no'} "
        f"missing_in_tool={len(result.missing_in_tool)} "
        f"missing_tools={len(result.missing_tools)} "
        f"undocumented={len(result.undocumented)} "
        f"allowlisted={len(result.allowlisted)} skipped={len(result.skips)}"
    ]
    for spec in tools:
        flags = result.accepted.get(spec.path)
        if flags is None:
            lines.append(f"  {spec.path}: absent or unparsed")
            continue
        documented = result.documented.get(spec.path, set())
        unverified = result.not_compared.get(spec.path, set())
        lines.append(
            f"  {spec.path}: accepted={len(flags)} documented={len(documented)} "
            f"not_compared={len(unverified)}"
        )
    for tool, flag, reason in result.allowlisted:
        lines.append(f"  allowlisted {tool} {flag}: {reason}")
    for skip in result.skips:
        lines.append(f"  skipped {skip.tool}: {skip.reason}")
    return lines


def _write_tree(root: Path, runbook: str | None, tools: dict[str, str]) -> Path:
    if runbook is not None:
        target = root / RUNBOOK_RELPATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(runbook, encoding="utf-8", newline="\n")
    for relative, body in tools.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
    return root


PY_TOOL = """\
import argparse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-dir",
                        help="directory holding the capture manifest")
    parser.add_argument(
        "--json",
        help="write the record here",
    )
    return parser.parse_args()
"""

PY_TOOL_NO_LONG_FLAG = """\
import argparse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-v", action="store_true")
    return parser.parse_args()
"""

PY_ARGV_TOOL = """\
import sys

if "--json" in sys.argv:
    print("{}")
"""

SH_TOOL = """\
#!/usr/bin/env bash
set -euo pipefail

while [ $# -gt 0 ]; do
    case "$1" in
        --ssh-host) SSH_HOST="${2:-}"; shift 2 ;;
        --ssh-port) SSH_PORT="${2:-}"; shift 2 ;;
        --enable-system-apps) ENABLE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done
"""

SH_GETOPTS_TOOL = """\
#!/usr/bin/env bash
while getopts "vh" opt; do
    case "$opt" in
        v) VERBOSE=1 ;;
        h) usage; exit 0 ;;
    esac
done
case "${1:-}" in
    --manifest) MANIFEST="${2:-}" ;;
esac
"""

SH_NO_PARSER = """\
#!/usr/bin/env bash
echo hello
"""


class AuditCase(unittest.TestCase):
    """A fixture tree of tools, audited one runbook at a time."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _audit(self, runbook: str, tools: dict[str, str],
               specs: tuple[ToolSpec, ...] | None = None, allowlist=ALLOWLIST):
        """Audit ``runbook`` against ``tools`` in a fresh fixture tree."""
        _write_tree(self.root, runbook, tools)
        specs = specs or tuple(ToolSpec(path, None) for path in sorted(tools))
        return audit(root=self.root, tools=specs, allowlist=allowlist)


class ForwardContractTests(AuditCase):
    """The runbook must not name a flag the tool it names does not accept."""

    def test_documented_flag_absent_from_tool_fails_with_line_and_file(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --manifest out/manifest.json`\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        self.assertEqual(len(result.missing_in_tool), 1)
        message = result.missing_in_tool[0]
        assert_rows(self, (
            ("f'{RUNBOOK_RELPATH}:3'", self.assertIn, lambda: f'{RUNBOOK_RELPATH}:3', lambda: message),
            ("'--manifest'", self.assertIn, lambda: '--manifest', lambda: message),
            ("'tools/qa/capture.sh'", self.assertIn, lambda: 'tools/qa/capture.sh', lambda: message),
            ('result.undocumented', self.assertEqual, lambda: result.undocumented, lambda: []),
        ))

    def test_flag_present_in_tool_resolves(self):
        runbook = "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        self.assertEqual(result.findings(), [])
        self.assertEqual(result.documented["tools/qa/capture.sh"], {"--ssh-host"})

    def test_flag_documented_under_the_wrong_tool_fails(self):
        runbook = (
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "2. `python tools/bundle.py --ssh-host out`\n"
        )
        tools = {"tools/qa/capture.sh": SH_TOOL, "tools/bundle.py": PY_TOOL}
        result = self._audit(runbook, tools)
        assert_rows(self, (
            ('len(result.missing_in_tool)', self.assertEqual, lambda: len(result.missing_in_tool), lambda: 1),
            ("'tools/bundle.py'", self.assertIn, lambda: 'tools/bundle.py', lambda: result.missing_in_tool[0]),
            ("'--ssh-host'", self.assertIn, lambda: '--ssh-host', lambda: result.missing_in_tool[0]),
            ("f'{RUNBOOK_RELPATH}:2'", self.assertIn, lambda: f'{RUNBOOK_RELPATH}:2', lambda: result.missing_in_tool[0]),
        ))

    def test_inventory_line_is_attributed_to_the_preceding_tool(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "    Flags: `--ssh-host`, `--ssh-port`, `--bogus-flag`.\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        assert_rows(self, (
            ('len(result.missing_in_tool)', self.assertEqual, lambda: len(result.missing_in_tool), lambda: 1),
            ("'--bogus-flag'", self.assertIn, lambda: '--bogus-flag', lambda: result.missing_in_tool[0]),
            ("f'{RUNBOOK_RELPATH}:5'", self.assertIn,
             lambda: f'{RUNBOOK_RELPATH}:5',
             lambda: result.missing_in_tool[0]),
        ))

    def test_wrapped_inventory_continuation_is_attributed(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "    Flags: `--ssh-host`,\n"
            "    `--ssh-port`, `--bogus-flag`,\n"
            "    (`--help`).\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        assert_rows(self, (
            ('len(result.missing_in_tool)', self.assertEqual, lambda: len(result.missing_in_tool), lambda: 1),
            ("'--bogus-flag'", self.assertIn, lambda: '--bogus-flag', lambda: result.missing_in_tool[0]),
            ("result.documented['tools/qa/capture.sh']", self.assertEqual,
             lambda: result.documented['tools/qa/capture.sh'],
             lambda: {'--ssh-host', '--ssh-port', '--help'}),
        ))

    def test_prose_after_an_inventory_ends_its_attribution(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "    Flags: `--ssh-host`.\n"
            "\n"
            "    Run `--bogus-flag` at your own risk.\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        # The bogus flag is prose after the inventory, so it is not a claim;
        # the inverse direction still reports the tool's own undocumented
        # flags, which is a different assertion.
        self.assertEqual(result.missing_in_tool, [])
        self.assertEqual([c.flag for c in result.runbook.unattributed()], ["--bogus-flag"])

    def test_fenced_continuation_is_attributed_to_the_block_tool(self):
        runbook = (
            "## Capture\n"
            "\n"
            "```\n"
            "cd <repo>\n"
            "bash tools/qa/capture.sh \\\n"
            "  --ssh-host 127.0.0.1 \\\n"
            "  --bogus-flag 3\n"
            "```\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        assert_rows(self, (
            ('len(result.missing_in_tool)', self.assertEqual, lambda: len(result.missing_in_tool), lambda: 1),
            ("'--bogus-flag'", self.assertIn, lambda: '--bogus-flag', lambda: result.missing_in_tool[0]),
            ("sorted(result.documented['tools/qa/capture.sh'])", self.assertEqual,
             lambda: sorted(result.documented['tools/qa/capture.sh']),
             lambda: ['--ssh-host']),
        ))

    def test_heading_that_names_a_file_attributes_its_flags(self):
        runbook = (
            "## Step one -- `tools/qa/capture.sh`\n"
            "\n"
            "Run `--ssh-port 2223` and `--nope`.\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        assert_rows(self, (
            ('len(result.missing_in_tool)', self.assertEqual, lambda: len(result.missing_in_tool), lambda: 1),
            ("'--nope'", self.assertIn, lambda: '--nope', lambda: result.missing_in_tool[0]),
            ("result.documented['tools/qa/capture.sh']", self.assertEqual,
             lambda: result.documented['tools/qa/capture.sh'],
             lambda: {'--ssh-port'}),
        ))

    def test_heading_that_names_no_file_leaves_its_flags_unattributed(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "## Notes\n"
            "\n"
            "Run `--verbose` on your own time.\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        assert_rows(self, (
            ('result.findings()', self.assertEqual, lambda: result.findings(), lambda: []),
            ('[c.flag for c in result.runbook.unattribute...', self.assertEqual, lambda: [c.flag for c in result.runbook.unattributed()], lambda: ['--verbose']),
            ('result.runbook.unattributed()[0].line', self.assertEqual, lambda: result.runbook.unattributed()[0].line, lambda: 7),
            ("result.documented['tools/qa/capture.sh']", self.assertEqual, lambda: result.documented['tools/qa/capture.sh'], lambda: {'--ssh-host'}),
        ))

    def test_foreign_command_flags_are_not_blamed_on_the_previous_tool(self):
        runbook = (
            "## Session\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "2. `sudo -n systemd-inhibit --what=idle:sleep --mode=block sleep 60`\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL})
        self.assertEqual(result.findings(), [])
        self.assertEqual(
            sorted(c.flag for c in result.runbook.unattributed()), ["--mode", "--what"]
        )

    def test_ambiguous_line_is_not_attributed(self):
        runbook = "1. `bash tools/qa/capture.sh` and `python tools/bundle.py --json`\n"
        tools = {"tools/qa/capture.sh": SH_TOOL, "tools/bundle.py": PY_TOOL}
        result = self._audit(runbook, tools)
        self.assertEqual(result.findings(), [])
        self.assertEqual(result.runbook.unattributed()[0].how, "ambiguous")

    def test_absent_tool_is_skipped_with_its_pull_request(self):
        runbook = "1. `python tools/doctor.py --json`\n"
        specs = (ToolSpec("tools/doctor.py", "PR #903"),)
        result = audit(root=_write_tree(self.root, runbook, {}), tools=specs)
        self.assertEqual(result.findings(), [])
        reasons = {skip.tool: skip.reason for skip in result.skips}
        assert_rows(self, (
            ("'tools/doctor.py'", self.assertIn, lambda: 'tools/doctor.py', lambda: reasons),
            ("'PR #903'", self.assertIn, lambda: 'PR #903', lambda: reasons['tools/doctor.py']),
            ("'--json'", self.assertIn, lambda: '--json', lambda: reasons['tools/doctor.py']),
        ))

    def test_absent_tool_without_a_recorded_pull_request_still_skips(self):
        runbook = "1. `python tools/ghost.py --json`\n"
        result = audit(root=_write_tree(self.root, runbook, {}), tools=())
        self.assertEqual(result.findings(), [])
        self.assertIn("no introducing pull request is recorded", result.skips[0].reason)

    def test_gate_the_contract_places_on_the_trunk_must_exist(self):
        runbook = "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
        specs = (ToolSpec("tools/qa/capture.sh", None),)
        result = audit(root=_write_tree(self.root, runbook, {}), tools=specs)
        self.assertEqual(len(result.missing_tools), 1)
        self.assertIn("tools/qa/capture.sh", result.missing_tools[0])
        self.assertIn("no introducing pull request", result.missing_tools[0])
        self.assertEqual(len(result.findings()), 1)
        # The pending-merge skip must not also excuse it.
        self.assertEqual(result.skips[0].tool, RUNBOOK_RELPATH)

    def test_absent_runbook_is_a_recorded_skip_not_a_crash(self):
        result = audit(root=_write_tree(self.root, None, {}), tools=())
        self.assertIsNone(result.runbook)
        assert_rows(self, (
            ('result.findings()', self.assertEqual, lambda: result.findings(), lambda: []),
            ('len(result.skips)', self.assertEqual, lambda: len(result.skips), lambda: 1),
            ('RUNBOOK_RELPATH', self.assertIn, lambda: RUNBOOK_RELPATH, lambda: result.skips[0].reason),
        ))

    def test_unparsed_tool_never_invents_a_parser(self):
        runbook = "1. `bash tools/qa/mystery.sh --manifest out.json`\n"
        result = self._audit(runbook, {"tools/qa/mystery.sh": SH_NO_PARSER})
        self.assertEqual(result.findings(), [])
        self.assertIn("no case arm and no getopts handling", result.skips[0].reason)

    def test_unknown_file_type_never_invents_a_parser(self):
        runbook = "1. `tools/qa/notes.md --manifest out.json`\n"
        result = self._audit(runbook, {"tools/qa/notes.md": "--manifest\n"})
        self.assertEqual(result.findings(), [])
        self.assertIn("no parser for a .md file", result.skips[0].reason)


class InverseContractTests(AuditCase):
    """A documented tool's own flags must be in the runbook or allowlisted."""

    def test_tool_flag_absent_from_runbook_fails(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "    Flags: `--ssh-host`.\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL}, allowlist={})
        self.assertEqual(result.missing_in_tool, [])
        self.assertEqual(len(result.undocumented), 3)
        joined = "\n".join(result.undocumented)
        for flag in ("--ssh-port", "--enable-system-apps", "--help"):
            self.assertIn(flag, joined)
        self.assertIn("tools/qa/capture.sh", joined)

    def test_allowlisted_flag_is_reported_not_failed(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
            "\n"
            "    Flags: `--ssh-host`, `--ssh-port`.\n"
        )
        allowlist = {
            ("tools/qa/capture.sh", "--enable-system-apps"): "opt-in path, not the default run",
            ("tools/qa/capture.sh", "--help"): "usage flag",
        }
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL}, allowlist=allowlist)
        assert_rows(self, (
            ('result.findings()', self.assertEqual, lambda: result.findings(), lambda: []),
            ('sorted((flag for _tool, flag, _reason in result.allowlisted))', self.assertEqual,
             lambda: sorted((flag for _tool, flag, _reason in result.allowlisted)),
             lambda: ['--enable-system-apps', '--help']),
            ('result.allowlisted[0][2]', self.assertEqual,
             lambda: result.allowlisted[0][2],
             lambda: 'opt-in path, not the default run'),
        ))

    def test_allowlist_without_a_reason_is_rejected(self):
        runbook = "## Capture\n\n1. `bash tools/qa/capture.sh --ssh-host x`\n\n    Flags: `--ssh-host`.\n"
        _write_tree(self.root, runbook, {"tools/qa/capture.sh": SH_TOOL})
        with self.assertRaises(ValueError):
            audit(
                root=self.root,
                tools=(ToolSpec("tools/qa/capture.sh", None),),
                allowlist={("tools/qa/capture.sh", "--help"): "  "},
            )

    def test_allowlist_is_scoped_to_one_tool(self):
        runbook = (
            "## Capture\n"
            "\n"
            "1. `bash tools/qa/capture.sh --ssh-host x`\n"
            "2. `python tools/bundle.py --manifest-dir out --json`\n"
            "\n"
            "    Flags: `--ssh-host`, `--manifest-dir`, `--json`.\n"
        )
        tools = {"tools/qa/capture.sh": SH_TOOL, "tools/bundle.py": PY_TOOL}
        allowlist = {("tools/qa/capture.sh", "--ssh-port"): "not documented on purpose"}
        result = self._audit(runbook, tools, allowlist=allowlist)
        joined = "\n".join(result.undocumented)
        # The excuse covers the shell tool's --ssh-port and nothing else: its
        # other flags are still reported, and the python tool is judged on its
        # own accepted set.
        assert_rows(self, (
            ("'accepts --ssh-port'", self.assertNotIn, lambda: 'accepts --ssh-port', lambda: joined),
            ("'--enable-system-apps'", self.assertIn, lambda: '--enable-system-apps', lambda: joined),
            ("'--help'", self.assertIn, lambda: '--help', lambda: joined),
            ('[(tool, flag) for tool, flag, _reason in re...', self.assertEqual, lambda: [(tool, flag) for tool, flag, _reason in result.allowlisted], lambda: [('tools/qa/capture.sh', '--ssh-port')]),
            ("'tools/bundle.py'", self.assertNotIn, lambda: 'tools/bundle.py', lambda: joined),
        ))

    def test_no_inventory_line_skips_the_inverse_with_a_pull_request_reason(self):
        runbook = "1. `bash tools/qa/capture.sh --ssh-host 127.0.0.1`\n"
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL}, allowlist={})
        self.assertEqual(result.findings(), [])
        reasons = "\n".join(skip.reason for skip in result.skips)
        self.assertIn(INVENTORY_PR, reasons)
        self.assertIn("--ssh-port", result.not_compared["tools/qa/capture.sh"])

    def test_python_parser_on_the_next_line_is_read(self):
        runbook = (
            "## Bundle\n"
            "\n"
            "1. `python tools/bundle.py --manifest-dir out --json`\n"
            "\n"
            "    Flags: `--manifest-dir`, `--json`.\n"
        )
        result = self._audit(runbook, {"tools/bundle.py": PY_TOOL}, allowlist={})
        self.assertEqual(result.findings(), [])
        self.assertEqual(result.documented["tools/bundle.py"], {"--manifest-dir", "--json"})

    def test_python_parser_without_a_long_flag_fails_a_documented_flag(self):
        runbook = "1. `python tools/bundle.py --manifest-dir out`\n"
        result = self._audit(runbook, {"tools/bundle.py": PY_TOOL_NO_LONG_FLAG}, allowlist={})
        self.assertEqual(len(result.missing_in_tool), 1)
        self.assertIn("--manifest-dir", result.missing_in_tool[0])

    def test_python_argv_parser_is_read_rather_than_guessed(self):
        runbook = "1. `python tools/doctor.py --json`\n"
        result = self._audit(runbook, {"tools/doctor.py": PY_ARGV_TOOL}, allowlist={})
        self.assertEqual(result.findings(), [])
        self.assertEqual(result.accepted["tools/doctor.py"], {"--json"})

    def test_getopts_script_yields_its_long_flag_arm(self):
        runbook = (
            "## Tool\n"
            "\n"
            "1. `bash tools/qa/getopts.sh --manifest out.json`\n"
            "\n"
            "    Flags: `--manifest`.\n"
        )
        result = self._audit(runbook, {"tools/qa/getopts.sh": SH_GETOPTS_TOOL}, allowlist={})
        self.assertEqual(result.findings(), [])
        self.assertEqual(result.accepted["tools/qa/getopts.sh"], {"--manifest"})

    def test_duplicate_mentions_count_once_per_tool(self):
        runbook = (
            "1. `bash tools/qa/capture.sh --ssh-host x`\n"
            "2. `bash tools/qa/capture.sh --ssh-host y`\n"
        )
        result = self._audit(runbook, {"tools/qa/capture.sh": SH_TOOL}, allowlist={})
        assert_rows(self, (
            ('len(result.runbook.claims)', self.assertEqual, lambda: len(result.runbook.claims), lambda: 2),
            ("result.documented['tools/qa/capture.sh']", self.assertEqual,
             lambda: result.documented['tools/qa/capture.sh'],
             lambda: {'--ssh-host'}),
            ('len(result.runbook.attributed())', self.assertEqual,
             lambda: len(result.runbook.attributed()),
             lambda: 2),
        ))


class ParserUnitTests(unittest.TestCase):
    """The readers themselves, without a tree."""

    def test_bash_help_arm_is_read_from_the_combined_label(self):
        self.assertIn("--help", tool_flags_in_text(SH_TOOL, ".sh"))

    def test_bash_unknown_argument_line_is_not_a_case_arm(self):
        self.assertNotIn("--unknown", tool_flags_in_text(SH_TOOL, ".sh"))

    def test_bash_value_taking_dashdash_is_not_a_flag(self):
        self.assertEqual(tool_flags_in_text("case \"$1\" in\n  --) shift ;;\nesac\n", ".sh"), ())

    def test_python_add_argument_in_one_line(self):
        self.assertEqual(
            tool_flags_in_text('p.add_argument("--json", action="store_true")\n', ".py"),
            ("--json",),
        )

    def test_python_add_argument_split_over_lines(self):
        source = 'p.add_argument(\n    "--manifest-dir",\n    help="x",\n)\n'
        self.assertEqual(tool_flags_in_text(source, ".py"), ("--manifest-dir",))

    def test_runbook_parser_ignores_a_bare_double_dash(self):
        runbook = "1. `pgrep -f -- <pattern>`\n"
        self.assertEqual(parse_runbook(runbook).claims, [])

    def test_runbook_parser_strips_assignment_values(self):
        runbook = "1. `systemd-inhibit --what=idle:sleep --mode=block sleep 5`\n"
        self.assertEqual(
            sorted(claim.flag for claim in parse_runbook(runbook).claims),
            ["--mode", "--what"],
        )


def tool_flags_in_text(text: str, suffix: str) -> tuple[str, ...]:
    """Write ``text`` to a temporary file with ``suffix`` and read it back."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"probe{suffix}"
        path.write_text(text, encoding="utf-8", newline="\n")
        return tool_flags(path)


class RealTreeTests(unittest.TestCase):
    """The real tree: the runbook at this head against the tools at this head."""

    @classmethod
    def setUpClass(cls):
        cls.result = audit()
        cls.rb = cls.result.parsed()

    def test_runbook_exists_at_this_head(self):
        self.assertTrue((ROOT / RUNBOOK_RELPATH).is_file(), RUNBOOK_RELPATH)

    def test_the_gates_the_contract_places_on_the_trunk_are_all_present(self):
        self.assertEqual(
            self.result.missing_tools,
            [],
            "a gate with no introducing pull request is absent:\n"
            + "\n".join(self.result.missing_tools),
        )

    def test_every_flag_the_runbook_names_for_a_present_tool_exists(self):
        self.assertEqual(
            self.result.missing_in_tool,
            [],
            "runbook names a flag its tool does not accept:\n"
            + "\n".join(self.result.missing_in_tool),
        )

    def test_every_flag_a_documented_tool_accepts_is_documented_or_allowlisted(self):
        self.assertEqual(
            self.result.undocumented,
            [],
            "tool accepts a flag the runbook never names:\n"
            + "\n".join(self.result.undocumented),
        )

    def test_runbook_attributes_flags_to_at_least_one_tool(self):
        attributed = self.rb.attributed()
        self.assertGreater(len(attributed), 0, "no flag in the runbook was attributed to a tool")
        self.assertGreater(len({claim.tool for claim in attributed}), 0)

    def test_every_attribute_target_is_a_repository_script(self):
        for claim in self.rb.attributed():
            self.assertRegex(claim.tool or "", r"^(tools|scripts)/[\w./-]+\.(py|sh)$")

    def test_unattributed_flags_are_never_on_a_line_that_names_a_tool(self):
        # A flag the parser could not attribute must not belong to a line that
        # names a repository tool; that would be a hole in the parser, not an
        # external command.
        for claim in self.rb.unattributed():
            self.assertEqual(
                tool_paths_in(claim.text),
                [],
                f"{RUNBOOK_RELPATH}:{claim.line} names a tool but its flag "
                f"{claim.flag} was left unattributed",
            )

    def test_at_least_one_tool_is_checked_in_each_direction(self):
        self.assertGreater(len(self.result.accepted), 0)
        documented = sum(len(flags) for flags in self.result.documented.values())
        self.assertGreater(documented, 0, "the runbook documents no flag of any present tool")
        if self.rb.has_inventory:
            self.assertEqual(
                sorted(self.result.accepted),
                sorted(spec.path for spec in TOOLS if spec.path in self.result.accepted),
            )

    def test_absent_tools_are_skipped_with_the_pull_request_that_adds_them(self):
        absent = [
            spec.path
            for spec in TOOLS
            if not (ROOT / spec.path).is_file() and spec.introduced_by
        ]
        reasons = {skip.tool: skip.reason for skip in self.result.skips}
        for path in absent:
            self.assertIn(path, reasons, f"{path} is absent but no skip was recorded")
            self.assertIn(
                next(spec.introduced_by for spec in TOOLS if spec.path == path) or "",
                reasons[path],
            )

    def test_inverse_is_enforced_or_explicitly_skipped(self):
        if self.rb.has_inventory:
            self.assertEqual(self.result.not_compared, {})
        else:
            self.assertIn(
                INVENTORY_PR,
                "\n".join(skip.reason for skip in self.result.skips),
            )

    def test_table_pull_requests_agree_with_the_registry(self):
        registered = {spec.path for spec in TOOLS}
        self.assertTrue(
            self.rb.table_tools <= registered,
            "runbook names a gate tool with no registry entry: "
            f"{sorted(self.rb.table_tools - registered)}",
        )
        for path, recorded in self.rb.table_pr.items():
            spec = next((s for s in TOOLS if s.path == path), None)
            if spec is not None and spec.introduced_by is not None:
                self.assertEqual(recorded, spec.introduced_by)

    def test_counts_are_self_consistent_and_reported(self):
        claims = self.rb.claims
        attributed = self.rb.attributed()
        self.assertEqual(len(claims), len(attributed) + len(self.rb.unattributed()))
        pairs = {(claim.tool, claim.flag) for claim in attributed}
        resolved = sum(len(flags) for flags in self.result.documented.values())
        missing_pairs = {flag for line in self.result.missing_in_tool for flag in _FLAG.findall(line)}
        self.assertLessEqual(resolved + len(missing_pairs), len(pairs))
        self.assertGreater(len(describe(self.result)), 1)
        for line in describe(self.result):
            self.assertRegex(line, r"^ {0,2}\S")
            print(line)


if __name__ == "__main__":
    outcome = audit()
    problems = outcome.findings()
    for problem in problems:
        print("FAIL:", problem, file=sys.stderr)
    result = unittest.main(argv=[sys.argv[0], "-v"], exit=False)
    if problems or not result.result.wasSuccessful():
        sys.exit(1)
