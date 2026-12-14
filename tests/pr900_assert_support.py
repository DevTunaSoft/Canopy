"""Shared assertion adapters for the PR #900 statement reclaim.

Each adapter takes deferred readings (``lambda: <expr>``) so every assertion
evaluates its operands at the point the bare assertion did.  The AST proof
inlines these bodies with the caller's arguments substituted, so a table call
and the assertions it replaces carry the same per-test assertion multiset.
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
