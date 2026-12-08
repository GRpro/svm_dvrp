"""Build a projected dynamic_algorithm teaching view with optional overrides.

Production structure comes from ``add_execute_dynamic_subnet`` (via
``build_combined_view_source`` + ``DYNAMIC_ALLOWLIST``). Edit
``GUARD_OVERRIDES`` / ``ARC_INSCRIPTION_OVERRIDES`` below for this view only.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from cpnpy.visualization.streamlit.helpers import validate_net_for_simulation

from examples._visual_subnet_common import (
    DYNAMIC_ALLOWLIST,
    apply_arc_inscription_overrides,
    apply_guard_overrides,
    assert_allowlist_exact,
    build_combined_view_source,
    project_cpn,
)
from swmdcvrptw.cpn_tokens import vehicle_route_product_token
from swmdcvrptw.mtdvrptw import NetConfig

# Alias for tests / docs (exact projected node set).
VIEW_NODE_NAMES: frozenset[str] = DYNAMIC_ALLOWLIST

# Examples-only: transition name → guard string (or None to clear).
GUARD_OVERRIDES: dict[str, str | None] = {
    # Teaching config always sets dynamic_enabled=True; drop the redundant flag.
    "dynamic_algorithm.Accept": "not_handled_before(...)",
    "dynamic_algorithm.DynamicRequestHandle": "is_attempt_allowed(...)",
    "dynamic_algorithm.Skip": "not is_attempt_allowed(...)",
    "execute_route.CancelPendingClient": "is_same_client(...)",
}

# Examples-only: ``source->target`` → inscription (mutates the CPN arc).
ARC_INSCRIPTION_OVERRIDES: dict[str, str] = {
    "dynamic_algorithm.DynamicRequestHandle->dynamic_algorithm.RouteUpdateGroup": "@+",
    # "dynamic_algorithm.ApplyRouteUpdate->dynamic_algorithm.InProgress": "?asa",
}


def build_dynamic_algorithm_view_net(user_code=None, config: NetConfig | None = None):
    """Return ``(cpn, marking, context)`` for the dynamic teaching Streamlit viewer."""
    src, marking, context = build_combined_view_source(user_code=user_code, config=config)
    cpn = project_cpn(src, DYNAMIC_ALLOWLIST)
    assert_allowlist_exact(cpn, DYNAMIC_ALLOWLIST, label="dynamic_algorithm view")
    apply_guard_overrides(cpn, GUARD_OVERRIDES)
    apply_arc_inscription_overrides(cpn, ARC_INSCRIPTION_OVERRIDES)
    _seed_dynamic_marking(marking)
    errors = validate_net_for_simulation(cpn, marking)
    if errors:
        raise RuntimeError(f"dynamic_algorithm view net invalid: {errors}")
    return cpn, marking, context


def _seed_dynamic_marking(marking) -> None:
    """Accept-ready ClientRequest + Map/CurrentRoutes; ServedClient for Cancel demo."""
    route = vehicle_route_product_token(
        {"id": "v1", "cap": 20000, "dist_trvl": 0, "loc": {"id": "c1", "leave_at": 10}},
        [{"id": "c2", "leave_at": 40}, {"id": "depot", "leave_at": 80}],
        1,
    )
    edges = [
        {"from": "c1", "to": "c2", "e_time": 5, "e_dist": 5},
        {"from": "c2", "to": "depot", "e_time": 5, "e_dist": 5},
        {"from": "depot", "to": "c1", "e_time": 5, "e_dist": 5},
    ]
    marking.set_tokens("main.Map", [edges])
    marking.set_tokens("main.CurrentRoutes", [[route]])
    marking.set_tokens("metrics.HandledDynamicRequests", [[]])
    marking.set_tokens(
        "main.ClientRequest",
        [{"c_id": "cX", "r_time": 0, "overflow": False}],
    )
    marking.set_tokens("execute_route.ServedClient", ["cX"])
    marking.global_clock = 0


def assert_view_contract(cpn) -> None:
    """Raise if the dynamic teaching net violates its allowlist contract."""
    assert_allowlist_exact(cpn, DYNAMIC_ALLOWLIST, label="dynamic_algorithm view")
    tnames = {t.name for t in cpn.transitions}
    for forbidden in (
        "execute_route.Drive",
        "execute_route.DropServedClient",
        "execute_route.FinishVehicleRoute",
    ):
        if forbidden in tnames:
            raise AssertionError(f"{forbidden} must be absent on dynamic teaching view")
