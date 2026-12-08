"""CurrentRoutes holder: untimed list, upsert writers, live-list Handle/Apply."""

import importlib
import sys
from pathlib import Path

from swmdcvrptw.cpn_tokens import (
    current_routes_find,
    vehicle_route_product_parts,
    vehicle_route_product_token,
)
from swmdcvrptw.mtdvrptw import NetConfig

SERVICE_SECONDS = NetConfig.__dataclass_fields__["service_seconds"].default
UNLOAD_SECONDS = NetConfig.__dataclass_fields__["unload_seconds"].default

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


def _build(*, config=None):
    from swmdcvrptw.mtdvrptw import build_net
    from swmdcvrptw.mtdvrptw import NetConfig

    return build_net(_load_sim_user(), config or NetConfig.from_defaults())


def _route(v_id, loc_id, leave_at, locs, version=1, cap=20000, dist=0):
    return vehicle_route_product_token(
        {"id": v_id, "cap": cap, "dist_trvl": dist, "loc": {"id": loc_id, "leave_at": leave_at}},
        locs,
        version,
    )


def _tokens(marking, place):
    return [t.value for t in marking.get_multiset(place).tokens]


def _ready_tokens(marking, place):
    clock = marking.global_clock
    return [t for t in marking.get_multiset(place).tokens if t.timestamp <= clock]


def test_vehicle_routes_colorset_untimed_route_timed():
    cpn, _marking, _ctx = _build()
    assert cpn.get_place_by_name("main.CurrentRoutes").colorset.timed is False
    assert cpn.get_place_by_name("execute_route.Driving").colorset.timed is True
    assert cpn.get_place_by_name("dynamic_algorithm.PendingCurrentRoutes") is None


def test_start_route_upserts_without_duplicate_vehicle():
    cpn, marking, context = _build()
    existing = _route("v1", "c0", 50, [{"id": "c9", "leave_at": 100}], version=2)
    new_r = _route("v1", "depot", 0, [{"id": "c1", "leave_at": 200}], version=1)
    marking.set_tokens("main.CurrentRoutes", [[existing]])
    marking.set_tokens("main.FreeVehicle", ["v1"])
    marking.set_tokens("main.PendingVehicleRoute", [new_r])
    marking.set_tokens("main.Map", [[{"from": "depot", "to": "c1", "e_time": 10, "e_dist": 1}]])
    marking.global_clock = 500

    t = cpn.get_transition_by_name("execute_route.StartRoute")
    arc = next(
        a
        for a in cpn.arcs
        if getattr(a.source, "name", None) == "execute_route.StartRoute"
        and getattr(a.target, "name", None) == "execute_route.Driving"
    )
    assert arc.expression == "r1"

    cpn.fire_transition(t, marking, context)

    cr = _tokens(marking, "main.CurrentRoutes")
    assert len(cr) == 1
    routes = cr[0]
    assert len(routes) == 1
    assert vehicle_route_product_parts(routes[0])[0]["id"] == "v1"
    assert vehicle_route_product_parts(routes[0])[2] == 1  # new route version

    driving = marking.get_multiset("execute_route.Driving").tokens
    assert len(driving) == 1
    # No @+ delay: available at the fire clock (not 2× clock from absolute time as delay).
    assert driving[0].timestamp == 500


def test_serve_upserts_current_routes_immediately_and_delays_serving_arc():
    cpn, marking, context = _build()
    r = _route(
        "v1",
        "c1",
        leave_at=1000,
        locs=[],
        cap=5000,
    )
    marking.set_tokens("execute_route.Driving", [r])
    marking.set_tokens("main.ClientStates", [[{"id": "c1", "cap": 100}]])
    marking.set_tokens("main.CurrentRoutes", [[r]])
    marking.global_clock = 500

    t = cpn.get_transition_by_name("execute_route.Serve")
    cpn.fire_transition(t, marking, context)

    cr = _tokens(marking, "main.CurrentRoutes")
    assert len(cr) == 1
    updated = current_routes_find(cr[0], "v1")
    assert updated is not None
    vehicle, locs, ver = vehicle_route_product_parts(updated)
    assert vehicle["cap"] == 4900
    # unload head when remaining capacity and no further clients
    assert locs and locs[0]["id"] == "unload"
    assert ver == 2

    serving = marking.get_multiset("execute_route.Serving").tokens
    assert len(serving) == 1
    assert serving[0].timestamp == 500 + SERVICE_SECONDS
    assert serving[0].timestamp > marking.global_clock


