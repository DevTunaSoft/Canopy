"""Model opt-in-only session autostart registration (offline, per-user).

Policy/model component, not a system installer. The decision logic is pure:
consent, duplicate detection, the generated ``.desktop`` payload and the
ownership digest are all functions of their arguments, so tests and a future
installer share one rule set without touching real user configuration, the
Windows registry, a login session or a background service.

Modeled rules:
  * Opt-in only. Consent must be explicit ``granted``. ``denied`` and
    ``unset`` never activate autostart and write nothing.
  * No duplicates. More than one entry for an application id, or a conflicting
    command, is refused instead of silently doubling autostart.
  * Reversible and owned. Each entry has a SHA-256 ownership record; removal
    deletes only an exact file this component created.
  * Judged by bytes, never by metadata. An entry is read once under a fixed
    byte bound and the bytes that were read are hashed; a file's reported
    ``st_size`` is never consulted, because a size that overstates the content
    would otherwise refuse a healthy entry and leave it looking unmanaged.
  * Unreadable is not unsafe. A file that cannot be opened or read is recorded
    as ``unreadable`` with the reason and no digest at all, so nothing claims
    to know bytes it never saw. Reconciliation adopts it with caution and
    reports it; only a genuinely unsafe object (symlink, non-regular file,
    oversized payload) or a definite invalid payload is refused.
  * Reported in the user's words. :func:`report` turns one read-only
    ``observe`` into at most one sentence per outcome -- adopted, adopted with
    caution (left in place, not managed) and refused (operation stopped) -- so
    a file Canopy quietly stepped around is named, not folded into a
    "refused" count.

Two thin, documented filesystem boundaries (``register``, ``status``,
``unregister``) sit at the bottom of the module and operate only inside a
caller-supplied root directory, together with the read-only ``observe`` view.
They are the only functions that touch disk; everything above them is pure.
The module does not install a system package, start a login session, edit a
real ``~/.config`` or prove that autostart works on a live Mint desktop.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Tuple

GRANTED = "granted"
DENIED = "denied"
UNSET = "unset"
CONSENT_STATES = frozenset((GRANTED, DENIED, UNSET))

SKIP_NO_CONSENT = "SKIP_NO_CONSENT"
WRITE = "WRITE"
NOOP = "NOOP"
ACTIONS = frozenset((SKIP_NO_CONSENT, WRITE, NOOP))

NOT_REGISTERED = "NOT_REGISTERED"
REGISTERED = "REGISTERED"
DUPLICATE = "DUPLICATE"
MODIFIED_OR_UNOWNED = "MODIFIED_OR_UNOWNED"
UNSAFE = "UNSAFE"
UNREADABLE = "UNREADABLE"
UNREGISTERED = "UNREGISTERED"
STATUSES = frozenset((NOT_REGISTERED, REGISTERED, DUPLICATE,
                      MODIFIED_OR_UNOWNED, UNSAFE, UNREADABLE, UNREGISTERED))

# How one autostart file was judged. ``safe`` is a view of this state, never an
# independent claim: only FILE_OK content was read in full and matched.
FILE_OK = "ok"
FILE_UNSAFE = "unsafe"
FILE_UNREADABLE = "unreadable"
FILE_STATES = frozenset((FILE_OK, FILE_UNSAFE, FILE_UNREADABLE))

MAX_APP_ID_CHARS = 128
MAX_COMMAND_BYTES = 1024
MAX_OWNED_ENTRIES = 256
MAX_FILE_BYTES = 8192
MAX_MANIFEST_BYTES = 8192
MAX_REASON_CHARS = 160

_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


class ConsentError(ValueError):
    """Invalid consent, unsafe path, duplicate or unowned removal."""


class DuplicateEntryError(ConsentError):
    """Autostart entry present more than once or with a conflicting command."""


def content_digest(data: object) -> str:
    """Return the lowercase SHA-256 hex digest of bounded entry bytes."""
    if type(data) is not bytes or not 0 < len(data) <= MAX_FILE_BYTES:
        raise ConsentError("entry payload must be bounded bytes")
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class AutostartEntry:
    """One requested autostart registration: application id plus Exec line."""

    app_id: str
    command: str

    def __post_init__(self) -> None:
        if type(self.app_id) is not str or not _ID.fullmatch(self.app_id):
            raise ConsentError("invalid application id")
        if type(self.command) is not str or not self.command:
            raise ConsentError("invalid Exec command")
        if any(char in self.command for char in "\n\r\x00"):
            raise ConsentError("invalid Exec command")
        if len(self.command.encode("utf-8", "strict")) > MAX_COMMAND_BYTES:
            raise ConsentError("Exec command exceeds bound")


@dataclass(frozen=True)
class OwnershipRecord:
    """Digest per owned application id; the caller's only removal authority."""

    entries: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.entries, (tuple, list)):
            raise ConsentError("ownership record must be a tuple of pairs")
        if len(self.entries) > MAX_OWNED_ENTRIES:
            raise ConsentError("ownership record exceeds bound")
        seen = set()
        validated = []
        for entry in self.entries:
            if type(entry) is not tuple or len(entry) != 2:
                raise ConsentError("ownership entries must be (id, digest) pairs")
            app_id, digest = entry
            if type(app_id) is not str or not _ID.fullmatch(app_id):
                raise ConsentError("invalid application id in ownership record")
            if type(digest) is not str or not _HASH.fullmatch(digest):
                raise ConsentError("invalid digest in ownership record")
            if app_id in seen:
                raise ConsentError("duplicate application id in ownership record")
            seen.add(app_id)
            validated.append((app_id, digest))
        object.__setattr__(self, "entries", tuple(validated))

    def digest_for(self, app_id: str) -> Optional[str]:
        for candidate, digest in self.entries:
            if candidate == app_id:
                return digest
        return None

    def without(self, app_id: str) -> "OwnershipRecord":
        return OwnershipRecord(tuple(
            (candidate, digest) for candidate, digest in self.entries
            if candidate != app_id))

    def with_entry(self, app_id: str, digest: str) -> "OwnershipRecord":
        return OwnershipRecord(self.without(app_id).entries + ((app_id, digest),))


