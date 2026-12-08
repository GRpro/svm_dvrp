"""Build a steppable execute_route teaching view (projected allowlist)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from cpnpy.cpn.cpn_imp import Arc, Transition
from cpnpy.visualization.streamlit.helpers import validate_net_for_simulation

from examples._visual_subnet_common import (
    EXECUTE_ALLOWLIST,
    apply_arc_inscription_overrides,
    apply_guard_overrides,
    assert_allowlist_exact,
    build_combined_view_source,
    project_cpn,
)
from swmdcvrptw.cpn_tokens import vehicle_route_product_token
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.sim_user import update_client_states

# Keep in sync with swmdcvrptw.mtdvrptw (SetState priority).
_P_HIGH_2 = 300

# Examples-only overrides (teaching display stubs; production stays in execute_dynamic_subnet).
GUARD_OVERRIDES: dict[str, str | None] = {
    "execute_route.StartRoute": "is_matching_vehicle(...)",
    "execute_route.Serve": "is_at_client(...)",
    "execute_route.Park": "is_at_depot(...)",
    "execute_route.Unload": "is_at_unload(...)",
    "execute_route.Drive": "",
}
ARC_INSCRIPTION_OVERRIDES: dict[str, str] = {
    # StartRoute deposits immediately (no @+ delay); keep visible under timed mode.
    # "execute_route.StartRoute->execute_route.Driving": "r1",
}


def build_execute_route_view_net(user_code=None, config: NetConfig | None = None):
    """Return ``(cpn, marking, context)`` for the execute teaching Streamlit viewer."""
    src, marking, context = build_combined_view_source(user_code=user_code, config=config)
    # Project execute cycle first; SetState lives on main (not the subnet) so attach after.
    cpn = project_cpn(src, EXECUTE_ALLOWLIST - {"main.SetState"})
    _add_set_state(cpn)
    assert_allowlist_exact(cpn, EXECUTE_ALLOWLIST, label="execute_route view")
    apply_guard_overrides(cpn, GUARD_OVERRIDES)
    apply_arc_inscription_overrides(cpn, ARC_INSCRIPTION_OVERRIDES)
    _seed_execute_marking(marking)
    errors = validate_net_for_simulation(cpn, marking)
    if errors:
        raise RuntimeError(f"execute_route view net invalid: {errors}")
    return cpn, marking, context


def _add_set_state(cpn) -> None:
    """Attach ``main.SetState`` (from full net) onto the projected execute teaching view."""
    places = {p.name: p for p in cpn.places}
    client_states = places.get("main.ClientStates")
    client_update = places.get("main.ClientStateUpdate")
    if client_states is None or client_update is None:
        raise RuntimeError(
            "execute_route view missing ClientStates / ClientStateUpdate for SetState"
        )
    if any(t.name == "main.SetState" for t in cpn.transitions):
        return

    def action_set_state(inp, out):
        new_client_states, _updated = update_client_states(inp.c_st, inp.c_sts)
        out.cs_new = new_client_states

    set_state = Transition(
        name="main.SetState",
        guard=None,
        variables=["c_st", "c_sts"],
        action=action_set_state,
        priority=_P_HIGH_2,
        transition_delay=0,
    )
    cpn.add_transition(set_state)
    cpn.add_arc(Arc(client_states, set_state, "c_sts"))
    cpn.add_arc(Arc(client_update, set_state, "c_st"))
    cpn.add_arc(Arc(set_state, client_states, "[cs_new]"))


def _seed_execute_marking(marking) -> None:
    """Waiting vehicle + Map + ClientStates so Drive can enable."""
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
    marking.set_tokens("main.ClientStateUpdate", [])
    marking.set_tokens("main.FreeVehicle", [])
    marking.set_tokens("main.PendingVehicleRoute", [])
    marking.global_clock = 0


def assert_view_contract(cpn) -> None:
    """Raise if the execute teaching net violates its allowlist contract."""
    assert_allowlist_exact(cpn, EXECUTE_ALLOWLIST, label="execute_route view")
    tnames = {t.name for t in cpn.transitions}
    if "main.SetState" not in tnames:
        raise AssertionError("main.SetState must be present on execute teaching view")
    for forbidden in (
        "dynamic_algorithm.Accept",
        "execute_route.CancelPendingClient",
        "execute_route.DropServedClient",
        "execute_route.FinishVehicleRoute",
    ):
        if forbidden in tnames:
            raise AssertionError(f"{forbidden} must be absent on execute teaching view")
    if "execute_route.Metric_SC" in {p.name for p in cpn.places}:
        raise AssertionError("Metric_SC must be absent on execute teaching view")