def test_unload_upserts_current_routes_and_delays_unloading_arc():
    cpn, marking, context = _build()
    r = _route("v1", "unload", leave_at=0, locs=[{"id": "depot", "leave_at": 900}], cap=0)
    marking.set_tokens("execute_route.Driving", [r])
    marking.set_tokens("main.CurrentRoutes", [[r]])
    marking.global_clock = 100

    t = cpn.get_transition_by_name("execute_route.Unload")
    cpn.fire_transition(t, marking, context)

    cr = _tokens(marking, "main.CurrentRoutes")
    updated = current_routes_find(cr[0], "v1")
    vehicle, _, _ = vehicle_route_product_parts(updated)
    assert vehicle["cap"] == context.env["vehicle_cap_max"]

    unloading = marking.get_multiset("execute_route.Unloading").tokens
    assert len(unloading) == 1
    assert unloading[0].timestamp == 100 + UNLOAD_SECONDS


def test_drive_travel_delay_equals_map_e_time():
    cpn, marking, context = _build()
    waiting = _route("v1", "depot", leave_at=0, locs=[{"id": "c1", "leave_at": 50}])
    marking.set_tokens("execute_route.Waiting", [waiting])
    marking.set_tokens("main.CurrentRoutes", [[waiting]])
    marking.set_tokens(
        "main.Map",
        [[{"from": "depot", "to": "c1", "e_time": 42, "e_dist": 7}]],
    )
    marking.global_clock = 10

    t = cpn.get_transition_by_name("execute_route.Drive")
    cpn.fire_transition(t, marking, context)

    driving = marking.get_multiset("execute_route.Driving").tokens
    assert len(driving) == 1
    assert driving[0].timestamp == 10 + 42


def test_serve_then_wait_at_client_no_double_service_when_leave_at_zero_extra():
    """AE6: after Serve@+SERVICE, WaitAtClient only adds leave_at gap (0 here)."""
    cpn, marking, context = _build()
    # leave_at == clock+SERVICE so wait delay is 0 once Serving is ready
    leave_at = 1000
    r = _route("v1", "c1", leave_at=leave_at, locs=[], cap=5000)
    marking.set_tokens("execute_route.Driving", [r])
    marking.set_tokens("main.ClientStates", [[{"id": "c1", "cap": 100}]])
    marking.set_tokens("main.CurrentRoutes", [[r]])
    marking.global_clock = leave_at - SERVICE_SECONDS

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.Serve"), marking, context)
    assert not _ready_tokens(marking, "execute_route.Serving")

    marking.global_clock = leave_at
    # time() reads marking.global_clock; no _sim_time box.
    assert _ready_tokens(marking, "execute_route.Serving")

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.WaitAtClient"), marking, context)
    waiting = marking.get_multiset("execute_route.Waiting").tokens
    assert len(waiting) == 1
    # leave_at already reached → wait delay 0
    assert waiting[0].timestamp == leave_at