@dataclass(frozen=True)
class ObservedEntry:
    """One autostart file as a pure observation of the caller's directory.

    ``digest`` is the SHA-256 of the bytes that were actually read, or ``None``
    when the content could not be read at all. ``complete`` is false when the
    digest covers only the bounded prefix of an oversized file. ``state`` is
    one of :data:`FILE_STATES`; ``safe`` is kept for callers that only ask the
    boolean question and always agrees with it.
    """

    app_id: str
    command: str
    digest: Optional[str]
    enabled: bool
    safe: bool = True
    state: str = ""
    reason: Optional[str] = None
    complete: bool = True

    def __post_init__(self) -> None:
        if type(self.app_id) is not str or not self.app_id:
            raise ConsentError("observed entry needs an application id")
        if type(self.command) is not str:
            raise ConsentError("observed entry command must be a string")
        if type(self.enabled) is not bool or type(self.safe) is not bool:
            raise ConsentError("observed entry flags must be bools")
        if type(self.complete) is not bool:
            raise ConsentError("observed entry completeness must be a bool")
        state = self.state
        if state == "":
            # Legacy two-argument view: ``safe`` alone classified the entry.
            state = FILE_OK if self.safe else FILE_UNSAFE
        if state not in FILE_STATES:
            raise ConsentError("unknown observation state")
        if state == FILE_OK:
            if not self.safe:
                raise ConsentError("a healthy observation cannot be unsafe")
            if type(self.digest) is not str or not _HASH.fullmatch(self.digest):
                raise ConsentError("observed entry digest must be sha256 hex")
            if not self.complete:
                raise ConsentError("a healthy observation must be complete")
        else:
            if self.safe:
                raise ConsentError("an unhealthy observation cannot be safe")
            if self.digest is not None and (
                    type(self.digest) is not str
                    or not _HASH.fullmatch(self.digest)):
                raise ConsentError("observed digest must be sha256 hex or None")
        if state == FILE_UNREADABLE and self.digest is not None:
            raise ConsentError("an unreadable observation must not claim a digest")
        if self.reason is not None:
            if type(self.reason) is not str or not self.reason:
                raise ConsentError("observation reason must be text")
            if len(self.reason) > MAX_REASON_CHARS:
                raise ConsentError("observation reason exceeds bound")
            if any(ord(char) < 32 or ord(char) == 127 for char in self.reason):
                raise ConsentError("observation reason has a control character")
        object.__setattr__(self, "state", state)

    @classmethod
    def unreadable(cls, app_id: str, reason: str) -> "ObservedEntry":
        """Record a file that exists but whose bytes could not be read."""
        return cls(app_id, "", None, False, False, FILE_UNREADABLE, reason,
                   False)

    @classmethod
    def unsafe(cls, app_id: str, reason: str,
               digest: Optional[str] = None) -> "ObservedEntry":
        """Record a file that was refused: symlink, non-regular or oversized."""
        return cls(app_id, "", digest, False, False, FILE_UNSAFE, reason,
                   False)


