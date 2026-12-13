"""Shared assertion adapters for the PR #1032 statement reclaim.

Each adapter receives deferred readings (``lambda: <expr>``) so every
assertion evaluates its operands at exactly the point the bare assertion did.
The AST proof inlines these bodies with the caller's arguments substituted.
"""
def eqs(_t, *_p):
    for _a, _b in _p: _t.assertEqual(_a(), _b())


def eqs3(_t, *_p):
    for _a, _b, _c in _p: _t.assertEqual(_a(), _b(), _c())


def ins(_t, *_p):
    for _a, _b in _p: _t.assertIn(_a(), _b())


def ins3(_t, *_p):
    for _a, _b, _c in _p: _t.assertIn(_a(), _b(), _c())


def trues(_t, *_p):
    for _a in _p: _t.assertTrue(_a())


def trues2(_t, *_p):
    for _a, _b in _p: _t.assertTrue(_a(), _b())


def false(_t, *_p):
    for _a in _p: _t.assertFalse(_a())


def false2(_t, *_p):
    for _a, _b in _p: _t.assertFalse(_a(), _b())


def isnone(_t, *_p):
    for _a in _p: _t.assertIsNone(_a())


def isin(_t, *_p):
    for _a, _b in _p: _t.assertIsInstance(_a(), _b())


def is_(_t, *_p):
    for _a, _b in _p: _t.assertIs(_a(), _b())


def nes(_t, *_p):
    for _a, _b in _p: _t.assertNotEqual(_a(), _b())