def test_handle_with_updates_keeps_current_routes_and_delays_rug():
    from dataclasses import replace

    from common.datatype import Location, RouteUpdateGroup, VehicleRouteUpdate
    from dynamic.routes_dynamic import apply_route_update
    from swmdcvrptw.mtdvrptw import NetConfig

    fake_group = RouteUpdateGroup(
        updates=[
            VehicleRouteUpdate(
                id="v1",
                after_location=Location(id="c2", leave_at=200),
                updated_locations=[
                    Location(id="cX", leave_at=210),
                    Location(id="depot", leave_at=310),
                ],
                expected_version=1,
            )
        ],
        related_requests=[],
    )

    class StubDynamic:
        def handle(self, requests, routes, city_map):
            return fake_group

        def apply(self, routes, group):
            return apply_route_update(routes, group)

    config = replace(
        NetConfig.from_defaults(),
        dynamic_algorithm=StubDynamic(),
        dynamic_handle_delay=45,
    )
    cpn, marking, context = _build(config=config)
    route = _route(
        "v1",
        "c1",
        leave_at=100,
        locs=[{"id": "c2", "leave_at": 200}, {"id": "depot", "leave_at": 300}],
    )
    marking.set_tokens("main.CurrentRoutes", [[route]])
    marking.set_tokens("main.Map", [[{"from": "c1", "to": "c2", "e_time": 10, "e_dist": 2}]])
    dcr = {"_$1": {"c_id": "cX", "r_time": 50, "overflow": False}, "_$2": 1}
    marking.set_tokens("dynamic_algorithm.InProgress", [dcr])
    marking.global_clock = 60

    cpn.fire_transition(
        cpn.get_transition_by_name("dynamic_algorithm.DynamicRequestHandle"),
        marking,
        context,
    )

    current = _tokens(marking, "main.CurrentRoutes")
    assert len(current) == 1
    assert cpn.get_place_by_name("dynamic_algorithm.PendingCurrentRoutes") is None
    rugs = marking.get_multiset("dynamic_algorithm.RouteUpdateGroup").tokens
    assert len(rugs) == 1
    assert rugs[0].timestamp == 60 + 45

    marking.global_clock += 45
    cpn.fire_transition(
        cpn.get_transition_by_name("dynamic_algorithm.ApplyRouteUpdate"),
        marking,
        context,
    )
    cr = _tokens(marking, "main.CurrentRoutes")
    assert len(cr) == 1
    _vs, locs, ver = vehicle_route_product_parts(cr[0][0])
    assert [loc["id"] for loc in locs] == ["c2", "cX", "depot"]
    assert ver == 2


def test_dynamic_handle_delay_from_net_config():
    from dataclasses import replace

    from swmdcvrptw.mtdvrptw import NetConfig

    config = replace(NetConfig.from_defaults(), dynamic_handle_delay=45)
    cpn, _marking, _ctx = _build(config=config)
    t = cpn.get_transition_by_name("dynamic_algorithm.DynamicRequestHandle")
    assert t.transition_delay == 0


def test_handle_ignore_restores_current_routes():
    cpn, marking, context = _build()
    route = _route("v1", "depot", leave_at=0, locs=[])
    marking.set_tokens("main.CurrentRoutes", [[route]])
    marking.set_tokens("main.Map", [[]])
    dcr = {"_$1": {"c_id": "missing", "r_time": 1, "overflow": False}, "_$2": 1}
    marking.set_tokens("dynamic_algorithm.InProgress", [dcr])

    cpn.fire_transition(
        cpn.get_transition_by_name("dynamic_algorithm.DynamicRequestHandle"),
        marking,
        context,
    )
    assert cpn.get_place_by_name("dynamic_algorithm.PendingCurrentRoutes") is None
    assert len(_tokens(marking, "main.CurrentRoutes")) == 1
    assert _tokens(marking, "dynamic_algorithm.RouteUpdateGroup") == []