def decide(
    consent: object,
    desired: object,
    existing: Iterable[object] = (),
) -> str:
    """Pure opt-in and duplicate policy.

    Returns ``SKIP_NO_CONSENT``, ``WRITE`` or ``NOOP``. ``existing`` holds the
    already registered :class:`AutostartEntry` values. Raises
    :class:`DuplicateEntryError` for multiple entries or a conflicting command,
    and ``ConsentError`` for an unknown consent state.
    """
    if type(consent) is not str or consent not in CONSENT_STATES:
        raise ConsentError("unknown consent state")
    if not isinstance(desired, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    if not isinstance(existing, (tuple, list)):
        raise ConsentError("existing entries must be a tuple")
    for entry in existing:
        if not isinstance(entry, AutostartEntry):
            raise ConsentError("existing entries must be AutostartEntry")
    if consent != GRANTED:
        return SKIP_NO_CONSENT
    matches = [entry for entry in existing
               if entry.app_id == desired.app_id
               or entry.command == desired.command]
    if len(matches) > 1:
        raise DuplicateEntryError(
            "multiple autostart entries for this application")
    if matches:
        if (matches[0].app_id != desired.app_id
                or matches[0].command != desired.command):
            raise DuplicateEntryError("conflicting autostart entry")
        return NOOP
    return WRITE


def desktop_payload(entry: object) -> bytes:
    """Return the bounded freedesktop autostart payload for one entry.

    Pure: the bytes are returned, never written. Keys follow what Linux Mint
    honours (``Hidden``, ``X-GNOME-Autostart-enabled``) plus an ownership id.
    """
    if not isinstance(entry, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    return (
        "[Desktop Entry]\nType=Application\nVersion=1.0\n"
        "Name=Canopy\n"
        "Exec=" + entry.command + "\n"
        "Hidden=false\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-Canopy-App-Id=" + entry.app_id + "\n"
    ).encode("utf-8")


def _field(text: str, key: str) -> Optional[str]:
    prefix = key + "="
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):]
    return None


def parse_entry(text: object) -> AutostartEntry:
    """Parse one ``.desktop`` text into an entry, refusing missing fields.

    Absent ``Exec`` or ``X-Canopy-App-Id`` is refused rather than defaulting to
    a guessed command or a filename-derived identity.
    """
    if type(text) is not str or not text:
        raise ConsentError("entry text must be a non-empty string")
    if len(text.encode("utf-8", "strict")) > MAX_FILE_BYTES:
        raise ConsentError("entry text exceeds bound")
    command = _field(text, "Exec")
    app_id = _field(text, "X-Canopy-App-Id")
    if command is None:
        raise ConsentError("entry has no Exec field")
    if app_id is None:
        raise ConsentError("entry has no X-Canopy-App-Id field")
    return AutostartEntry(app_id, command)


def parse_ownership(mapping: object) -> OwnershipRecord:
    """Validate an ownership manifest mapping; unknown shapes are refused."""
    if type(mapping) is not dict:
        raise ConsentError("ownership manifest must be an object")
    if len(mapping) > MAX_OWNED_ENTRIES:
        raise ConsentError("ownership manifest exceeds bound")
    return OwnershipRecord(tuple(sorted(mapping.items())))


def ownership_payload(record: object) -> bytes:
    """Return canonical ownership JSON, bounded before encoding."""
    if not isinstance(record, OwnershipRecord):
        raise ConsentError("ownership record required")
    return json.dumps(dict(record.entries), sort_keys=True).encode("utf-8")


