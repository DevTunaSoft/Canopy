"""Bounded metadata-only registries: Shell Pack discovery and host modules.

Two independent, pure concerns live here.

``scan_shell_packs``
    Bounded, metadata-only Shell Pack discovery. It never imports, executes,
    displays, installs, trusts, or grants permissions to code in a Shell Pack.
    The future Qt host must enforce its own signed-package review and
    sandbox/capability boundaries before loading QML.

``ModuleRegistry``
    The host's explicit catalog of the modules it loads. It maps a legal
    dotted name to a module path plus a factory, rejects malformed
    registrations at registration time with a named code, and can report every
    problem at once. Registration never imports the registered module; only
    :meth:`ModuleRegistry.load` does, and the host decides when.

Neither concern imports pack code, executes anything, or grants a privilege.
"""

from dataclasses import dataclass
from itertools import islice
from pathlib import Path
import importlib
import re
from typing import Callable, FrozenSet, Iterable, Mapping, Optional, Tuple

from tools.check_shell_pack import (
    PackValidationError,
    require_real_path_components,
    validate_pack,
)


MAX_PACK_DIRECTORIES = 64


@dataclass(frozen=True)
class ShellPackInfo:
    """Immutable metadata for a discovered pack; NOT an execution approval."""

    pack_id: str
    name: str
    description: str
    directory: Path
    entrypoint: str
    shell_api: int
    ui_engine: str
    capabilities: FrozenSet[str]


@dataclass(frozen=True)
class ScanProblem:
    location: str
    reason: str


@dataclass(frozen=True)
class PackScan:
    packs: Tuple[ShellPackInfo, ...]
    problems: Tuple[ScanProblem, ...]
    checked_directories: int

    def get(self, pack_id: str) -> Optional[ShellPackInfo]:
        """Exact-case lookup, not a filesystem path lookup or code load."""
        return next((pack for pack in self.packs if pack.pack_id == pack_id), None)

    def compatible(self, host_capabilities: FrozenSet[str]) -> Tuple[ShellPackInfo, ...]:
        """Capability declarations describe UI affordances, not privileges."""
        if not isinstance(host_capabilities, frozenset):
            raise TypeError("host_capabilities must be a frozenset")
        return tuple(pack for pack in self.packs
                     if pack.capabilities.issubset(host_capabilities))


def scan_shell_packs(directory: Path) -> PackScan:
    """Inspect at most 64 direct child pack folders; reject ambiguous IDs.

    Invalid packs are reported and excluded without interfering with healthy
    packs. Duplicate IDs are all excluded, rather than choosing a winner.
    Returns metadata only: QML entrypoints are never executed.
    """
    message = "shell pack catalog root must be a real directory"
    # Validate the caller-supplied value before pathlib sees it: Path()
    # raises a raw TypeError for non-path inputs, which escapes the domain
    # boundary and bypasses the CLI's PackValidationError gate. The shared
    # component check also rejects NUL, '..' and symlinked ancestors.
    require_real_path_components(directory, message)
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise PackValidationError(message)

    discovered = {}
    bad_ids = set()
    problems = []
    children = list(islice(root.iterdir(), MAX_PACK_DIRECTORIES + 1))
    if len(children) > MAX_PACK_DIRECTORIES:
        raise PackValidationError("shell pack catalog exceeds 64 entries")

    for candidate in sorted(children, key=lambda item: (item.name.casefold(), item.name)):
        if candidate.is_symlink():
            problems.append(ScanProblem(candidate.name, "symlink pack directory rejected"))
            continue
        if not candidate.is_dir():
            # A README or other ordinary catalog file is not a Shell Pack.
            continue
        try:
            manifest = validate_pack(candidate)
        except (PackValidationError, OSError) as exc:
            problems.append(ScanProblem(candidate.name, str(exc)))
            continue

        pack_id = manifest["id"]
        if pack_id in bad_ids:
            problems.append(ScanProblem(candidate.name, "duplicate pack ID rejected"))
            continue
        if pack_id in discovered:
            previous = discovered.pop(pack_id)
            bad_ids.add(pack_id)
            problems.append(ScanProblem(previous.directory.name,
                                        "duplicate pack ID rejected"))
            problems.append(ScanProblem(candidate.name, "duplicate pack ID rejected"))
            continue

        discovered[pack_id] = ShellPackInfo(
            pack_id=pack_id,
            name=manifest["name"],
            description=manifest["description"],
            directory=candidate.resolve(strict=True),
            entrypoint=manifest["entrypoint"],
            shell_api=manifest["shell_api"],
            ui_engine=manifest["ui_engine"],
            capabilities=frozenset(manifest["capabilities"]),
        )

    return PackScan(
        packs=tuple(sorted(discovered.values(), key=lambda pack: pack.pack_id)),
        problems=tuple(problems),
        checked_directories=sum(1 for child in children if child.is_dir()),
    )


