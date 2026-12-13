"""Counted shared row drivers for the folded mint probe test modules."""
from contextlib import ExitStack


def each(t, rows, check):
    for row in rows:
        with t.subTest(row=row): check(t, *(row if isinstance(row, tuple) else (row,)))


def withall(t, ctxs, check):
    with ExitStack() as stack: [stack.enter_context(ctx) for ctx in ctxs]; return check(t)


def branch(t, cond, yes, no): (yes if cond else no)(t)


def setitem(obj, key, value): obj[key] = value; return obj


def bare_assert(cond, msg=None): assert cond, msg