def assess_status(
    app_id: object,
    observed: object,
    ownership: object,
) -> str:
    """Classify one application from pure directory observations.

    ``observed`` is the bounded tuple of :class:`ObservedEntry` files found,
    ``ownership`` the parsed :class:`OwnershipRecord` or None when the manifest
    is missing or unreadable.

    Dispositions differ by cause, because they answer different questions:

    * ``UNSAFE`` -- a symlink, non-regular object or oversized payload. The
      object cannot be trusted at all, so the whole directory is refused.
    * ``UNREADABLE`` -- the file exists but its bytes could not be read. It is
      adopted with caution and reported: it stays on disk, it is never claimed
      as owned (no digest was observed) and it never blocks a different
      application. Refusing here would treat a file the user actually has as
      hostile merely because it was momentarily unreadable.
    """
    if type(app_id) is not str or not _ID.fullmatch(app_id):
        raise ConsentError("invalid application id")
    if not isinstance(observed, (tuple, list)):
        raise ConsentError("observations must be a tuple")
    for entry in observed:
        if not isinstance(entry, ObservedEntry):
            raise ConsentError("observations must be ObservedEntry")
    if ownership is not None and not isinstance(ownership, OwnershipRecord):
        raise ConsentError("ownership record required")
    if any(entry.state == FILE_UNSAFE for entry in observed):
        return UNSAFE
    matches = [entry for entry in observed if entry.app_id == app_id]
    if not matches:
        return NOT_REGISTERED
    if len(matches) > 1:
        return DUPLICATE
    entry = matches[0]
    if entry.state == FILE_UNREADABLE:
        return UNREADABLE
    if ownership is None or ownership.digest_for(app_id) != entry.digest:
        return MODIFIED_OR_UNOWNED
    if not entry.enabled:
        return MODIFIED_OR_UNOWNED
    return REGISTERED


# --- user-facing report ----------------------------------------------------
# Reporting only. This layer copies the verdict each observation already
# carries and never recomputes one, so a summary cannot adopt, refuse or claim
# anything the decision layer above did not decide. ``report`` is pure; the
# only thing it adds is the sentence a user reads.

OUTCOME_ADOPTED = "adopted"
OUTCOME_ADOPTED_WITH_CAUTION = "adopted_with_caution"
OUTCOME_REFUSED = "refused"
OUTCOMES = frozenset(
    (OUTCOME_ADOPTED, OUTCOME_ADOPTED_WITH_CAUTION, OUTCOME_REFUSED))

#: Each observation state names exactly one reported outcome.
OUTCOME_FOR_STATE = {
    FILE_OK: OUTCOME_ADOPTED,
    FILE_UNREADABLE: OUTCOME_ADOPTED_WITH_CAUTION,
    FILE_UNSAFE: OUTCOME_REFUSED,
}

# A summary has to fit one screen even when twenty files are mixed: list at
# most this many names per outcome, then count the rest without listing them.
MAX_REPORT_NAMES = 3
#: Reasons are already bounded; the report shows this prefix so three of them
#: cannot fill the screen. The full reason stays in the observation record.
MAX_REPORT_REASON_CHARS = 60
#: Hard ceiling for the three sentences together (about twelve 80-column
#: lines). Each sentence gets an equal share, so twenty mixed files still fit
#: one screen.
MAX_REPORT_CHARS = 900
#: Per-sentence share: three sentences plus two newlines stay under the bound.
MAX_REPORT_SENTENCE_CHARS = (MAX_REPORT_CHARS - 2) // 3


@dataclass(frozen=True)
class ReportEntry:
    """One autostart file as the user's report names it.

    ``filename`` is ``<app_id>.desktop``: the name the installer writes and
    the one reconciliation reads, mounted from the same identity the decision
    layer used, so the report cannot rename or invent a file.
    """

    filename: str
    outcome: str
    reason: Optional[str] = None

    def __post_init__(self) -> None:
        if type(self.filename) is not str or not self.filename:
            raise ConsentError("a report entry needs a filename")
        if self.outcome not in OUTCOMES:
            raise ConsentError("unknown report outcome")
        if self.reason is not None and type(self.reason) is not str:
            raise ConsentError("a report reason must be text")


@dataclass(frozen=True)
class AutostartReport:
    """The sentences a user reads, plus the outcomes they were built from.

    ``sentences`` holds at most one sentence per outcome present, so a mixed
    run is three lines and never one blended count. ``left_alone`` names the
    files Canopy adopted with caution: they exist, they are untouched, and
    Canopy will neither manage nor remove them.
    """

    entries: Tuple[ReportEntry, ...]
    sentences: Tuple[str, ...]
    left_alone: Tuple[str, ...]
    clean: bool

    @property
    def text(self) -> str:
        """Return the report as the block a user reads, one sentence a line."""
        return "\n".join(self.sentences)

    def count(self, outcome: str) -> int:
        """Return how many entries carry ``outcome`` and nothing else."""
        return sum(1 for entry in self.entries
                   if entry.outcome == outcome)


