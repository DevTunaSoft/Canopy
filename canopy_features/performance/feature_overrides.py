"""Pure validation and resolution of resource-profile feature overrides.

Models the five Canopy performance profiles plus Auto Mode, and resolves one
feature value from declarative overrides with the fixed precedence
``baseline < profile < user``. Construction-time validation is replaced by an
explicit :func:`validate_overrides` pass; resolution is a read-only scan of
that bounded tuple. Identical overrides at the same scope are idempotent and
contradictory ones are refused, never resolved by declaration order.

It does not configure a running shell, mutate settings, read config files,
measure resources or decide whether a profile is appropriate for a machine.
Auto Mode is only a name here; choosing it from telemetry is out of scope.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_OVERRIDES = 128
MAX_PROFILE_CHARS = 32

PROFILES = ("powersaver", "battery", "balanced", "performance", "maximum", "auto")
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
