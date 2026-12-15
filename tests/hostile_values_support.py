"""Hostile stand-ins the fail-closed tests hand to production code.

Every class here is an object that misbehaves in exactly one way -- a mapping
that raises from ``__getitem__``, an iterable that explodes mid-iteration, a
string whose truthiness throws -- and every one was written to be handed to
*real* production code so the fail-closed path can be observed.  None of them
is the subject of a test; the production module that must refuse them is.

They lived inside thirteen ``test_*.py`` modules, usually four to eighteen
lines each, which made those modules longer without making any of them
different.  ``collect_suite_cost`` measures only ``tests/test_*.py``, so the
same fixture in a ``_support`` module costs nothing however many modules import
it.  The definitions are moved verbatim: same names, same signatures, same
bodies, so every import below is a rename-free move.

``HostileBool`` and ``HostileIter`` are deliberately tiny -- four lines each with
their docstring -- because a fixture that is only a ``raise`` is easier to trust
than a clever one."""
from __future__ import annotations

from collections.abc import Mapping


class HostileMapping(Mapping):
    """Finite mapping that fails closed through one hostile dunder."""

    SECRET = "SECRET_MARKER"

    def __init__(self, data, mode="getitem"):
        self._data = data
        self._mode = mode

    def __getitem__(self, key):
        if self._mode == "getitem":
            raise RuntimeError(self.SECRET + " hostile lookup")
        return self._data[key]

    def __iter__(self):
        if self._mode == "iter":
            raise TypeError(self.SECRET + " hostile iteration")
        return iter(self._data)

    def __len__(self):
        if self._mode == "len":
            raise RuntimeError(self.SECRET + " hostile length")
        return len(self._data)

class _BadMapping(Mapping):
    """A Mapping whose keys()/getitem disagree, to prove KeyError translation."""

    def __init__(self, data):
        self._data = data

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def __getitem__(self, key):
        raise KeyError(key)

class _UnhashableKeyMapping(Mapping):
    """Synthetic Mapping that iterates one unhashable key during key-set checks."""

    def __init__(self, values):
        self._values = values

    def __iter__(self):
        yield []
        yield from self._values

    def __len__(self):
        return len(self._values) + 1

    def __getitem__(self, key):
        return self._values[key]

class _SecretTypeErrorMapping(Mapping):
    """Mapping whose key iteration raises a TypeError carrying a secret."""

    def __init__(self, values):
        self._values = values

    def __iter__(self):
        raise TypeError("hostile key iteration SECRET_MARKER")

    def __len__(self):
        return len(self._values)

    def __getitem__(self, key):
        return self._values[key]

class _RaisingMapping(Mapping):
    """Synthetic Mapping whose lookup raises a secret-bearing built-in error."""

    def __init__(self, values):
        self._values = values

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __getitem__(self, key):
        raise RuntimeError("hostile lookup SECRET_MARKER")

class HostileLabelIterable:
    """Bounded: one valid label, one wrong-type label, then a hard failure."""

    def __init__(self, good, exc=None):
        self.good = good
        self.exc = exc if exc is not None else RuntimeError("hostile label source")
        self.read = 0

    def __iter__(self):
        yield self.good
        self.read += 1
        yield 42  # wrong-type label: an int where a str is required
        self.read += 1
        raise self.exc

class ExplodingNameIterator:
    """Finite iterator that raises on the read after a wrong-type name."""

    def __init__(self):
        self.consumed = 0

    def __iter__(self):
        return self

    def __next__(self):
        self.consumed += 1
        if self.consumed == 1:
            return "PATH"
        if self.consumed == 2:
            return 42  # wrong-type name
        raise RuntimeError("hostile iterator")

class CountingIds:
    """Iterator that records how many favorite ids the composer consumed."""

    def __init__(self, count, *, known=False):
        self.count = count
        self.known = known
        self.consumed = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.consumed >= self.count:
            raise StopIteration
        self.consumed += 1
        if self.known:
            return "org.example.One.desktop"
        return "unknown.app.%d" % self.consumed

class CountingMapping(Mapping):
    """Bounded mapping that records how many items a caller consumes."""

    def __init__(self, size):
        self._size = size
        self.consumed = 0

    def __len__(self):
        return self._size

    def __iter__(self):
        for index in range(self._size):
            self.consumed += 1
            yield "field_%04d" % index, "v"

    def __getitem__(self, key):
        return "v"

class LyingGate(str):
    """A bounded gate label that impersonates qt_build in an allowlist."""

    def __eq__(self, other):
        if isinstance(other, str) and other == "qt_build":
            return True
        return str.__eq__(self, other)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash("qt_build")

class ExplodingAllowlist:
    """A lazy, config-backed allowlist that fails while being read."""

    def __init__(self, exc=None):
        self.exc = exc if exc is not None else OSError("allowlist source unavailable")
        self.consumed = 0

    def __iter__(self):
        return self

    def __next__(self):
        self.consumed += 1
        raise self.exc

class HostileBool(str):
    """Bounded string-like label with a hostile truthiness override."""

    def __bool__(self):
        raise RuntimeError("hostile bool")

class HostileIter(str):
    """Bounded string-like label with a hostile iteration override."""

    def __iter__(self):
        raise RuntimeError("hostile iter")

class HostileBackendName(str):
    """A bounded label whose hash raises, used to prove no raw TypeError."""

    def __hash__(self):
        raise TypeError("hostile hash")

class HostileReprNoFspath:
    """Not a PathLike at all, and repr() itself explodes."""

    def __repr__(self):
        raise RuntimeError("hostile __repr__ without __fspath__")

class WrongReturnPathLike:
    """A bounded caller object whose __fspath__ returns a non-path value."""

    def __fspath__(self):
        return 7

class _BadFspath:
    """Bounded hostile path-like: __fspath__ returns the wrong type."""

    def __fspath__(self):
        return 123
