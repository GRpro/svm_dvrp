"""Build a steppable execute_route + dynamic_algorithm view net (no Metric_SC)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import CPN, EvaluationContext, Marking, Place, Token
from cpnpy.visualization.streamlit.helpers import validate_net_for_simulation

from swmdcvrptw.cpn_tokens import vehicle_route_product_token
from swmdcvrptw.execute_dynamic_subnet import (
    BOUNDARY_HUBS,
    REQUIRED_EXECUTE_CYCLE,
    REQUIRED_HUBS_CORE,
    VIEW_OMIT_PLACES,
    VIEW_OMIT_TRANSITIONS,
    add_execute_dynamic_subnet,
)
from swmdcvrptw.mtdvrptw import MTDVRPTW_CS_DEFINITIONS, NetConfig
from examples._visual_subnet_common import (
    apply_arc_inscription_overrides,
    apply_guard_overrides,
)

# Examples-only overrides (teaching display stubs; production stays in execute_dynamic_subnet).
GUARD_OVERRIDES: dict[str, str | None] = {
    "dynamic_algorithm.Accept": "not_handled_before(...)",
    "dynamic_algorithm.DynamicRequestHandle": "is_attempt_allowed(...)",
    "dynamic_algorithm.Skip": "not is_attempt_allowed(...)",
    "execute_route.CancelPendingClient": "is_same_client(...)",
}
ARC_INSCRIPTION_OVERRIDES: dict[str, str] = {
    "dynamic_algorithm.DynamicRequestHandle->dynamic_algorithm.RouteUpdateGroup": "@+",
    # StartRoute deposits immediately (no @+ delay); keep visible under timed mode.
    "execute_route.StartRoute->execute_route.Driving": "r1",
}

# Hubs the subnet needs that are not in BOUNDARY_HUBS (still seedable).
_EXTRA_HUB_SPECS = (
    ("main.CurrentRoutes", "VEHICLE_ROUTES"),
    ("main.ClientStates", "CLIENT_STATES"),
    ("main.ClientStateUpdate", "CLIENT_STATE"),
    ("metrics.HandledDynamicRequests", "METRIC_CLIENT_REQUESTS"),
)

_BOUNDARY_SPECS = (
    ("main.ClientRequest", "CLIENT_REQUEST"),
    ("main.PendingVehicleRoute", "VEHICLE_ROUTE"),
    ("main.Map", "ROUTES"),
    ("main.FreeVehicle", "VEHICLE_ID"),
)


def build_execute_dynamic_view_net(user_code=None, config: NetConfig | None = None):
    """Return ``(cpn, marking, context)`` for the Streamlit subnet viewer."""
    if user_code is None:
        user_code = importlib.import_module("swmdcvrptw.sim_user")
    if config is None:
        config = NetConfig.from_defaults(
            dynamic_enabled=True,
            horizon_seconds=120,
            dynamic_handle_delay=2,
        )

    colorsets = ColorSetParser().parse_definitions(MTDVRPTW_CS_DEFINITIONS)
    context = EvaluationContext(user_code=user_code)
    context.env["Token"] = Token
    config.bind_to_env(context.env)
    global_marking = context.install_global_marking()

    cpn = CPN()
    marking = Marking()
    place_objs: dict[str, Place] = {}
    trans_objs: dict = {}

    for name, cs_key in (*_BOUNDARY_SPECS, *_EXTRA_HUB_SPECS):
        place_objs[name] = Place(name, colorsets[cs_key])
        cpn.add_place(place_objs[name])

    add_execute_dynamic_subnet(
        cpn,
        place_objs,
        trans_objs,
        colorsets,
        config,
        global_marking=global_marking,
        include_metric_sc=False,
        include_batch_join=False,
    )
    apply_guard_overrides(cpn, GUARD_OVERRIDES)
    apply_arc_inscription_overrides(cpn, ARC_INSCRIPTION_OVERRIDES)

    _seed_view_marking(marking)
    errors = validate_net_for_simulation(cpn, marking)
    if errors:
        raise RuntimeError(f"view net invalid: {errors}")
    return cpn, marking, context


def _seed_view_marking(marking: Marking) -> None:
    """SSA-style seed: Waiting vehicle + Map + Accept-ready ClientRequest."""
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
    marking.set_tokens("execute_route.Waiting", [route])
    marking.set_tokens(
        "main.ClientStates",
        [[{"id": "c1", "cap": 10}, {"id": "c2", "cap": 10}]],
    )
    marking.set_tokens("metrics.HandledDynamicRequests", [[]])
    marking.set_tokens("main.FreeVehicle", [])
    marking.set_tokens("main.PendingVehicleRoute", [])
    marking.set_tokens(
        "main.ClientRequest",
        [{"c_id": "cX", "r_time": 0, "overflow": False}],
    )
    marking.global_clock = 0


def assert_view_contract(cpn) -> None:
    """Raise if the view net violates the plan's place contract."""
    names = {p.name for p in cpn.places}
    for hub in BOUNDARY_HUBS:
        if hub not in names:
            raise AssertionError(f"missing boundary hub {hub}")
    for place in REQUIRED_EXECUTE_CYCLE:
        if place not in names:
            raise AssertionError(f"missing execute cycle place {place}")
    for hub in REQUIRED_HUBS_CORE:
        if hub not in names:
            raise AssertionError(f"missing required hub {hub}")
    for place in VIEW_OMIT_PLACES:
        if place in names:
            raise AssertionError(f"{place} must be absent on the view net")
    if "execute_route.Metric_SC" in names:
        raise AssertionError("Metric_SC must be absent on the view net")
    tnames = {t.name for t in cpn.transitions}
    for name in VIEW_OMIT_TRANSITIONS:
        if name in tnames:
            raise AssertionError(f"{name} must be absent on the view net")
    if "execute_route.DropServedClient" in tnames:
        raise AssertionError("DropServedClient must be absent on the view net")
    for prefix in ("batch_algorithm.", "scheduler.", "init_"):
        bad = [n for n in tnames if n.startswith(prefix)]
        if bad:
            raise AssertionError(f"unexpected transitions {bad}")
