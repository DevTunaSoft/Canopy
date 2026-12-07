"""The compiled window tables must carry every token the launch table implies.

``SystemAppLauncher.cpp`` is what the dock may start; ``main.cpp`` decides
which live window belongs to a tile from the ``WM_CLASS`` class half and the
``/proc/<pid>/exe`` basename. Both are compiled, so the shell cannot read the
Python derivation at run time: its two ``AppToken`` tables are the derivation,
restated by hand. A missing token is a window the user can see and the shell
calls ``not_found`` -- the measured Elisa defect (``WM_CLASS`` class half
``elisa``) whose absence from ``kClassTokens`` left Music unattributable.

Tokens are derived here from the compiled launch table with this module's own
parser, not from any Python mirror, so a bug in a mirror cannot vouch for
itself. Both directions: every id's class and executable token is present and
points at its own tile, and no table entry names a token that no id -- or the
declared packaging-alias table -- explains. Category words are excluded exactly
as the observer module excludes them.
"""
import re
import unittest
from pathlib import Path

from canopy_features.windows import x11_client_list as declared

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
SUFFIX = ".desktop"
# A window classed `terminal` is not necessarily the Terminal tile.
GENERIC = frozenset(("calendar", "settings", "terminal"))

_LABEL_BLOCK = re.compile(
    r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{(.*?)\}', re.S)
_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')
_TOKEN_ENTRY = re.compile(r'\{"([^"]+)",\s*"([A-Za-z]+)"\}')
_LINE_COMMENT = re.compile(r"//[^\n]*")


def _source(name: str) -> str:
    text = (CLASSIC / name).read_text(encoding="utf-8")
    return _LINE_COMMENT.sub("", text)


def _ids() -> dict:
    """``{label: (desktop id, ...)}`` from the compiled launch table."""
    return {label: tuple(_ID_LITERAL.findall(block))
            for label, block in _LABEL_BLOCK.findall(_source("SystemAppLauncher.cpp"))}


def _compiled(name: str) -> dict:
    """``{token: frozenset(labels)}`` from one ``main.cpp`` AppToken table."""
    match = re.search(r"static const AppToken %s\[\] = \{(.*?)\n\};"
                      % re.escape(name), _source("main.cpp"), re.S)
    if match is None:
        raise AssertionError("main.cpp no longer declares " + name)
    table = {}
    for token, label in _TOKEN_ENTRY.findall(match.group(1)):
        table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


def _class_tokens(desktop_id: str) -> list:
    base = desktop_id[: -len(SUFFIX)].lower()
    tokens = [base]
    if base.rsplit(".", 1)[-1] != base:
        tokens.append(base.rsplit(".", 1)[-1])
    if "_" in base:
        tokens.extend(part for part in base.split("_") if part)
    return tokens


def _executable_tokens(desktop_id: str) -> list:
    tail = desktop_id[: -len(SUFFIX)].lower().rsplit(".", 1)[-1]
    tokens = [tail]
    if "_" in tail:
        tokens.extend(part for part in tail.split("_") if part)
    return tokens


DERIVATIONS = {"kClassTokens": _class_tokens, "kExecutableTokens": _executable_tokens}


def _derived(derive) -> dict:
    """``{token: frozenset(labels)}`` an id table implies, aliases excluded."""
    table = {}
    for label, ids in _ids().items():
        for desktop_id in ids:
            for token in derive(desktop_id):
                if token not in GENERIC:
                    table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


def _aliases() -> dict:
    """``{alias token: frozenset(labels)}`` through the id each alias is for."""
    table = {}
    for label, ids in _ids().items():
        for desktop_id in ids:
            for token in declared.PACKAGING_ALIASES.get(desktop_id, ()):
                table.setdefault(token, set()).add(label)
    return {token: frozenset(labels) for token, labels in table.items()}


class CompiledTokenParityTests(unittest.TestCase):
    def test_every_id_token_is_in_the_compiled_table(self):
        for name, derive in DERIVATIONS.items():
            compiled = _compiled(name)
            for token, labels in sorted(_derived(derive).items()):
                with self.subTest(table=name, token=token):
                    self.assertEqual(compiled.get(token), labels,
                                     "%s lacks %r for %s" % (name, token, sorted(labels)))

    def test_no_compiled_token_is_undeclared(self):
        aliases = _aliases()
        for name, derive in DERIVATIONS.items():
            derived = _derived(derive)
            for token, labels in sorted(_compiled(name).items()):
                with self.subTest(table=name, token=token):
                    expected = derived.get(token) or aliases.get(token)
                    self.assertIsNotNone(
                        expected, "%s carries %r, which no id explains" % (name, token))
                    self.assertEqual(labels, expected)


class MeasuredPropertyBytesTests(unittest.TestCase):
    """The bytes measured on the guest, as the tables must read them."""

    def test_elisa_and_the_thunderbird_snap_stem(self):
        classes = _compiled("kClassTokens")
        executables = _compiled("kExecutableTokens")
        music = frozenset(("Music",))
        for token in ("elisa", "org.kde.elisa"):
            self.assertEqual(classes.get(token), music)
        self.assertEqual(executables.get("elisa"), music)
        self.assertEqual(classes.get("thunderbird_thunderbird"),
                         frozenset(("Mail",)))


if __name__ == "__main__":
    unittest.main()
