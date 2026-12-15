"""A content-addressed object cache for the C++ probes the suite builds.

Why this exists
---------------
Sixteen test modules build a small C++ program with the local Qt toolchain
before they can test anything.  Each one writes the sources into a fresh
``tempfile`` tree, so every run recompiles code that has not changed -- and a
Qt-linked translation unit costs tens of seconds.  The suite's measured
compiler time is the sum of that work, repeated per run.

What is cached, and why it is the object and not the binary
-----------------------------------------------------------
Only *object files* are cached.  The final link runs every time, with the
caller's own command line.  That is deliberate: a cached binary would inherit a
second question ("are the libraries the same?") that the linker answers
authoritatively on every build.  Caching the object leaves exactly one cached
claim -- "these bytes, with these flags, from this compiler, produce this
object" -- and the linker keeps answering everything else.

The key
-------
``sha256`` over:

* the schema tag,
* the *bytes* of the compiler that answers for this build (the driver, the
  ``cc1plus`` it names and the ``ld`` it names), so a toolchain upgrade misses,
* every compile flag, in order, with the output path removed,
* the compiler's own preprocessed view of the source: ``-E -P``.

That last entry is the whole point.  The preprocessor output *is* what the
compiler sees: every header, every ``-D``, every conditional and every macro
expansion is already folded into it.  There is no dependency list to forget to
update, so a header edit cannot be missed, and an edit to the probe source
changes the key by construction.  ``-P`` drops line markers so the key does not
contain the throw-away temp directory; any use of ``__FILE__`` or ``#line``
still shows the path in the output, which can only ever cause a *miss*.

Except that it does contain it: a probe's logging helper expands ``__FILE__``
into the object, so the same source built in two temp directories preprocesses
to two different texts.  Both the preprocessor run and the compile therefore
carry ``-ffile-prefix-map=<build dir>=/canopy-probe``, which is why a second run
can hit at all -- and why the object it restores is byte-identical to the one
this run would have produced.  The map flags are not part of the key: they are
a function of the directory, which is exactly the input being normalised away.

Failure is never cached: an object is stored only after the compiler exited 0.
A miss compiles from scratch and the caller's failure message is the compiler's
own, so a probe whose subject is "this source compiles" still fails on a warm
cache when the source does not compile.

The cache is off when ``CANOPY_PROBE_CACHE`` is ``0``/``off``/``false``, and its
directory is ``CANOPY_PROBE_CACHE_DIR`` when set, else ``build/probe-cache``
(git-ignored, and the same ``build/`` root the Qt evidence job already caches),
falling back to the system temp directory when the repository is read-only.
Set ``CANOPY_PROBE_CACHE_LOG`` to a path to get one JSON line per decision --
hit, miss and store -- which is what the evidence in the PR is read from.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

try:
    from tests.load_safety import HANG_GUARD_SECONDS, ChildWentSilent, run_guarded
except ImportError:  # direct execution: tests/ itself is on sys.path
    from load_safety import HANG_GUARD_SECONDS, ChildWentSilent, run_guarded

#: Bumped when a key input or the stored layout changes.  A schema change must
#: never be able to read an entry written by an older key.
SCHEMA = "canopy-probe-object-cache/2"

#: Source suffixes a one-shot probe link line can carry.
SOURCE_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".c++", ".C", ".m", ".mm"})

#: Flags that only the link step reads.  They are dropped from the ``-c``
#: compile that produces the cached object and kept on the link that follows.
LINK_ONLY_PREFIXES = ("-l", "-L", "-Wl,", "-static", "-shared", "-rdynamic",
                      "-Wl")
LINK_ONLY_FLAGS = frozenset({"-shared", "-static", "-rdynamic", "-s",
                             "-pthread-static"})

_DISABLED = {"0", "off", "false", "no", "none"}

_IDENTITY_CACHE: dict[tuple, str | None] = {}


# ---------------------------------------------------------------------------
# where the cache lives
# ---------------------------------------------------------------------------


def cache_root() -> Path | None:
    """The cache directory, or None when caching is switched off."""
    if os.environ.get("CANOPY_PROBE_CACHE", "").strip().lower() in _DISABLED:
        return None
    override = os.environ.get("CANOPY_PROBE_CACHE_DIR", "").strip()
    candidates = [Path(override)] if override else []
    candidates.append(Path(__file__).resolve().parents[1] / "build" / "probe-cache")
    candidates.append(Path(tempfile.gettempdir()) / "canopy-probe-cache")
    for root in candidates:
        try:
            (root / "objects").mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        return root
    return None


def _log(event: dict) -> None:
    path = os.environ.get("CANOPY_PROBE_CACHE_LOG", "").strip()
    if not path:
        return
    event = dict(event)
    event.setdefault("at", round(time.time(), 3))
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# key inputs
# ---------------------------------------------------------------------------


def _sha_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()
    except OSError:
        return None


def _named_program(compiler: str, name: str, env) -> Path | None:
    """The program the driver would actually run for *name*, as a file path."""
    try:
        answer = run_guarded([compiler, "-print-prog-name=" + name], env=env)
    except ChildWentSilent:
        return None
    if answer.returncode != 0:
        return None
    text = answer.stdout.strip()
    if not text:
        return None
    candidate = Path(text)
    if candidate.is_file():
        return candidate
    beside = Path(compiler).resolve().parent / candidate.name
    return beside if beside.is_file() else None


def compiler_identity(compiler: str, env=None) -> str | None:
    """A digest of the binaries that decide this build's output.

    Driver, ``cc1plus`` and ``ld`` -- a driver replaced under the same path, or
    a backend swapped beside it, is a different compiler and must miss.  Returns
    None when any of them cannot be read, which makes the build uncacheable
    rather than guessed at.
    """
    compiler_path = Path(str(compiler))
    try:
        stat = compiler_path.stat()
        stamp = (str(compiler_path.resolve()), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return None
    cached = _IDENTITY_CACHE.get(stamp)
    if cached is not None:
        return cached

    digest = hashlib.sha256()
    digest.update(SCHEMA.encode())
    for part in (compiler_path, _named_program(str(compiler_path), "cc1plus", env),
                 _named_program(str(compiler_path), "ld", env)):
        if part is None:
            _IDENTITY_CACHE[stamp] = None
            return None
        name = _sha_file(part)
        if name is None:
            _IDENTITY_CACHE[stamp] = None
            return None
        digest.update(b"\0" + str(part.name).encode("utf-8", "surrogateescape"))
        digest.update(b"\0" + name.encode())
    value = digest.hexdigest()
    _IDENTITY_CACHE[stamp] = value
    return value


def preprocessed_digest(compiler, flags, source: Path, *, cwd, env) -> str | None:
    """``sha256`` of the compiler's own preprocessed view of *source*.

    ``-E -P``: expand everything, emit no line markers.  This is the compiler's
    input, so anything that changes what it compiles changes this digest.
    """
    argv = [str(compiler), *[str(flag) for flag in flags], "-E", "-P", str(source)]
    try:
        answer = run_guarded(argv, cwd=cwd, env=env, encoding="utf-8",
                             errors="surrogateescape",
                             silence_seconds=HANG_GUARD_SECONDS)
    except ChildWentSilent:
        return None
    if answer.returncode != 0:
        return None
    return hashlib.sha256(
        answer.stdout.encode("utf-8", "surrogateescape")).hexdigest()


def object_key(identity: str, flags, source_digest: str) -> str:
    digest = hashlib.sha256()
    digest.update(SCHEMA.encode())
    for part in (identity, source_digest):
        digest.update(b"\0" + part.encode())
    for flag in flags:
        digest.update(b"\0" + str(flag).encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def prefix_maps(cwd, sources) -> list[str]:
    """``-ffile-prefix-map`` flags that make a build independent of its path.

    A probe's logging helper expands ``__FILE__`` into the object, so the same
    source built in two throw-away directories produces two different objects
    and two different preprocessor digests.  Mapping the build directory to one
    fixed token removes the only per-run input there is: what is left is the
    source, the headers and the flags.  That is what makes a second run able to
    hit at all, and it is also what makes the cached object byte-identical to
    the one this run would have built.
    """
    directories = set()
    if cwd:
        directories.add(Path(str(cwd)).resolve())
    for source in sources:
        directories.add(Path(str(source)).resolve().parent)
    return ["-ffile-prefix-map=%s=/canopy-probe"
            % str(directory).replace("\\", "/")
            for directory in sorted(str(item) for item in directories)]


# ---------------------------------------------------------------------------
# the command line, split into what to compile and what to link
# ---------------------------------------------------------------------------


def _is_source(argument) -> bool:
    text = str(argument)
    return Path(text).suffix in SOURCE_SUFFIXES


def _is_link_only(argument) -> bool:
    text = str(argument)
    return text in LINK_ONLY_FLAGS or text.startswith(LINK_ONLY_PREFIXES)


def split_command(command):
    """``(compiler, sources, output, compile_flags, link_only_flags)``.

    Returns None when the line is not a one-shot build the cache can model: no
    source file, no ``-o``, or a source that does not exist yet (the compiler
    failure for a missing file must stay the compiler's own).
    """
    argv = [str(part) for part in command]
    if not argv:
        return None
    sources, output, compile_flags, link_flags = [], None, [], []
    index = 1
    while index < len(argv):
        argument = argv[index]
        if argument == "-o":
            if index + 1 >= len(argv):
                return None
            output = argv[index + 1]
            index += 2
            continue
        if _is_source(argument):
            if not Path(argument).is_file():
                return None
            sources.append(argument)
        elif _is_link_only(argument):
            link_flags.append(argument)
        else:
            compile_flags.append(argument)
        index += 1
    if not sources or output is None:
        return None
    return argv[0], sources, output, compile_flags, link_flags


# ---------------------------------------------------------------------------
# store / restore
# ---------------------------------------------------------------------------


def _object_path(root: Path, key: str) -> Path:
    return root / "objects" / (key + ".o")


def _restore(root: Path, key: str, destination: Path) -> bool:
    stored = _object_path(root, key)
    if not stored.is_file():
        return False
    try:
        payload = stored.read_bytes()
        record = json.loads(stored.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not payload or record.get("sha256") != hashlib.sha256(payload).hexdigest():
        # An entry without its own digest, or with bytes that no longer match
        # it, is not evidence of anything.  Miss, and let the compiler answer.
        return False
    if int(record.get("size", -1)) != len(payload):
        return False
    temporaries = destination.with_name(
        destination.name + ".%d.cache-tmp" % os.getpid())
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporaries.write_bytes(payload)
        os.replace(temporaries, destination)
    except OSError:
        try:
            temporaries.unlink()
        except OSError:
            pass
        return False
    return True


def _store(root: Path, key: str, built: Path, record: dict) -> bool:
    if not built.is_file() or built.stat().st_size == 0:
        return False
    payload = built.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    target = _object_path(root, key)
    temporaries = target.with_name(target.name + ".%d.tmp" % os.getpid())
    try:
        temporaries.write_bytes(payload)
        os.replace(temporaries, target)
    except OSError:
        try:
            temporaries.unlink()
        except OSError:
            pass
        return False
    record = dict(record, key=key, size=len(payload), sha256=digest,
                  object=target.name)
    sidecar = target.with_suffix(".json")
    try:
        sidecar.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n",
                           encoding="utf-8")
    except OSError:
        pass
    return True


def _prune(root: Path, limit: int = 512) -> None:
    """Keep the cache bounded: drop the oldest half once *limit* is passed."""
    objects = root / "objects"
    try:
        entries = [entry for entry in objects.iterdir() if entry.suffix == ".o"]
    except OSError:
        return
    if len(entries) <= limit:
        return
    entries.sort(key=lambda entry: entry.stat().st_mtime if entry.exists() else 0)
    for entry in entries[: limit // 2]:
        for victim in (entry, entry.with_suffix(".json")):
            try:
                victim.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# the public call
# ---------------------------------------------------------------------------


class CachedResult:
    """What :func:`cached_build` returns, in the shape the callers read."""

    def __init__(self, args, returncode, stdout=b"", stderr=b"", cache_hit=False):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.cache_hit = cache_hit

    def __repr__(self):  # pragma: no cover - diagnostics only
        return "CachedResult(returncode=%r, cache_hit=%r)" % (
            self.returncode, self.cache_hit)


def cached_build(command, *, run, cwd=None, env=None, label=""):
    """Run ``command`` with each translation unit restored from the cache.

    ``run(argv)`` is the caller's own bounded runner -- it keeps its timeout,
    its label and its tree-kill semantics for every child this function needs.
    On a hit the object is restored and only the link runs; on a miss the same
    ``run`` compiles it, so a compile failure is reported exactly as the
    caller's single-shot command reported it.

    Anything this function cannot model (no compiler identity, an unmodelled
    command line, a preprocessor that fails) falls back to ``run(command)``:
    a cache that is unsure must behave like no cache.
    """
    root = cache_root()
    if root is None:
        return run(command)

    try:
        split = split_command(command)
        if split is None:
            _log({"event": "bypass", "reason": "unmodelled-command", "label": label})
            return run(command)
        compiler, sources, output, compile_flags, _link_flags = split
        compile_flags = [flag for flag in compile_flags
                         if not str(flag).startswith("-ffile-prefix-map=")]
        mapped = prefix_maps(cwd, sources)
        identity = compiler_identity(compiler, env)
        if identity is None:
            _log({"event": "bypass", "reason": "no-compiler-identity", "label": label})
            return run(command)

        objects: dict[str, str] = {}
        workdir = Path(output).parent if output else Path(cwd or ".")
        for source in sources:
            source_path = Path(source)
            digest = preprocessed_digest(compiler, [*compile_flags, *mapped],
                                         source_path, cwd=cwd, env=env)
            if digest is None:
                _log({"event": "bypass", "reason": "preprocessor-failed",
                      "source": source_path.name, "label": label})
                return run(command)
            key = object_key(identity, compile_flags, digest)
            destination = workdir / (".probe-%s-%d%s"
                                     % (key[:16], os.getpid(),
                                        source_path.suffix + ".o"))
            if _restore(root, key, destination):
                objects[source] = str(destination)
                _log({"event": "hit", "key": key, "source": source_path.name,
                      "label": label})
                continue
            started = time.monotonic()
            compiled = run([compiler, *compile_flags, *mapped, "-c", source,
                            "-o", str(destination)])
            elapsed = round(time.monotonic() - started, 3)
            if getattr(compiled, "returncode", 1) != 0:
                _log({"event": "miss-failed", "key": key,
                      "source": source_path.name, "label": label,
                      "seconds": elapsed})
                return compiled
            stored = _store(root, key, destination, {
                "source": source_path.name,
                "compiler": str(compiler),
                "identity": identity,
                "compile_flags": [str(flag) for flag in compile_flags],
                "elapsed_s": elapsed,
                "label": label,
            })
            objects[source] = str(destination)
            _log({"event": "miss" if stored else "miss-unstored", "key": key,
                  "source": source_path.name, "label": label,
                  "seconds": elapsed})
    except OSError:
        return run(command)

    link = [objects.get(str(part), str(part)) for part in command]
    linked = run(link)
    _prune(root)
    return linked