def outcome_for(entry: object) -> str:
    """Return the reported outcome for one observation, without deciding it.

    Raises :class:`ConsentError` for anything that is not an
    :class:`ObservedEntry`, because a report must not silently skip a file it
    was asked to describe.
    """
    if not isinstance(entry, ObservedEntry):
        raise ConsentError("outcome_for needs an ObservedEntry")
    return OUTCOME_FOR_STATE[entry.state]


def _plural(count: int, singular: str, plural: str) -> str:
    return singular if count == 1 else plural


def _shown_reason(reason: Optional[str]) -> str:
    if not reason:
        return ""
    if len(reason) <= MAX_REPORT_REASON_CHARS:
        return reason
    return reason[:MAX_REPORT_REASON_CHARS - 3] + "..."


def _names(items: Tuple[ReportEntry, ...], limit: int) -> str:
    """List at most ``limit`` names, then count the rest without reasons."""
    shown = items[:limit]
    parts = []
    for item in shown:
        reason = _shown_reason(item.reason)
        parts.append(item.filename + (" (" + reason + ")" if reason
                                      else ""))
    text = ", ".join(parts)
    hidden = len(items) - limit
    if hidden:
        tail = "and %d more %s" % (hidden,
                                   _plural(hidden, "file", "files"))
        text = text + ", " + tail if text else tail
    return text


def _sentence(prefix: str, items: Tuple[ReportEntry, ...], suffix: str,
              budget: int) -> str:
    """Join one outcome into a sentence that fits ``budget`` characters.

    Names are dropped from the end until the sentence fits, so a hostile
    reason still leaves the count, the outcome word and the disposition
    intact -- the report shortens its evidence, never its verdict.
    """
    for limit in range(min(MAX_REPORT_NAMES, len(items)), -1, -1):
        text = prefix + _names(items, limit) + suffix
        if len(text) <= budget:
            return text
    raise ConsentError("report sentence exceeds the readable bound")


def _adopted_sentence(items: Tuple[ReportEntry, ...], total: int,
                      clean: bool, budget: int) -> str:
    count = len(items)
    entries = _plural(total, "entry", "entries")
    if clean:
        prefix = "All %d %s %s healthy and adopted: " % (
            total, entries, "is" if total == 1 else "are")
        return _sentence(prefix, items, "; Canopy manages and can remove " +
                         ("it." if total == 1 else "each one."), budget)
    prefix = "Adopted %d of %d %s: " % (count, total, entries)
    return _sentence(prefix, items, "; Canopy manages and can remove " +
                     ("it." if count == 1 else "them."), budget)


def _caution_sentence(items: Tuple[ReportEntry, ...], total: int,
                      budget: int) -> str:
    count = len(items)
    prefix = "Adopted with caution, %d of %d %s: " % (
        count, total, _plural(total, "entry", "entries"))
    suffix = ("; Canopy left %s exactly as found and will not manage or "
              "remove %s." % (
                  "that file" if count == 1 else "those files",
                  "it" if count == 1 else "them"))
    return _sentence(prefix, items, suffix, budget)


def _refused_sentence(items: Tuple[ReportEntry, ...], total: int,
                      budget: int) -> str:
    prefix = "Refused %d of %d %s: " % (
        len(items), total, _plural(total, "entry", "entries"))
    return _sentence(prefix, items, "; the autostart operation stopped "
                     "there and Canopy wrote nothing.", budget)


