"""Offline policy for optional visual effects with hard low-resource defaults.

Pure decision logic: no Qt import, no timer, no thread, no filesystem, socket
or environment access. A trusted host calls :func:`resolve` and honours the
returned :class:`EffectsPlan`; this module never starts, renders or polls an
effect itself, and it does not read the user's session settings.

Hard policy, unoverridable by any toggle, profile or budget:

* perpetual (infinite) animation is always disabled;
* always-on blur and live wallpaper are always disabled;
* an enabled effect set never costs more than the effective profile budget;
* a profile is a budget ceiling, and ``powersaver`` forces a zero budget.

The profile vocabulary is shared with ``feature_overrides`` (the authoritative
five user-selectable profiles); ``auto`` resolves to one of them through
:func:`feature_overrides.select_auto_profile` from bounded caller signals.
Defaults stay hard low-resource: no argument, or profile ``powersaver``, yields
budget 0 so every optional effect is off. ``release_approved`` and
``desktop_proven`` are always False - resolving a plan proves nothing about a
running desktop, and wiring it into the compiled Classic Qt app is future
work.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

from canopy_features.performance.feature_overrides import (
    AUTO_PROFILE, USER_PROFILES, OverrideError, select_auto_profile,
)

MAX_BUDGET = 5
DEFAULT_PROFILE = "powersaver"

PERPETUAL_FORBIDDEN = "perpetual_effect_forbidden"
NOT_REQUESTED = "not_requested"
OVER_BUDGET = "over_budget"

DENIALS: Tuple[str, ...] = (
    PERPETUAL_FORBIDDEN, NOT_REQUESTED, OVER_BUDGET,
)

HARD_RULES: Tuple[str, ...] = (
    "perpetual_animation_disabled",
    "always_on_blur_disabled",
    "live_wallpaper_disabled",
    "profile_budget_is_ceiling",
    "powersaver_profile_forces_zero_budget",
)


class PolicyError(ValueError):
    """Invalid, unknown or unbounded effects-policy input."""


@dataclass(frozen=True)
class Effect:
    """One optional effect: its name, relative cost and permanence."""

    name: str
    cost: int
    perpetual: bool
    note: str

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name:
            raise PolicyError("effect name must be a non-empty string")
        if type(self.cost) is not int or not 0 < self.cost <= MAX_BUDGET:
            raise PolicyError("effect cost must be an int in 1..%d" % MAX_BUDGET)
        if type(self.perpetual) is not bool:
            raise PolicyError("effect perpetual flag must be a bool")
        if type(self.note) is not str:
            raise PolicyError("effect note must be a string")


# Declared once, in enable-priority order. The set is fixed: effects cannot be
# registered at runtime, so input size and cost are bounded by construction.
EFFECTS: Tuple[Effect, ...] = (
    Effect("ui_transitions", 1, False, "short one-shot control transitions"),
    Effect("dock_hover_scale", 1, False, "one-shot dock hover scale"),
    Effect("menu_fade", 1, False, "short one-shot menu fade"),
    Effect("window_shadow", 2, False, "static window shadow"),
    Effect("translucency", 3, False, "static translucent surfaces"),
    Effect("always_on_blur", 4, True, "forbidden: constant blur"),
    Effect("live_wallpaper", 5, True, "forbidden: animated wallpaper"),
    Effect("infinite_animation", 5, True, "forbidden: perpetual animation"),
)

# One authoritative profile vocabulary shared with feature_overrides. Budgets
# are monotonically increasing tiers; powersaver is the zero-budget floor.
PROFILE_BUDGETS: Mapping[str, int] = {
    "powersaver": 0,
    "battery": 1,
    "balanced": 2,
    "performance": 4,
    "maximum": 5,
}
PROFILES: Tuple[Tuple[str, int], ...] = tuple(
    (name, PROFILE_BUDGETS[name]) for name in USER_PROFILES)
PROFILE_NAMES: Tuple[str, ...] = tuple(name for name, _ in PROFILES)


@dataclass(frozen=True)
class EffectsPlan:
    """A bounded, auditable decision for every declared effect."""

    profile: str
    budget: int
    used_budget: int
    remaining_budget: int
    decisions: Tuple[Tuple[str, bool], ...]
    denied: Tuple[Tuple[str, str], ...]
    enabled: Tuple[str, ...]
    hard_rules: Tuple[str, ...] = HARD_RULES
    release_approved: bool = False
    desktop_proven: bool = False

    def is_enabled(self, name: str) -> bool:
        """Return the decision for ``name``; unknown effects are refused."""
        for effect_name, value in self.decisions:
            if effect_name == name:
                return value
        raise PolicyError("unknown effect: %s" % str(name)[:40])

    def denial(self, name: str) -> Optional[str]:
        """Return the reason ``name`` was denied, or None when it was enabled."""
        for effect_name, reason in self.denied:
            if effect_name == name:
                return reason
        if self.is_enabled(name):
            return None
        raise PolicyError("unknown effect: %s" % str(name)[:40])


def known_effects() -> Tuple[str, ...]:
    """Return the fixed tuple of effect names this policy understands."""
    return tuple(effect.name for effect in EFFECTS)


def _checked_toggles(toggles: Optional[Mapping[str, bool]]) -> Dict[str, bool]:
    if toggles is None:
        return {}
    if not isinstance(toggles, dict):
        raise PolicyError("effect toggles must be a dict")
    if len(toggles) > len(EFFECTS):
        raise PolicyError("too many effect toggles")
    known = set(known_effects())
    checked = {}
    for name, value in toggles.items():
        if type(name) is not str or name not in known:
            raise PolicyError("unknown effect: %s" % str(name)[:40])
        if type(value) is not bool:
            raise PolicyError("invalid effect toggle for %s" % name)
        checked[name] = value
    return checked


def _profile_budget(profile: object) -> int:
    if type(profile) is not str:
        raise PolicyError("unknown performance profile")
    for name, budget in PROFILES:
        if name == profile:
            return budget
    raise PolicyError("unknown performance profile")


def _effective_budget(profile: str, budget: Optional[int]) -> int:
    ceiling = _profile_budget(profile)
    if budget is None:
        value = ceiling
    else:
        if type(budget) is not int or not 0 <= budget <= MAX_BUDGET:
            raise PolicyError("invalid effect budget")
        value = budget
    value = min(value, ceiling)
    if profile == DEFAULT_PROFILE:
        value = 0
    return value


def resolve(
    toggles: Optional[Mapping[str, bool]] = None,
    profile: str = DEFAULT_PROFILE,
    budget: Optional[int] = None,
    signals: Optional[Mapping[str, object]] = None,
) -> EffectsPlan:
    """Resolve requested effect toggles into a bounded, auditable plan.

    An effect is enabled only when it is requested, not perpetual, and its
    cost still fits the effective budget in declaration priority order. A
    refusal is a denial with a reason, never a silent downgrade. ``auto`` is
    resolved to a concrete profile via bounded caller ``signals`` before the
    ceiling is applied; the returned plan names that concrete profile.
    """
    checked = _checked_toggles(toggles)
    if profile == AUTO_PROFILE:
        try:
            profile = select_auto_profile(signals)
        except OverrideError as exc:
            raise PolicyError("invalid auto signals") from exc
    effective_budget = _effective_budget(profile, budget)

    decisions = []
    denied = []
    enabled = []
    used = 0
    for effect in EFFECTS:
        name = effect.name
        if effect.perpetual:
            decisions.append((name, False))
            denied.append((name, PERPETUAL_FORBIDDEN))
        elif not checked.get(name, False):
            decisions.append((name, False))
            denied.append((name, NOT_REQUESTED))
        elif used + effect.cost > effective_budget:
            decisions.append((name, False))
            denied.append((name, OVER_BUDGET))
        else:
            decisions.append((name, True))
            enabled.append(name)
            used += effect.cost

    return EffectsPlan(
        profile=profile,
        budget=effective_budget,
        used_budget=used,
        remaining_budget=effective_budget - used,
        decisions=tuple(decisions),
        denied=tuple(denied),
        enabled=tuple(enabled),
    )
