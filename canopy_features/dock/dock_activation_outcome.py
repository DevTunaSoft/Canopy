"""The dock activation outcome table, including ``focused`` as a real outcome.

One tile click produces exactly one ``CANOPY_DOCK_ACTIVATED "<tile>" <outcome>``
line. PR #1114 defined the grammar and every outcome except one::

    launched | focused | preview | panel | refused:<reason>

``focused`` was documented and never produced, because Classic owned no focus
backend. Three unmerged PRs now own the three pieces:

* #1114 (``1b949c1d``) gives every tile an outcome and one log line per click;
* #1099 (``c468ae51``) raises the app's foreign window on FOCUS (xcb only,
  Wayland refuses), with ``WindowActivationState::liveWindowFor()`` as the
  only address it will use;
* #1115 (``0cdcda00``) produces that address from ``_NET_CLIENT_LIST`` with PID
  first, ``WM_CLASS`` second, disagreement left unattributed, at a 2000 ms
  cadence, and publishes ``["Canopy", app]`` grants.

This module is the table those three pieces meet in. It is a pure decision
fold: it never opens a display, a socket, a file or a process, never polls,
never launches and never raises anything. The compiled shell supplies facts and
performs the one action; this module says which single token that click earns.

The table (one row per click)
-----------------------------
| state | facts | intent | token | what the person sees |
|---|---|---|---|---|
| not installed | installed=false | REJECT | `refused:unavailable` | "Photos is not installed on this system" |
| present but hidden | installed=true, hidden=true | REJECT | `refused:hidden` | "Photos is present but hidden from this session" |
| stopped | installed=true, launch accepted, process observed alive | LAUNCH | `launched` | the application is running |
| stopped, launch unobservable | installed=true, launch accepted, no process name to watch | LAUNCH | `requested` | nothing extra: the request left |
| stopped, launch unobserved | installed=true, launch accepted, no live process matched | LAUNCH | `requested` | nothing extra: the request left |
| stopped, launch ended | installed=true, launch accepted, a pid existed and was then gone | LAUNCH | `refused:launch_unverified` | "Mail — the launch could not be verified" |
| stopped, launch refused | launcher launch returned false | LAUNCH | `refused:unavailable` | "Mail could not be launched" |
| running, attributed | owner row for the tile, xcb, grant, window id | FOCUS | `focused` | the app's window comes forward |
| running, no window | running=true, no addressable window id | FOCUS | `refused:no_window` | "Browser is running; focus is unavailable" |
| running, unattributed | running=true, only unattributed windows | FOCUS | `refused:no_window` | "Browser is running; focus is unavailable" |
| Wayland | running=true, backend=wayland | FOCUS | `refused:unsupported` | "Terminal is running; focus is unavailable" |
| xcb, no grant | running=true, no ("Canopy", tile) grant | REJECT | `refused:no_grant` | "Terminal is running; focus is unavailable" |
| launcher off | running=true, launcher_enabled=false | IGNORE | `refused:intent_ignore` | "Browser activation ignored: launcher disabled" |
| launcher off, stopped | running=false, launcher_enabled=false | REJECT | `refused:intent_reject` | "Mail cannot be launched: system app launching is off in this session" |

A ``launched`` detail is an observation, never a verdict
--------------------------------------------------------
A launch cannot report a window that has not mapped yet, so the detail after
``launched`` names what the shell saw and how long it watched. The 2026-12-07
round on the real Plasma 6 guest measured the first window of all five apps
that open one at 6.9-55.9 s cold; the earlier round's warm medians were kcalc
1.28 s, Music 3.80 s and Mail 12.53 s. The click may hold the GUI thread for
2000 ms and no longer, so a launch it cannot resolve then is handed to the
window observer's existing 2 s cadence for a derived 60 s (55.9 s slowest
measurement + one 2 s observation tick, rounded up to whole ten seconds). The
line is written when the question is answered, and it is still one line.

| detail | what it claims |
|---|---|
| `launch_window=found window=<id> raise=<a\|f> latency_ms=<n>` | the tile's window appeared inside the 2000 ms click bound |
| `launch_window=late window=<id> raise=<a\|f> latency_ms=<n>` | the window appeared after the click bound but inside the observation bound; the latency is the one observed |
| `launch_window=not_found waited_ms=<n>` | the observation bound elapsed and no window was ever attributed to this tile -- the only token that asserts an absence, now earned by watching the whole bound |
| `launch_window=unsupported` | this backend has no observer, so the question cannot be asked |

``pending`` is gone. It meant "we stopped looking" and was the permanent state
of every successful cold launch, which made it a promise that never resolved.
``not_found`` now means the shell looked for the whole measured bound and saw
nothing. There is no ``unattributable`` arm either: a dock click always names
one of the eight approved labels, and every label carries a token in both
compiled tables (the token-parity test holds ``main.cpp`` to them), so no click
can ever be unobservable -- the predicate that decided it was always true, and
a branch a reader cannot reach reads like a live one. A launch with no tile --
kcalc started outside the shell -- is not a click at all and writes no
activation line; its silence is the contract, recorded in
``docs/decisions/ADR-0009-unmanaged-launch-silence.md``. The round harness reads
all three window tokens and keeps the product's own word on the row
(``product_claim=found|late|not_found``).

``launched`` requires an observation, not an acceptance
-------------------------------------------------------
An accepted request is not a start. GIO's ``g_app_info_launch()`` returns TRUE
when the hand-off was accepted -- it can reach a D-Bus activation that nobody
answers and still return TRUE -- so a click built on that bool claimed
``launched`` for a spawn nobody watched (measured on the guest at 4eaf1fba: no
process, no window, a ``launched`` line). ``launch_accepted`` is therefore only
the first gate. ``launch_observed`` is the second and it is the one that earns
``launched``: ``True`` means a process was seen and was still alive after the
caller's bounded wait.

Not observed is not the same as observed to fail
------------------------------------------------
The two remaining states are told apart by *who* watched the attempt:

* ``launch_ended`` -- a process this tree spawned was handed to it as a pid,
  that pid existed, and it was gone before the bounded wait finished. This is
  an observation and it resolves to ``refused:launch_unverified`` with a card
  naming the tile: the launch did not survive.
* neither ``launch_observed`` nor ``launch_ended`` -- the request was accepted
  and nothing was seen either way. That covers a GIO launch whose entry named
  no program, a GIO launch that matched no live process, and a spawn that
  returned no pid. It resolves to ``requested`` with no card.

``refused:launch_unverified`` is therefore reserved for a launch this tree
watched die. Showing it for an accepted GIO request was a failure claim about
a launch nobody had seen fail: the hand-off runs in the session bus, a
single-instance application forwards to a process that started earlier, and a
launcher can fork the real application and exit. Every one of those opens the
application while matching nothing in the process table.

What ``launch_observed=True`` does not prove: a live pid is not a window. A
terminal that failed to connect to the display and is still retrying is alive
and windowless. Until #1115's window observer lands, "alive after N ms" is the
strongest claim this tree can make and is never described as a window.

A name-based observation does not prove more than a pid one. The GIO route
watches the process name it resolved from the same desktop entry, so
``launch_observed=True`` there means "a live process of that name started after
the request". It still does not cover a launcher process that forks the real
application and exits, a single-instance application that hands the request to
an instance that was already running, or an application whose executable name
differs from its process name. Those clicks report a weaker token than the
truth; none of them reports a failure.

``requested`` is the third answer
---------------------------------
A GIO launch can be accepted for an entry that names no program at all (no
Exec, no desktop id). Nothing can then be observed, so neither ``launched`` nor
a refusal is true: the application may well be on screen. ``launch_unobservable``
marks that click and it resolves to the bare token ``requested`` -- no card, no
refusal reason, and no claim beyond "the request left this process". It is
deliberately not folded into ``refused:launch_unverified``: that one is shown on
the dock card as a failure to verify, which for an unobservable entry would be
the same lie in the opposite direction.

In-window tiles keep their one action and never reach the focus branch:
``Files`` -> ``preview`` (or ``refused:no_preview``), ``Settings`` ->
``panel`` (or ``refused:no_target``), ``Trash`` -> ``preview`` of the Trash
folder (or ``refused:no_trash_location``).

A ``preview`` outcome names the state the view is in after the click:
``preview opened`` or ``preview closed``. Files is a toggle, and one
directionless token told the reader the opposite of the screen on half its
clicks (the click round measured the panel closing while the line said
``preview``). ``decide()`` therefore refuses to fold a preview without the
observed ``preview_visible`` fact, and the word is derived from that boolean
by ``preview_state()`` rather than chosen by a caller.

The ordering rule between ``launched`` and ``focused``
------------------------------------------------------
Liveness is tested first and it is absolute. A tile with any liveness evidence
resolves inside the FOCUS family and can never resolve to LAUNCH, whatever its
window, grant or backend state. Only a tile with no liveness evidence may
resolve to LAUNCH, and only when it is installed and the launcher is enabled.
Therefore:

* a click on a running app never launches a second instance -- when the window
  cannot be addressed it is ``refused:no_window``, not ``launched``;
* a click on a stopped app never reports ``focused`` -- it owns no window, so
  the focus branch is unreachable for it.

A window id is never an input. The address is derived from the windows whose
published owner is exactly the tile, so a window attributed to another app
cannot be raised even by a caller that wants to. ``focused`` also requires the
grant, the xcb backend and an accepted raise, in that order.

What ``focused`` claims, and what it does not
---------------------------------------------
``focused`` claims that an activation request was handed to the window system
for the tile's own live window id. That is the same epistemic level as
``launched``, which claims GIO accepted a launch request, not that a window
appeared. The stronger evidence is now available and is reported **beside**
the claim, never instead of it.

``observed_active`` is a closed vocabulary: ``active`` (the raised id is now
``_NET_ACTIVE_WINDOW``), ``other_active`` (a different window is active, or
the request named none), ``not_observed`` (no readable property, no active
window, or no observer) and ``unsupported`` (a platform with no observer).
A read-back that disagrees does **not** downgrade the click to a refusal: the
window manager may honour the request late, and a missing observer must never
turn a successful raise into a failure. The disagreement is the signal, and it
rides on the same activation line as the request::

    CANOPY_DOCK_ACTIVATED "Browser" focused requested=4194307 observed=4194311 active=other_active

Non-claims: no Qt, no X server, no window manager and no Mint guest is touched
here. ``SYNTHETIC`` -- every fact below is constructed by the caller and every
assertion in the companion test module is a pure fold.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Optional, Tuple

from canopy_features.dock.click_intents import APPROVED_DOCK_NAMES

__all__ = [
    "BARE_OUTCOMES",
    "BACKENDS",
    "OBSERVED_ACTIVE_STATES",
    "MAX_WINDOW_ID",
    "OUTCOMES",
    "REASONS",
    "REFUSAL_PREFIX",
    "PREVIEW_STATES",
    "SURFACES",
    "TILES",
    "VERIFICATION_NONE",
    "VERIFICATION_READ_BACK",
    "VERIFICATION_REQUEST",
    "ClickFacts",
    "Outcome",
    "WindowFact",
    "OutcomeError",
    "addressable_window",
    "decide",
    "is_running",
    "preview_state",
    "resolve_intent",
]

# The bare outcome tokens. PR #1114 shipped the first three and documented
# `focused`; this table adds exactly that one token, and `requested`: the launch
# whose entry named no program to watch, so neither a start nor a failure can
# be claimed.
BARE_OUTCOMES = ("launched", "focused", "preview", "panel", "requested")
OUTCOMES = frozenset(BARE_OUTCOMES)
REFUSAL_PREFIX = "refused:"

# A `preview` outcome names the state the view is in *after* the click. The
# Files tile is a toggle, so one directionless token reported the opposite of
# the screen on half its clicks; ``preview opened`` and ``preview closed`` is
# the state a person can compare with what they are looking at.
PREVIEW_STATES = ("opened", "closed")

# Every reason the table can carry inside `refused:<reason>`. The first three
# already exist in #1114; the focus reasons are new values under the existing
# `refused:` form, not new bare tokens. `launch_unverified` is the launch
# counterpart of `raise_failed`: a pid this tree was handed existed and was then
# gone, so the launch was watched and did not survive. It is NOT the token for
# an accepted request that simply matched nothing.
REASONS = frozenset({
    "unavailable",       # not installed, or the launcher refused (existing)
    "intent_ignore",     # launcher disabled on a running app (existing)
    "intent_reject",     # launcher disabled on a stopped app (existing)
    "no_preview",        # Files view unavailable (existing)
    "no_target",         # Settings panel unavailable (existing)
    "no_trash_location",  # no session Trash folder (existing)
    "launch_unverified",  # accepted, but no live process was observed
    "no_grant",          # running, but ("Canopy", tile) was never granted
    "unsupported",       # the backend cannot carry an activation request
    "no_window",         # no addressable window owned by the tile
    "raise_failed",      # xcb and addressable, but the request was not accepted
    "hidden",            # an entry exists; this session's desktop does not show it
})

# #1114's tile order. `Trash` is a location, not an approved application.
TILES = ("Browser", "Mail", "Files", "Calendar", "Photos", "Music",
         "Terminal", "Settings", "Trash")
if set(TILES) != APPROVED_DOCK_NAMES | {"Trash"}:  # pragma: no cover
    raise RuntimeError("dock tile set changed; the outcome table must be reviewed")

SURFACES = MappingProxyType({
    "Browser": "app", "Mail": "app", "Calendar": "app", "Photos": "app",
    "Music": "app", "Terminal": "app",
    "Files": "preview", "Settings": "panel", "Trash": "location",
})

BACKENDS = ("xcb", "wayland", "headless")

INTENTS = frozenset({"FOCUS", "LAUNCH", "REJECT", "IGNORE", "PREVIEW", "PANEL"})

VERIFICATION_NONE = ""
VERIFICATION_REQUEST = "request"
VERIFICATION_READ_BACK = "read_back"

# The closed vocabulary of the observed-active read-back. `focused` keeps its
# meaning (the raise was accepted); these values ride beside it on the same
# line and are never a gate on the outcome.
ACTIVE = "active"
OTHER_ACTIVE = "other_active"
NOT_OBSERVED = "not_observed"
UNSUPPORTED = "unsupported"
OBSERVED_ACTIVE_STATES = (ACTIVE, OTHER_ACTIVE, NOT_OBSERVED, UNSUPPORTED)

MAX_WINDOW_ID = 0xFFFF_FFFF


class OutcomeError(ValueError):
    """A fact the table cannot interpret. Never a policy outcome."""


def _check_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(name + " must be a bool")
    return value


def preview_state(visible: bool) -> str:
    """The one word a preview click reports for the state it produced.

    This is the whole contract: the word is computed from the observed boolean
    the caller read off the view, never chosen by the caller. A line that says
    ``opened`` therefore means the view was visible when the click finished.
    """
    _check_bool(visible, "preview visible")
    return "opened" if visible else "closed"


@dataclass(frozen=True)
class WindowFact:
    """One window as the observer saw it, including rows it refused to attribute.

    ``owner`` is the published attribution (``""`` when the observer withheld
    one). ``pid_app`` and ``class_app`` are the two evidence channels after they
    were resolved against the approved table. A row is *unattributed* when
    ``owner`` is empty; it still carries its evidence so the click can refuse
    instead of launching a second instance.
    """

    window_id: int
    owner: str = ""
    pid_app: str = ""
    class_app: str = ""

    def __post_init__(self) -> None:
        if type(self.window_id) is not int or isinstance(self.window_id, bool):
            raise TypeError("window id must be an int")
        if not 1 <= self.window_id <= MAX_WINDOW_ID:
            raise OutcomeError("window id out of range")
        for name, value in (("owner", self.owner), ("pid app", self.pid_app),
                            ("class app", self.class_app)):
            if type(value) is not str:
                raise TypeError(name + " must be a string")
            if value and value not in TILES:
                raise OutcomeError("unknown app id: " + value)
        if self.owner:
            # A published owner must be what its own evidence says. This is the
            # structural half of "never raise the wrong application": a caller
            # cannot label a disagreeing window as belonging to the tile.
            for name, value in (("pid", self.pid_app), ("class", self.class_app)):
                if value and value != self.owner:
                    raise OutcomeError(
                        "attributed window disagrees with its " + name + " evidence")


@dataclass(frozen=True)
class ClickFacts:
    """Everything one click is allowed to know. All defaults fail closed."""

    tile: str
    installed: bool = False
    # An allowlisted desktop entry exists but this session's desktop is told
    # not to show it (NoDisplay, Hidden, or an OnlyShowIn that excludes it).
    # It is the opposite of absence and may not be reported as one, so it is a
    # fact of its own rather than a second meaning for ``installed=False``.
    hidden: bool = False
    running: bool = False
    backend: str = "xcb"
    authorised: bool = False
    launcher_enabled: bool = True
    windows: Tuple[WindowFact, ...] = ()
    raise_accepted: Optional[bool] = None
    # Legacy three-state read-back. It is retained as an input alias but is
    # OBSERVATIONAL: `False` no longer downgrades the click. The explicit
    # observed_active/observed_window pair is preferred.
    read_back: Optional[bool] = None
    observed_active: str = NOT_OBSERVED
    observed_window: int = 0
    launch_accepted: Optional[bool] = None
    # Did the caller *see* a live process after its bounded wait? None and
    # False both mean "not observed"; only True can produce `launched`. The GIO
    # route supplies it from a process name it resolved from the same desktop
    # entry, because g_app_info_launch() reports no pid.
    launch_observed: Optional[bool] = None
    # True when a pid this tree spawned was observed to exist and then to be
    # gone inside the bounded wait, i.e. the launch was watched and did not
    # survive. This -- not a mere failure to observe -- is what earns
    # `refused:launch_unverified`. Only valid together with
    # launch_accepted=True and never with launch_observed=True.
    launch_ended: bool = False
    # True when the launch was accepted but the entry named no program at all to
    # watch (no Exec, no desktop id). Nothing may then be claimed beyond the
    # request itself: the click is `requested`, never `launched` and never a
    # failure. Only valid together with launch_accepted=True.
    launch_unobservable: bool = False
    surface_available: bool = True
    # For the in-window preview tiles: the visible state the click produced,
    # read from the view afterwards. None is "the caller did not observe", and
    # a preview outcome may not be reported without it.
    preview_visible: Optional[bool] = None

    def __post_init__(self) -> None:
        if type(self.tile) is not str:
            raise TypeError("tile must be a string")
        if self.tile not in TILES:
            raise OutcomeError("unknown dock tile: " + self.tile)
        for name in ("installed", "hidden", "running", "authorised", "launcher_enabled",
                     "surface_available", "launch_unobservable", "launch_ended"):
            _check_bool(getattr(self, name), name)
        if self.hidden and not self.installed:
            # The entry exists, so "installed" is what the table means by it.
            # Letting both be false would re-create the conflation this field
            # was added to separate.
            raise OutcomeError("a hidden entry is present: installed must be true")
        if type(self.backend) is not str:
            raise TypeError("backend must be a string")
        if self.backend not in BACKENDS:
            raise OutcomeError("unknown backend: " + self.backend)
        if type(self.windows) is not tuple:
            raise TypeError("windows must be a tuple")
        seen = set()
        for window in self.windows:
            if not isinstance(window, WindowFact):
                raise TypeError("windows must contain WindowFact values")
            if window.window_id in seen:
                # One X window id names one window; two rows with the same id
                # would let a fold invent two addresses for one click.
                raise OutcomeError("duplicate window id")
            seen.add(window.window_id)
        for name, value in (("raise_accepted", self.raise_accepted),
                            ("read_back", self.read_back),
                            ("launch_accepted", self.launch_accepted),
                            ("launch_observed", self.launch_observed),
                            ("preview_visible", self.preview_visible)):
            if value is not None:
                _check_bool(value, name)
        if type(self.observed_active) is not str:
            raise TypeError("observed_active must be a string")
        if self.observed_active not in OBSERVED_ACTIVE_STATES:
            raise OutcomeError("observed_active outside the closed vocabulary")
        if type(self.observed_window) is not int \
                or isinstance(self.observed_window, bool):
            raise TypeError("observed_window must be an int")
        if not 0 <= self.observed_window <= MAX_WINDOW_ID:
            raise OutcomeError("observed_window out of range")
        # A caller that still supplies the legacy flag gets a consistent
        # observation. It never changes the token; it only fills the field.
        if self.read_back is not None and self.observed_active == NOT_OBSERVED:
            object.__setattr__(
                self, "observed_active",
                ACTIVE if self.read_back else OTHER_ACTIVE)
        if self.read_back is True and self.observed_active == OTHER_ACTIVE:
            raise OutcomeError("read_back and observed_active disagree")
        if self.read_back is False and self.observed_active == ACTIVE:
            raise OutcomeError("read_back and observed_active disagree")
        # An unobservable launch is by definition one the OS accepted; a caller
        # that pairs it with a refusal would be asking for both the request and
        # the absence of one.
        if self.launch_unobservable and self.launch_accepted is not True:
            raise OutcomeError(
                "launch_unobservable requires an accepted launch")
        # A pid that was handed over and then went away is also an accepted
        # launch, and it cannot also have been observed alive.
        if self.launch_ended and self.launch_accepted is not True:
            raise OutcomeError("launch_ended requires an accepted launch")
        if self.launch_ended and self.launch_observed is True:
            raise OutcomeError(
                "a launch cannot both be observed alive and seen to end")


@dataclass(frozen=True)
class Outcome:
    """The single line one click earns, plus the cause and the companion log."""

    tile: str
    intent: str
    token: str
    reason: str = ""
    window_id: int = 0
    verification: str = VERIFICATION_NONE
    message: str = ""
    focus_log: str = ""
    # The observed direction of a `preview` click: "opened" or "closed", read
    # from the view after the click. Empty only for outcomes that are not the
    # preview toggle.
    detail: str = ""
    observed_active: str = NOT_OBSERVED
    observed_window: int = 0

    def __post_init__(self) -> None:
        if self.intent not in INTENTS:
            raise OutcomeError("unknown intent: " + self.intent)
        if self.token in OUTCOMES:
            expected = ""
        elif self.token.startswith(REFUSAL_PREFIX):
            expected = self.token[len(REFUSAL_PREFIX):]
            if expected not in REASONS:
                raise OutcomeError("unknown refusal reason: " + expected)
            if self.reason != expected:
                raise OutcomeError("refusal reason and token disagree")
        else:
            raise OutcomeError("token outside the documented grammar: " + self.token)
        if expected:
            if self.verification != VERIFICATION_NONE:
                raise OutcomeError("a refusal cannot carry a verification")
            if not self.message.startswith(self.tile + " "):
                raise OutcomeError("a refusal must name its tile on a surface")
        elif self.token == "focused":
            if self.verification not in (VERIFICATION_REQUEST,
                                         VERIFICATION_READ_BACK):
                raise OutcomeError("focused requires a verification basis")
            if self.window_id < 1:
                raise OutcomeError("focused requires the window it raised")
        else:
            if self.verification != VERIFICATION_NONE:
                raise OutcomeError("only focused carries a verification")
            if self.reason:
                raise OutcomeError("a non-refusal has no reason")
        if not expected:
            if self.message:
                raise OutcomeError("a successful outcome carries no refusal message")
            if self.token != "focused" and self.window_id:
                raise OutcomeError("only focused names the window it raised")
        if self.window_id < 0:
            raise OutcomeError("window id must not be negative")
        if self.focus_log.startswith("CANOPY_DOCK_ACTIVATED"):
            raise OutcomeError("a click writes exactly one activation line")
        if self.observed_active not in OBSERVED_ACTIVE_STATES:
            raise OutcomeError("observed_active outside the closed vocabulary")
        if type(self.observed_window) is not int \
                or isinstance(self.observed_window, bool):
            raise TypeError("observed_window must be an int")
        if not 0 <= self.observed_window <= MAX_WINDOW_ID:
            raise OutcomeError("observed_window out of range")
        if self.token != "focused" and self.observed_active != NOT_OBSERVED:
            raise OutcomeError("only focused carries an observation")
        if self.detail:
            if self.token != "preview":
                raise OutcomeError("only a preview names a view state")
            if self.detail not in PREVIEW_STATES:
                raise OutcomeError("unknown preview state: " + self.detail)

    @property
    def line(self) -> str:
        """The #1114 line, with the observation beside a focused token.

        Non-FOCUS outcomes keep the original shape. A ``focused`` line carries
        what was requested and what is now active on the same line, so the two
        claims are distinguishable by a grep.
        """
        line = 'CANOPY_DOCK_ACTIVATED "%s" %s' % (self.tile, self.token)
        if self.detail:
            line += " " + self.detail
        if self.token == "focused":
            line += " requested=%d observed=%d active=%s" % (
                self.window_id, self.observed_window, self.observed_active)
        return line

    @property
    def refused(self) -> bool:
        return self.token.startswith(REFUSAL_PREFIX)


def is_running(facts: ClickFacts) -> bool:
    """Liveness, with a window owned by the tile as a monotonic second source.

    A caller cannot report a tile as stopped while handing over a window the
    observer attributed to it: that would resolve to LAUNCH and start a second
    instance. Liveness may only be raised here, never lowered.
    """
    return facts.running or any(w.owner == facts.tile for w in facts.windows)


def addressable_window(facts: ClickFacts) -> int:
    """The lowest live window id whose published owner is exactly the tile.

    Mirrors ``WindowActivationState::liveWindowFor()``. A window owned by
    another app is not a candidate; 0 means "no address", never "guess".
    """
    owned = [w.window_id for w in facts.windows if w.owner == facts.tile]
    return min(owned) if owned else 0


def resolve_intent(facts: ClickFacts) -> str:
    """The intent gate: FOCUS/LAUNCH/REJECT/IGNORE plus the in-window surfaces.

    This is ``WindowActivationState::resolveActivation`` with the surface tiles
    separated out. Liveness is tested before installation, so a running app is
    never LAUNCH even when it has no desktop entry.
    """
    if not isinstance(facts, ClickFacts):
        raise TypeError("facts must be ClickFacts")
    surface = SURFACES[facts.tile]
    if surface != "app":
        return "PANEL" if surface == "panel" else "PREVIEW"
    if is_running(facts):
        if not facts.launcher_enabled:
            return "IGNORE"
        return "FOCUS" if facts.authorised else "REJECT"
    if facts.installed and facts.launcher_enabled and not facts.hidden:
        return "LAUNCH"
    return "REJECT"


def _refusal(facts: ClickFacts, intent: str, reason: str, message: str,
             window_id: int = 0, focus_log: str = "") -> Outcome:
    return Outcome(facts.tile, intent, REFUSAL_PREFIX + reason, reason=reason,
                   window_id=window_id, message=message, focus_log=focus_log)


def _focus_log(tile: str, cause: str) -> str:
    return 'CANOPY_DOCK_FOCUS_RAISE_FAILED "%s" %s' % (tile, cause)


def _decide_surface(facts: ClickFacts, surface: str) -> Outcome:
    if surface == "panel":
        if not facts.surface_available:
            # The one fact this table holds is that the panel target is not
            # usable; "unavailable" alone named neither the surface nor why.
            return _refusal(facts, "PANEL", "no_target",
                            facts.tile + " could not be opened: no usable "
                            "panel target")
        return Outcome(facts.tile, "PANEL", "panel")
    if surface == "location":
        if not facts.surface_available:
            return _refusal(facts, "PREVIEW", "no_trash_location",
                            facts.tile + " \u2014 no Trash folder on this system")
        if facts.preview_visible is None:
            raise OutcomeError(
                "a preview must report the state it produced")
        return Outcome(facts.tile, "PREVIEW", "preview",
                       detail=preview_state(facts.preview_visible))
    # Files: the frozen delegate has exactly one action, so a running Files app
    # still previews and never raises. `focused` is not this tile's outcome.
    if not facts.surface_available:
        return _refusal(facts, "PREVIEW", "no_preview",
                        facts.tile + " preview was not created in this session")
    # The tile is a toggle. Its line names the direction the click produced, so
    # `preview opened` can never be read as the panel closing.
    if facts.preview_visible is None:
        raise OutcomeError("a preview must report the state it produced")
    return Outcome(facts.tile, "PREVIEW", "preview",
                   detail=preview_state(facts.preview_visible))


def decide(facts: ClickFacts) -> Outcome:
    """One click -> one outcome, one line, one visible consequence."""
    if not isinstance(facts, ClickFacts):
        raise TypeError("facts must be ClickFacts")
    surface = SURFACES[facts.tile]
    if surface != "app":
        return _decide_surface(facts, surface)

    intent = resolve_intent(facts)

    if intent == "LAUNCH":
        if facts.launch_accepted is None:
            raise OutcomeError(
                "launch_accepted is required: a click cannot log launched "
                "without a launch attempt")
        if not facts.launch_accepted:
            return _refusal(facts, intent, "unavailable",
                            facts.tile + " could not be launched")
        # Accepted, but the entry named no program to watch. Neither a start
        # nor a failure is true, so the click claims only the request and shows
        # nothing: `requested` is the honest third answer.
        if facts.launch_unobservable:
            return Outcome(facts.tile, intent, "requested")
        # An accepted request is not a start. Only an observed live process
        # earns `launched`.
        if facts.launch_observed is True:
            return Outcome(facts.tile, intent, "launched")
        # A pid this tree was handed existed and was then gone: that is an
        # observation, and the click may say the launch did not survive.
        if facts.launch_ended:
            return _refusal(facts, intent, "launch_unverified",
                            facts.tile + " \u2014 the launch could not be verified")
        # Accepted and nothing seen either way. No card: an accepted GIO
        # request that matched no process is not evidence that the
        # application failed to open.
        return Outcome(facts.tile, intent, "requested")

    if intent == "REJECT" and is_running(facts):
        # Running without an authorization grant. No raise is attempted, so
        # there is no companion line to explain: the token names the cause.
        return _refusal(facts, intent, "no_grant",
                        facts.tile + " is running; focus is unavailable")

    if intent == "REJECT":
        if not facts.launcher_enabled:
            # Installed but the launcher is off: nothing may start and nothing
            # may be raised. "Activation ignored" describes a running app; a
            # stopped one was never activated at all, so the sentence names the
            # condition that actually stopped it.
            return _refusal(facts, intent, "intent_reject",
                            facts.tile + " cannot be launched: system app "
                            "launching is off in this session")
        if facts.hidden:
            # An entry exists and this session does not show it. Absence is a
            # different fact and saying it here would be false about the
            # machine.
            return _refusal(facts, intent, "hidden",
                            facts.tile + " is present but hidden from this session")
        return _refusal(facts, intent, "unavailable",
                        facts.tile + " is not installed on this system")

    if intent == "IGNORE":
        return _refusal(facts, intent, "intent_ignore",
                        facts.tile + " activation ignored: launcher disabled")

    # intent == "FOCUS" from here on.
    message = facts.tile + " is running; focus is unavailable"
    if facts.backend != "xcb":
        # Wayland gives no client a way to address another client's surface.
        return _refusal(facts, intent, "unsupported", message,
                        focus_log=_focus_log(facts.tile, "unsupported-backend"))

    window_id = addressable_window(facts)
    if not window_id:
        return _refusal(facts, intent, "no_window", message,
                        focus_log=_focus_log(facts.tile, "no-live-window"))

    if facts.raise_accepted is None:
        raise OutcomeError(
            "raise_accepted is required: a click cannot log focused without "
            "an activation attempt")
    if not facts.raise_accepted:
        return _refusal(facts, intent, "raise_failed", message,
                        window_id=window_id,
                        focus_log=_focus_log(facts.tile, "request-refused"))

    verification = VERIFICATION_REQUEST
    observed_active = facts.observed_active
    observed_window = facts.observed_window
    if observed_active in (ACTIVE, OTHER_ACTIVE):
        # A read-back happened. It is recorded, never used to rewrite the
        # outcome: `focused` still means the raise request was accepted.
        verification = VERIFICATION_READ_BACK
        if observed_active == ACTIVE and observed_window == 0:
            observed_window = window_id

    return Outcome(
        facts.tile, intent, "focused", window_id=window_id,
        verification=verification,
        observed_active=observed_active,
        observed_window=observed_window,
        focus_log='CANOPY_DOCK_FOCUS_RAISE_REQUESTED "%s" %d'
                  % (facts.tile, window_id),
    )