def report(observed: object) -> AutostartReport:
    """Summarise observations as one sentence per outcome.

    Pure and read-only: each verdict is copied from ``entry.state`` through
    :data:`OUTCOME_FOR_STATE`, never re-derived, so the same inputs produce
    the same adoptions, refusals and ``left_alone`` set with or without this
    function. Ordering is by filename, so a shuffled observation tuple still
    renders the same block.
    """
    if not isinstance(observed, (tuple, list)):
        raise ConsentError("observations must be a tuple")
    entries = []
    for item in observed:
        if not isinstance(item, ObservedEntry):
            raise ConsentError("observations must be ObservedEntry")
        entries.append(ReportEntry(
            item.app_id + ".desktop", outcome_for(item), item.reason))
    entries.sort(key=lambda item: item.filename)
    ordered = tuple(entries)
    total = len(ordered)

    if not total:
        sentences = ("No autostart entries were found; nothing was "
                     "adopted, left alone or refused.",)
        return AutostartReport(ordered, sentences, (), False)

    refused = tuple(e for e in ordered if e.outcome == OUTCOME_REFUSED)
    caution = tuple(e for e in ordered
                    if e.outcome == OUTCOME_ADOPTED_WITH_CAUTION)
    adopted = tuple(e for e in ordered if e.outcome == OUTCOME_ADOPTED)
    clean = not refused and not caution

    sentences = []
    if refused:
        sentences.append(_refused_sentence(
            refused, total, MAX_REPORT_SENTENCE_CHARS))
    if caution:
        sentences.append(_caution_sentence(
            caution, total, MAX_REPORT_SENTENCE_CHARS))
    if adopted:
        sentences.append(_adopted_sentence(
            adopted, total, clean, MAX_REPORT_SENTENCE_CHARS))
    text = "\n".join(sentences)
    if len(text) > MAX_REPORT_CHARS:
        raise ConsentError("report exceeds the readable bound")
    return AutostartReport(
        ordered, tuple(sentences),
        tuple(e.filename for e in caution), clean)


# --- documented filesystem boundary ---------------------------------------
# Everything below reads or writes only inside the caller-supplied root and is
# the sole place in this module where I/O happens.

def _paths(root: object) -> dict:
    base = Path(root)
    return {
        "root": base,
        "autostart": base / "autostart",
        "manifest": base / "autostart" / ".canopy-ownership.json",
    }


def _check_folders(paths: dict) -> None:
    for key in ("root", "autostart"):
        path = paths[key]
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ConsentError("unsafe registration directory")


def _read_ownership(paths: dict) -> Optional[OwnershipRecord]:
    manifest = paths["manifest"]
    if manifest.is_symlink() or not manifest.exists():
        return None
    if not manifest.is_file():
        return None
    # Same rule as entries: the bytes decide, the reported size never does.
    try:
        with manifest.open("rb") as handle:
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_MANIFEST_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8", "strict"))
    except (UnicodeError, ValueError):
        return None
    try:
        return parse_ownership(data)
    except ConsentError:
        return None