# ---------------------------------------------------------------------------
# Core module registry
#
# The host builds this catalog once, seals it, asks it what exists, and only
# then renders. Every entry is checked where it is registered, so a bad name,
# a foreign module path or a non-callable factory can never reach the guest.
# ---------------------------------------------------------------------------

MAX_MODULE_REGISTRATIONS = 256
MAX_MODULE_NAME_BYTES = 64

#: Packages whose modules the host is allowed to load. A registration must name
#: a strict submodule of one of these: ``os.path`` is outside the project, and
#: the prefix confusion ``canopy_featuresX.dock`` is not inside it either.
PROJECT_PACKAGES: Tuple[str, ...] = (
    "canopy_core",
    "canopy_features",
    "canopy_supervisor",
)

# Rejection codes. Each is a stable, named value a caller may branch on,
# log or assert; none of them is a free-text message.
EMPTY_NAME = "empty_name"
NON_ASCII_NAME = "non_ascii_name"
INVALID_NAME = "invalid_name"
NAME_TOO_LONG = "name_too_long"
INVALID_MODULE = "invalid_module"
MODULE_OUTSIDE_PACKAGE = "module_outside_package"
INVALID_GROUP = "invalid_group"
FACTORY_NOT_CALLABLE = "factory_not_callable"
DUPLICATE_NAME = "duplicate_name"
DUPLICATE_MODULE = "duplicate_module"
REGISTRY_SEALED = "registry_sealed"
REGISTRY_FULL = "registry_full"
UNKNOWN_NAME = "unknown_name"

#: Registration rejection codes in declaration order. ``UNKNOWN_NAME`` is a
#: lookup code, not a registration rejection, so it is deliberately absent.
REJECTION_CODES: Tuple[str, ...] = (
    EMPTY_NAME,
    NON_ASCII_NAME,
    INVALID_NAME,
    NAME_TOO_LONG,
    INVALID_MODULE,
    MODULE_OUTSIDE_PACKAGE,
    INVALID_GROUP,
    FACTORY_NOT_CALLABLE,
    DUPLICATE_NAME,
    DUPLICATE_MODULE,
    REGISTRY_SEALED,
    REGISTRY_FULL,
)

_IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_]*"
_DOTTED_IDENTIFIER = re.compile(rf"{_IDENTIFIER}(?:\.{_IDENTIFIER})*")
_GROUP_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


@dataclass(frozen=True)
class ModuleSpec:
    """One host registration: a legal name, a module path and a factory.

    ``factory`` is the callable the host will use; it is stored, never called
    and never imported here. ``group`` only groups counts in a printed summary.
    """

    name: str
    module: str
    factory: Callable[..., object]
    group: str = "core"


@dataclass(frozen=True)
class RegistryProblem:
    """One rejected registration, carrying its named code."""

    code: str
    name: object
    module: object
    message: str

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def as_error(self) -> "RegistrationError":
        return RegistrationError(self.code, self.name, self.module, self.message)


