"""Shared fixtures for the shell-readiness snapshot contract tests.

``security``, ``performance``, ``installer`` and ``window`` build the exact
caller-supplied component records the composer consumes.  They were byte-for-byte
identical in ``test_c100_host_shell_readiness_snapshot`` and
``test_c100_shell_readiness_contradictory_flags_44c2dcc``; they live here so the
two modules share one definition instead of two copies.  This module is not a
``test_*.py`` module, so it carries no assertions of its own.
"""
from __future__ import annotations

from canopy_features.performance.frame_pacing import parse_frame_times
from canopy_features.performance.performance_snapshot import compose_snapshot
from canopy_features.security.security_decision_snapshot import (
    SecurityDecisionSnapshot,
)


def security():
    return SecurityDecisionSnapshot(
        schema=1, uri_status="PERMITTED", privilege_status="ALLOWED",
        privilege_reason="allowed", metadata_status="SAFE",
        metadata_capability_count=2,
    ).as_dict()


def performance():
    return compose_snapshot(
        frame_pacing=parse_frame_times([16.7], refresh_hz=60), pss_kib=150_000,
    ).as_dict()


def installer():
    return {
        "status": "PLAN_SNAPSHOT", "schema": 1, "icon_status": "AVAILABLE",
        "xdg_status": "WITHIN_HOME", "ownership_status": "VALID",
        "ownership_file_count": 1, "session_status": "VALID",
        "filesystem_verified": False, "binary_verified": False,
        "uninstall_executed": False, "session_registered": False,
        "package_installed": False, "release_approved": False,
        "linux_mint_acceptance_proven": False, "owner_visual_approval": False,
    }


def window(status="OK"):
    return {
        "schema": 1, "status": status, "acceptance": "NOT_ESTABLISHED",
        "switcher": {"active": True, "current": "w1", "selected": "w1",
                     "window_count": 1, "order": ("w1",)},
        "workspace": {"workspace_count": 1, "identifiers": ("ws1",),
                      "problem_count": 0, "problem_reasons": ()},
        "portal": {"session_type": "x11", "wayland": False,
                   "window_enumeration": "available", "capability_count": 0,
                   "usable": True, "denied": (), "missing": (),
                   "unknown_permission": ()},
        "negotiation": {"backend": "x11", "status": "SUPPORTED",
                        "granted": (), "supported": ()},
    }
