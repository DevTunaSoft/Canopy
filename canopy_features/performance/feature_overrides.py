"""Pure validation and resolution of resource-profile feature overrides.

Models the five Canopy performance profiles plus Auto Mode, and resolves one
feature value from declarative overrides with the fixed precedence
``baseline < profile < user``. Construction-time validation is replaced by an
explicit :func:`validate_overrides` pass; resolution is a read-only scan of
that bounded tuple. Identical overrides at the same scope are idempotent and
contradictory ones are refused, never resolved by declaration order.

The profile vocabulary is the authoritative set from
``CANOPY_HERMES_AUTHORITY.md`` §9: five user-selectable profiles plus Auto
Mode. Auto Mode is resolved by :func:`select_auto_profile` from bounded
signals *supplied by the caller*; this module never observes or polls a
machine. It does not configure a running shell, mutate settings, read config
files or measure resources.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_OVERRIDES = 128
MAX_PROFILE_CHARS = 32

# Authoritative profile set (CANOPY_HERMES_AUTHORITY.md §9). The five
# user-selectable profiles are the concrete tiers; ``auto`` is a selection
# mode that resolves to one of them via :func:`select_auto_profile`.
USER_PROFILES = ("powersaver", "battery", "balanced", "performance", "maximum")
AUTO_PROFILE = "auto"
PROFILES = USER_PROFILES + (AUTO_PROFILE,)
AUTO_DEFAULT_PROFILE = "balanced"
AUTO_SIGNAL_KEYS = ("on_battery", "battery_percent", "performance_requested")
FEATURES = (
    "blur_effects", "wallpaper_animation", "dock_animation",
    "search_indexing", "live_wallpaper",
)
SCOPES = ("baseline", "profile", "user")

DEFAULT_FEATURE_VALUES = tuple((feature, False) for feature in FEATURES)


class OverrideError(ValueError):
    """Invalid profile, feature, scope, value or contradictory override."""


@dataclass(frozen=True)
class FeatureOverride:
    """One declarative override.

    ``profile`` is required for ``scope='profile'`` and forbidden for the
    ``baseline`` and ``user`` scopes. ``value`` must be an exact bool; ``1``
    and ``0`` are refused because ``bool`` is an ``int`` subclass.
    """

    scope: str
    feature: str
    value: bool
    profile: object = None

    def __post_init__(self) -> None:
        if type(self.scope) is not str or self.scope not in SCOPES:
            raise OverrideError("invalid override scope")
        if type(self.feature) is not str or self.feature not in FEATURES:
            raise OverrideError("invalid override feature")
        if type(self.value) is not bool:
            raise OverrideError("override value must be a bool")
        if self.scope == "profile":
            _require_profile(self.profile)
        elif self.profile is not None:
            raise OverrideError("scope does not accept a profile")


def _require_profile(profile: object) -> str:
    if (type(profile) is not str or len(profile) > MAX_PROFILE_CHARS
            or profile not in PROFILES):
        raise OverrideError("invalid resource profile")
    return profile


def _require_feature(feature: object) -> str:
    if type(feature) is not str or feature not in FEATURES:
        raise OverrideError("invalid override feature")
    return feature


def _key(override: FeatureOverride) -> tuple:
    profile = override.profile if override.scope == "profile" else None
    return (override.scope, profile, override.feature)


def validate_overrides(overrides: object) -> tuple:
    """Return a canonical, conflict-free tuple of overrides.

    Duplicate identical entries collapse. Two entries for the same scope,
    profile and feature with different values raise :class:`OverrideError`;
    the same feature in different scopes or profiles is not a conflict.
    Output order is scope, profile, then feature, so equality of the returned
    tuple is independent of declaration order.
    """
    if type(overrides) not in (tuple, list):
        raise OverrideError("overrides must be a tuple or list")
    if len(overrides) > MAX_OVERRIDES:
        raise OverrideError("too many overrides")
    seen = {}
    for override in overrides:
        if not isinstance(override, FeatureOverride):
            raise OverrideError("override entries must be FeatureOverride")
        key = _key(override)
        if key in seen:
            if seen[key] != override.value:
                raise OverrideError("conflicting override at the same scope")
            continue
        seen[key] = override.value
    return tuple(sorted(
        (FeatureOverride(scope, feature, value, profile) for
         (scope, profile, feature), value in seen.items()),
        key=lambda item: (SCOPES.index(item.scope), item.profile or "",
                          FEATURES.index(item.feature)),
    ))


def resolve_feature(overrides: object, profile: str, feature: str) -> bool:
    """Return the effective bool for one profile/feature pair.

    Revalidates ``overrides`` on every call so a caller cannot hand a list of
    look-alike objects to a previous validation and then mutate it later.
    """
    checked = validate_overrides(overrides)
    profile = _require_profile(profile)
    feature = _require_feature(feature)
    value = dict(DEFAULT_FEATURE_VALUES)[feature]
    for scope in SCOPES:
        for override in checked:
            if override.scope != scope or override.feature != feature:
                continue
            if scope == "profile" and override.profile != profile:
                continue
            value = override.value
    return value


def effective_features(overrides: object, profile: str) -> tuple:
    """Return ``((feature, value), ...)`` for every feature, in fixed order."""
    checked = validate_overrides(overrides)
    profile = _require_profile(profile)
    return tuple(
        (feature, resolve_feature(checked, profile, feature))
        for feature in FEATURES
    )


def select_auto_profile(signals: object = None) -> str:
    """Resolve Auto Mode to one of the five concrete user-selectable profiles.

    ``signals`` is a bounded mapping *supplied by the caller*; this policy
    module never observes or polls a machine. Accepted keys: ``on_battery``
    (bool), ``battery_percent`` (int 0..100) and ``performance_requested``
    (bool). Absent keys default to AC power, a full battery and no request.
    Unknown keys, wrong types and out-of-range values are refused with
    :class:`OverrideError`. The result is always in :data:`USER_PROFILES`,
    never ``auto`` itself.
    """
    if signals is None:
        signals = {}
    if type(signals) is not dict:
        raise OverrideError("auto signals must be a dict")
    if len(signals) > len(AUTO_SIGNAL_KEYS):
        raise OverrideError("too many auto signals")
    for key in signals:
        if key not in AUTO_SIGNAL_KEYS:
            raise OverrideError("unknown auto signal")
    on_battery = signals.get("on_battery", False)
    battery_percent = signals.get("battery_percent", 100)
    performance_requested = signals.get("performance_requested", False)
    if type(on_battery) is not bool:
        raise OverrideError("on_battery must be a bool")
    if type(battery_percent) is not int or not 0 <= battery_percent <= 100:
        raise OverrideError("battery_percent must be an int in 0..100")
    if type(performance_requested) is not bool:
        raise OverrideError("performance_requested must be a bool")
    if on_battery and battery_percent <= 15:
        return "powersaver"
    if on_battery:
        return "battery"
    if performance_requested:
        return "performance"
    return AUTO_DEFAULT_PROFILE


def effective_features_for(
    overrides: object, profile: str, signals: object = None
) -> tuple:
    """Resolve a profile (including Auto) and return its effective features.

    The single consumer-facing entry point that wires Auto Mode to the
    per-feature override model: Auto is selected from ``signals`` first, then
    the selected concrete profile's override layer is applied.
    """
    concrete = (select_auto_profile(signals) if profile == AUTO_PROFILE
                else _require_profile(profile))
    return effective_features(overrides, concrete)