class RegistrationError(ValueError):
    """A registration was refused. ``code`` is one of ``REJECTION_CODES``."""

    def __init__(self, code: str, name: object, module: object, message: str):
        self.code = code
        self.name = name
        self.module = module
        self.message = message
        super().__init__(f"{code}: {message}")


def _problem_sort_key(problem: RegistryProblem):
    """Stable order: by name, then code, then message.

    Independent of input iteration order, so two callers holding the same
    entries in a different dict order print identical reports.
    """
    name = problem.name if isinstance(problem.name, str) else repr(problem.name)
    return (name, problem.code, problem.message)


@dataclass(frozen=True)
class ValidationReport:
    """Every problem found by one pass, in a stable order, never just the first."""

    problems: Tuple[RegistryProblem, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def codes(self) -> Tuple[str, ...]:
        return tuple(problem.code for problem in self.problems)

    def count(self, code: str) -> int:
        return sum(1 for problem in self.problems if problem.code == code)

    def raise_if_invalid(self) -> None:
        if self.problems:
            raise self.problems[0].as_error()

    def render(self) -> str:
        if not self.problems:
            return "core registry: no problems"
        return "\n".join(str(problem) for problem in self.problems)

    def __len__(self) -> int:
        return len(self.problems)


@dataclass(frozen=True)
class GroupCount:
    group: str
    count: int


@dataclass(frozen=True)
class SummaryEntry:
    name: str
    module: str
    group: str
    resolvable: bool


@dataclass(frozen=True)
class RegistrySummary:
    """Printable, stable view of what the host would render."""

    total: int
    sealed: bool
    groups: Tuple[GroupCount, ...]
    entries: Tuple[SummaryEntry, ...]

    def render(self) -> str:
        state = "sealed" if self.sealed else "open"
        lines = [
            f"core registry: {self.total} entries, "
            f"{len(self.groups)} groups, {state}"
        ]
        for group in self.groups:
            lines.append(f"  group {group.group}: {group.count}")
        for entry in self.entries:
            verdict = "resolvable" if entry.resolvable else "unresolvable"
            lines.append(f"  {entry.name} -> {entry.module} [{verdict}]")
        return "\n".join(lines)


def _module_inside_packages(module: str, packages: Tuple[str, ...]) -> bool:
    """True only for a strict submodule of an allowed package.

    A bare package name, a foreign root and a look-alike root that merely
    shares a prefix with a project package are all refused.
    """
    head, separator, tail = module.partition(".")
    return bool(separator) and bool(tail) and head in packages


class ModuleRegistry:
    """Explicit, total catalog of the modules the host loads.

    Contracts:

    * ``register`` refuses a bad entry immediately with a named code.
    * ``register_all`` and ``validate`` report every problem in one pass.
    * ``validate`` never mutates; ``register_all`` registers only valid entries.
    * ``seal`` freezes the catalog; later registrations get ``registry_sealed``.
    * Registration never imports, calls or executes anything.
    """

    def __init__(
        self,
        packages: Optional[Iterable[str]] = None,
        max_entries: int = MAX_MODULE_REGISTRATIONS,
    ):
        resolved = tuple(PROJECT_PACKAGES if packages is None else packages)
        if not resolved:
            raise ValueError("packages must name at least one project package")
        for package in resolved:
            if not isinstance(package, str) or not _DOTTED_IDENTIFIER.fullmatch(package):
                raise ValueError(f"invalid project package: {package!r}")
        if not isinstance(max_entries, int) or isinstance(max_entries, bool) or max_entries < 1:
            raise ValueError("max_entries must be a positive integer")
        self._packages = resolved
        self._max_entries = max_entries
        self._entries: dict = {}
        self._module_owner: dict = {}
        self._sealed = False

    # -- state ------------------------------------------------------------
    @property
    def sealed(self) -> bool:
        return self._sealed

    def seal(self) -> None:
        """Freeze the catalog. Idempotent; the catalog stays readable."""
        self._sealed = True

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, name: object) -> bool:
        return name in self._entries

    def __iter__(self):
        return iter(self.names())

    def names(self) -> Tuple[str, ...]:
        """Registered names, sorted, without importing anything."""
        return tuple(sorted(self._entries))

    def specs(self) -> Tuple[ModuleSpec, ...]:
        """Registered specs in name order; the specs are frozen."""
        return tuple(self._entries[name] for name in self.names())

    def get(self, name: object) -> Optional[ModuleSpec]:
        return self._entries.get(name)

    # -- registration -----------------------------------------------------
    def register(self, spec: ModuleSpec) -> ModuleSpec:
        """Register one spec or raise ``RegistrationError`` with its code."""
        if not isinstance(spec, ModuleSpec):
            raise TypeError("spec must be a ModuleSpec")
        if self._sealed:
            raise RegistrationError(
                REGISTRY_SEALED, spec.name, spec.module,
                "registry is sealed; no further registrations are accepted")
        if len(self._entries) >= self._max_entries:
            raise RegistrationError(
                REGISTRY_FULL, spec.name, spec.module,
                f"registry already holds {len(self._entries)} entries")
        problems = self._check(spec, self._entries, self._module_owner)
        if problems:
            raise problems[0].as_error()
        self._store(spec)
        return spec

    def register_all(self, specs: Iterable[ModuleSpec]) -> ValidationReport:
        """Register every valid spec and report every problem at once.

        Valid entries are kept; invalid ones are skipped and reported. Nothing
        raises here, so a host can log the whole report before deciding.
        """
        problems = []
        for spec in specs:
            if not isinstance(spec, ModuleSpec):
                raise TypeError("spec must be a ModuleSpec")
            if self._sealed:
                problems.append(RegistryProblem(
                    REGISTRY_SEALED, spec.name, spec.module,
                    "registry is sealed; no further registrations are accepted"))
                continue
            if len(self._entries) >= self._max_entries:
                problems.append(RegistryProblem(
                    REGISTRY_FULL, spec.name, spec.module,
                    f"registry already holds {len(self._entries)} entries"))
                continue
            found = self._check(spec, self._entries, self._module_owner)
            if found:
                problems.extend(found)
                continue
            self._store(spec)
        return ValidationReport(self._ordered(problems))

    def validate(self, candidates: Iterable[ModuleSpec] = ()) -> ValidationReport:
        """Audit the catalog plus ``candidates``; report every problem at once.

        Pure: no entry is added, removed or imported. Candidates are checked
        against the catalog and against earlier candidates, so a duplicate is
        reported at the point where registration would have failed.
        """
        problems = []
        names = dict(self._entries)
        modules = dict(self._module_owner)
        for spec in candidates:
            if not isinstance(spec, ModuleSpec):
                raise TypeError("spec must be a ModuleSpec")
            found = self._check(spec, names, modules)
            problems.extend(found)
            if not found:
                names[spec.name] = spec
                modules[spec.module] = spec.name
        # Defence in depth: the stored catalog must still satisfy the rules.
        for spec in self._entries.values():
            problems.extend(self._check(spec, {}, {}))
        return ValidationReport(self._ordered(problems))

    def summary(self, candidates: Optional[Iterable[ModuleSpec]] = None) -> RegistrySummary:
        """Count by group and list names with registry-level resolvability.

        ``resolvable`` means the registry holds a callable factory and a legal,
        package-qualified module path for that name; whether the module actually
        imports is the caller's check. Without ``candidates`` the catalog is
        summarized (every registered entry is resolvable by construction);
        with ``candidates`` a host can print what it is about to register and
        which entries would be refused.
        """
        entries = []
        if candidates is None:
            for name in self.names():
                spec = self._entries[name]
                entries.append(SummaryEntry(spec.name, spec.module, spec.group, True))
        else:
            names = dict(self._entries)
            modules = dict(self._module_owner)
            for spec in candidates:
                if not isinstance(spec, ModuleSpec):
                    raise TypeError("spec must be a ModuleSpec")
                found = self._check(spec, names, modules)
                entries.append(SummaryEntry(
                    spec.name if isinstance(spec.name, str) else repr(spec.name),
                    spec.module if isinstance(spec.module, str) else repr(spec.module),
                    spec.group if isinstance(spec.group, str) else repr(spec.group),
                    not found,
                ))
                if not found:
                    names[spec.name] = spec
                    modules[spec.module] = spec.name
            entries.sort(key=lambda entry: entry.name)

        counts: dict = {}
        for entry in entries:
            if entry.resolvable:
                counts[entry.group] = counts.get(entry.group, 0) + 1
        return RegistrySummary(
            total=sum(counts.values()),
            sealed=self._sealed,
            groups=tuple(GroupCount(group, counts[group]) for group in sorted(counts)),
            entries=tuple(entries),
        )

    # -- loading ----------------------------------------------------------
    def load(self, name: str):
        """Import the entry's module and return its factory.

        This is the only method that imports, and only when the host asks.
        Registration never reaches this path.
        """
        spec = self._entries.get(name) if isinstance(name, str) else None
        if spec is None:
            raise RegistrationError(
                UNKNOWN_NAME, name, None, "module name is not registered")
        importlib.import_module(spec.module)
        return spec.factory

    # -- internals --------------------------------------------------------
    def _store(self, spec: ModuleSpec) -> None:
        self._entries[spec.name] = spec
        self._module_owner[spec.module] = spec.name

    def _check(self, spec: ModuleSpec, taken_names: Mapping, taken_modules: Mapping):
        """Return every problem with one spec, in a fixed order. Pure."""
        problems = []
        name = spec.name
        if not isinstance(name, str):
            problems.append(RegistryProblem(
                INVALID_NAME, name, spec.module, "module name must be a string"))
        elif name == "":
            problems.append(RegistryProblem(
                EMPTY_NAME, name, spec.module, "module name is empty"))
        else:
            if not name.isascii():
                problems.append(RegistryProblem(
                    NON_ASCII_NAME, name, spec.module,
                    "module name must be ASCII"))
            elif len(name.encode("utf-8")) > MAX_MODULE_NAME_BYTES:
                problems.append(RegistryProblem(
                    NAME_TOO_LONG, name, spec.module,
                    f"module name exceeds {MAX_MODULE_NAME_BYTES} bytes"))
            elif not _DOTTED_IDENTIFIER.fullmatch(name):
                problems.append(RegistryProblem(
                    INVALID_NAME, name, spec.module,
                    "module name must be a legal dotted identifier"))

        module = spec.module
        if not isinstance(module, str) or not _DOTTED_IDENTIFIER.fullmatch(module):
            problems.append(RegistryProblem(
                INVALID_MODULE, name, module,
                "module path must be a legal dotted identifier"))
        elif not _module_inside_packages(module, self._packages):
            problems.append(RegistryProblem(
                MODULE_OUTSIDE_PACKAGE, name, module,
                "module path is outside the project package"))

        group = spec.group
        if not isinstance(group, str) or not _GROUP_NAME.fullmatch(group):
            problems.append(RegistryProblem(
                INVALID_GROUP, name, module, "group must be a lowercase identifier"))

        if not callable(spec.factory):
            problems.append(RegistryProblem(
                FACTORY_NOT_CALLABLE, name, module,
                "factory must be callable"))

        if isinstance(name, str) and name in taken_names:
            problems.append(RegistryProblem(
                DUPLICATE_NAME, name, module, "module name is already registered"))
        if isinstance(module, str) and module in taken_modules:
            problems.append(RegistryProblem(
                DUPLICATE_MODULE, name, module,
                "module path is already registered under another name"))
        return problems

    @staticmethod
    def _ordered(problems):
        return tuple(sorted(problems, key=_problem_sort_key))