def test_drive_uses_list_remaining_not_waiting_token():
    cpn, marking, context = _build()
    waiting = _route(
        "v1",
        "c1",
        leave_at=100,
        locs=[{"id": "cX", "leave_at": 110}, {"id": "c2", "leave_at": 200}],
        version=1,
    )
    live = _route(
        "v1",
        "c1",
        leave_at=100,
        locs=[{"id": "c2", "leave_at": 200}, {"id": "depot", "leave_at": 300}],
        version=1,
    )
    marking.set_tokens("execute_route.Waiting", [waiting])
    marking.set_tokens("main.CurrentRoutes", [[live]])
    marking.set_tokens(
        "main.Map",
        [[
            {"from": "c1", "to": "c2", "e_time": 10, "e_dist": 2},
            {"from": "c1", "to": "cX", "e_time": 5, "e_dist": 1},
        ]],
    )

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.Drive"), marking, context)
    driving = _tokens(marking, "execute_route.Driving")
    assert len(driving) == 1
    vehicle, locs, ver = vehicle_route_product_parts(driving[0])
    assert vehicle["loc"]["id"] == "c2"
    assert [loc["id"] for loc in locs] == ["depot"]
    assert ver == 1
    live_after = current_routes_find(_tokens(marking, "main.CurrentRoutes")[0], "v1")
    _vs, live_locs, live_ver = vehicle_route_product_parts(live_after)
    assert live_ver == 1
    assert [loc["id"] for loc in live_locs] == ["depot"]


def test_drive_after_apply_follows_new_remaining():
    cpn, marking, context = _build()
    waiting = _route(
        "v1",
        "c2",
        leave_at=200,
        locs=[{"id": "depot", "leave_at": 300}],
        version=2,
    )
    live = _route(
        "v1",
        "c2",
        leave_at=200,
        locs=[{"id": "cX", "leave_at": 210}, {"id": "depot", "leave_at": 310}],
        version=2,
    )
    marking.set_tokens("execute_route.Waiting", [waiting])
    marking.set_tokens("main.CurrentRoutes", [[live]])
    marking.set_tokens(
        "main.Map",
        [[{"from": "c2", "to": "cX", "e_time": 8, "e_dist": 3}]],
    )

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.Drive"), marking, context)
    vehicle, locs, ver = vehicle_route_product_parts(_tokens(marking, "execute_route.Driving")[0])
    assert vehicle["loc"]["id"] == "cX"
    assert [loc["id"] for loc in locs] == ["depot"]
    assert ver == 2


def test_serve_keeps_list_remaining_and_bumps_version():
    cpn, marking, context = _build()
    driving = _route(
        "v1",
        "c1",
        leave_at=1000,
        locs=[{"id": "c2", "leave_at": 2000}],
        cap=5000,
        version=1,
    )
    live = _route(
        "v1",
        "c1",
        leave_at=1000,
        locs=[{"id": "unload", "leave_at": 0}, {"id": "c2", "leave_at": 2000}],
        cap=5000,
        version=1,
    )
    marking.set_tokens("execute_route.Driving", [driving])
    marking.set_tokens("main.ClientStates", [[{"id": "c1", "cap": 100}]])
    marking.set_tokens("main.CurrentRoutes", [[live]])

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.Serve"), marking, context)
    updated = current_routes_find(_tokens(marking, "main.CurrentRoutes")[0], "v1")
    vehicle, locs, ver = vehicle_route_product_parts(updated)
    assert vehicle["cap"] == 4900
    assert [loc["id"] for loc in locs] == ["unload", "c2"]
    assert ver == 1


def test_park_does_not_drop_vehicle_when_list_remaining_nonempty():
    cpn, marking, context = _build()
    driving = _route(
        "v1",
        "depot",
        leave_at=0,
        locs=[],
        cap=20000,
        version=1,
    )
    live = _route(
        "v1",
        "depot",
        leave_at=0,
        locs=[{"id": "c2", "leave_at": 200}],
        cap=20000,
        version=2,
    )
    marking.set_tokens("execute_route.Driving", [driving])
    marking.set_tokens("main.CurrentRoutes", [[live]])

    cpn.fire_transition(cpn.get_transition_by_name("execute_route.Park"), marking, context)
    cr = _tokens(marking, "main.CurrentRoutes")
    assert current_routes_find(cr[0], "v1") is not None
    assert _tokens(marking, "execute_route.FinishedRoute") == []