def _write_ownership(paths: dict, record: OwnershipRecord) -> None:
    manifest = paths["manifest"]
    temporary = manifest.with_name(manifest.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(ownership_payload(record))
    os.replace(temporary, manifest)
    manifest.chmod(0o600)


def _reason(exc: BaseException) -> str:
    """Return one bounded, control-free sentence for an I/O failure."""
    text = " ".join(("%s: %s" % (type(exc).__name__, exc)).split())
    return text[:MAX_REASON_CHARS]


def _read_observed(paths: dict) -> Tuple[ObservedEntry, ...]:
    folder = paths["autostart"]
    if not folder.exists():
        return ()
    entries = []
    for path in sorted(folder.glob("*.desktop")):
        app_id = path.stem or "invalid"
        try:
            if path.is_symlink():
                entries.append(ObservedEntry.unsafe(app_id, "symbolic link"))
                continue
            if not path.is_file():
                entries.append(ObservedEntry.unsafe(app_id, "not a regular file"))
                continue
            # The bytes are the verdict: one bounded read, one byte past the
            # allowance, and no ``st_size`` comparison anywhere.
            with path.open("rb") as handle:
                raw = handle.read(MAX_FILE_BYTES + 1)
        except OSError as exc:
            entries.append(ObservedEntry.unreadable(app_id, _reason(exc)))
            continue
        if len(raw) > MAX_FILE_BYTES:
            entries.append(ObservedEntry.unsafe(
                app_id,
                "content exceeds %d byte bound" % MAX_FILE_BYTES,
                digest=content_digest(raw[:MAX_FILE_BYTES])))
            continue
        try:
            text = raw.decode("utf-8", "strict")
            parsed = parse_entry(text)
        except (UnicodeError, ConsentError) as exc:
            entries.append(ObservedEntry.unsafe(app_id, _reason(exc)))
            continue
        entries.append(ObservedEntry(
            parsed.app_id,
            parsed.command,
            content_digest(raw),
            _field(text, "Hidden") == "false",
        ))
    return tuple(entries)


def observe(root: object) -> Tuple[ObservedEntry, ...]:
    """Return what every ``*.desktop`` entry inside ``root`` actually is.

    Read-only reconciliation view: each file is judged by a single bounded
    read, so the returned record says ``unreadable`` with a reason instead of
    inventing a digest, and never claims bytes that were not read.
    """
    paths = _paths(root)
    _check_folders(paths)
    return _read_observed(paths)


def register(root: object, entry: object, consent: object) -> str:
    """Register ``entry`` only when consent is ``granted``; refuse duplicates.

    Bounded I/O boundary: creates the autostart directory inside ``root`` when
    needed, writes one ``<app_id>.desktop`` and updates the ownership manifest.
    A genuinely unsafe entry (symlink, non-regular file, oversized or invalid
    payload), an unsafe directory or an unreadable manifest is refused before
    anything is written. An ``unreadable`` entry is not refused: it is left in
    place, never claimed as owned, and reported through :func:`status` /
    :func:`observe`, so a file the user actually has cannot be overwritten or
    duplicated to work around a failed read.
    """
    if not isinstance(entry, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    paths = _paths(root)
    _check_folders(paths)
    observed = _read_observed(paths)
    refused = [item for item in observed if item.state == FILE_UNSAFE]
    if refused:
        raise ConsentError("unsafe autostart entry: %s"
                           % (refused[0].reason or "unverifiable"))
    action = decide(consent, entry,
                    tuple(AutostartEntry(item.app_id, item.command)
                          for item in observed if item.state == FILE_OK))
    if action != WRITE:
        return action

    folder = paths["autostart"]
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = folder / (entry.app_id + ".desktop")
    if target.exists() or target.is_symlink():
        raise ConsentError("autostart path already exists; refusing overwrite")
    ownership = _read_ownership(paths)
    if ownership is None and paths["manifest"].exists():
        raise ConsentError("unsafe or unreadable ownership record")
    ownership = ownership or OwnershipRecord()

    payload = desktop_payload(entry)
    created = False
    try:
        with target.open("xb") as handle:
            created = True
            handle.write(payload)
        target.chmod(0o600)
        _write_ownership(paths, ownership.with_entry(
            entry.app_id, content_digest(payload)))
    except (OSError, ValueError):
        if created:
            target.unlink(missing_ok=True)
        raise
    return WRITE


def status(root: object, app_id: object) -> str:
    """Return the registration state for ``app_id`` inside ``root``.

    ``UNREADABLE`` means the entry exists but its bytes could not be read: it
    is reported, left untouched and not claimed as owned. ``UNSAFE`` means the
    directory holds an object that must not be trusted; callers refuse.
    """
    if type(app_id) is not str or not _ID.fullmatch(app_id):
        raise ConsentError("invalid application id")
    paths = _paths(root)
    try:
        _check_folders(paths)
    except ConsentError:
        return UNSAFE
    folder = paths["autostart"]
    if folder.exists() and (folder.is_symlink() or not folder.is_dir()):
        return UNSAFE
    return assess_status(app_id, _read_observed(paths), _read_ownership(paths))


def unregister(root: object, app_id: object) -> str:
    """Remove only an exact, owned entry; refuse duplicate or modified files.

    ``UNREADABLE`` and ``UNSAFE`` both remove nothing: ownership is an
    exact-byte claim and neither state can prove it.
    """
    state = status(root, app_id)
    if state == DUPLICATE:
        raise DuplicateEntryError("duplicate entries; removed nothing")
    if state != REGISTERED:
        # ``UNSAFE`` covers an unsafe object elsewhere in the directory, so the
        # sentence names the reported state instead of asserting this entry is
        # not owned -- that claim was never checked here.
        raise ConsentError(
            "not in the exact-byte owned state (%s); removed nothing" % state)
    paths = _paths(root)
    target = paths["autostart"] / (app_id + ".desktop")
    ownership = _read_ownership(paths)
    if ownership is None:
        raise ConsentError("ownership changed during removal")
    try:
        with target.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise ConsentError("entry vanished during removal") from exc
    if len(raw) > MAX_FILE_BYTES:
        raise ConsentError("entry changed size during removal")
    digest = content_digest(raw)
    if ownership.digest_for(app_id) != digest:
        raise ConsentError("ownership changed during removal")
    target.unlink()
    _write_ownership(paths, ownership.without(app_id))
    return UNREGISTERED
