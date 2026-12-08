"""Tiny full-topology family worlds for library SSA."""

from __future__ import annotations

from common.datatype import (
    ClientRequest,
    DynamicClientRequest,
    Location,
    RouteUpdateGroup,
    VehicleRouteUpdate,
)
from dynamic.routes_dynamic import apply_route_update
from swmdcvrptw.cpn_tokens import (
    dcr_to_token,
    vehicle_route_product_parts,
    vehicle_route_product_token,
)
from swmdcvrptw.mtdvrptw import DEFAULT_VEHICLE_CAP_MAX as VEHICLE_TRUNK_CAPACITY
from test.ssa.harness import (
    batch_route,
    build,
    mini_config,
    pairwise_map_edges,
    route_token,
    tokens,
)


class StubDynamic:
    """One-shot handle stub so Apply retries cannot explode the RG."""

    def __init__(self, group: RouteUpdateGroup | None, *, max_handles: int = 1):
        self.group = group
        self.max_handles = max_handles
        self.handles = 0

    def handle(self, requests, routes, city_map):
        self.handles += 1
        if self.handles > self.max_handles:
            return None
        return self.group

    def apply(self, routes, group):
        return apply_route_update(routes, group)


def seed_post_init(marking, *, clients, vehicles, edges, client_caps) -> None:
    """Place a loaded mini instance and drop init fuses; leave ``RunStart``.

    Init loaders share one priority, so SSA from the raw ``build_net`` marking
    explodes on their interleavings. Seeding the post-init tokens is fixture
    data — the library explorer then runs StartRun through deadlock.
    """
    for place in (
        "init_client_states.Init",
        "init_clients.Init",
        "init_route_states.Init",
        "init_vehicles.Init",
        "init_client_states.Partitions",
        "init_route_states.Partitions",
        "main.ClientStateUpdate",
        "main.Route",
        "main.RegisteredClients",
        "main.RegisteredVehicles",
    ):
        marking.set_tokens(place, [])
    marking.set_tokens("main.AvailableClients", [list(clients)])
    marking.set_tokens("main.AvailableVehicles", [list(vehicles)])
    marking.set_tokens(
        "main.ClientStates",
        [[{"id": client, "cap": cap} for client, cap in zip(clients, client_caps)]],
    )
    marking.set_tokens("main.CurrentRoutes", [[]])
    marking.set_tokens("main.FreeVehicle", list(vehicles))
    marking.set_tokens("main.Map", [list(edges)])
    marking.set_tokens("main.SensorScheduler", list(clients))


def quiesce_batch_kickoff(marking) -> None:
    """Drop unused batch/start tokens so seeded corners are not double-booked."""
    marking.set_tokens("main.FreeVehicle", [])
    marking.set_tokens("main.PendingVehicleRoute", [])
    marking.set_tokens("main.BatchTrainEnabled", [])
    marking.set_tokens("scheduler.RunStart", [])
    marking.set_tokens("scheduler.DynamicKick", [])


def update_group(expected_version: int = 1) -> RouteUpdateGroup:
    return RouteUpdateGroup(
        updates=[
            VehicleRouteUpdate(
                id="v1",
                after_location=Location(id="c2", leave_at=200),
                updated_locations=[
                    Location(id="cX", leave_at=210),
                    Location(id="depot", leave_at=310),
                ],
                expected_version=expected_version,
            )
        ],
        related_requests=[
            DynamicClientRequest(ClientRequest("cX", 50, False), 1),
        ],
    )


def quiet_hv_world():
    """1 vehicle, 1 client, horizon 5, dynamic off, post-init / pre-StartRun.

    Sizes: clients=1, vehicles=1, horizon_seconds=5, dynamic_handle_delay unused.
    Library SSA runs StartRun through deadlock in priority order.
    """
    clients = ("c1",)
    vehicles = ("v1",)
    edges = [
        {"from": "depot", "to": "c1", "e_dist": 1, "e_time": 1},
        {"from": "c1", "to": "depot", "e_dist": 1, "e_time": 1},
        {"from": "c1", "to": "unload", "e_dist": 1, "e_time": 1},
        {"from": "unload", "to": "depot", "e_dist": 1, "e_time": 1},
    ]
    config = mini_config(
        clients=clients,
        vehicles=vehicles,
        routes=[
            batch_route(
                "v1",
                locations=[Location("c1", 8), Location("depot", 20)],
                current=Location("depot", 0),
            )
        ],
        dynamic_enabled=False,
        horizon_seconds=5,
        edges=edges,
    )
    cpn, marking, context = build(config)
    seed_post_init(
        marking,
        clients=clients,
        vehicles=vehicles,
        edges=edges,
        client_caps=(100,),
    )
    return cpn, marking, context


def quiet_two_vehicle_join_world():
    """2 vehicles, 2 clients, horizon 40, dynamic off, zero demand, post-init / pre-StartRun.

    Sizes: clients=2, vehicles=2, horizon_seconds=40, client_caps=(0, 0).
    Sparse map: depot↔each client and client→unload→depot. Library SSA runs
    StartRun through deadlock so both vehicles can leave BatchVehicleIds.
    """
    clients = ("c1", "c2")
    vehicles = ("v1", "v2")
    edges = [
        {"from": "depot", "to": "c1", "e_dist": 1, "e_time": 1},
        {"from": "c1", "to": "depot", "e_dist": 1, "e_time": 1},
        {"from": "depot", "to": "c2", "e_dist": 1, "e_time": 1},
        {"from": "c2", "to": "depot", "e_dist": 1, "e_time": 1},
        {"from": "c1", "to": "unload", "e_dist": 1, "e_time": 1},
        {"from": "c2", "to": "unload", "e_dist": 1, "e_time": 1},
        {"from": "unload", "to": "depot", "e_dist": 1, "e_time": 1},
    ]
    config = mini_config(
        clients=clients,
        vehicles=vehicles,
        routes=[
            batch_route(
                "v1",
                locations=[Location("c1", 2), Location("depot", 6)],
                current=Location("depot", 0),
            ),
            batch_route(
                "v2",
                locations=[Location("c2", 2), Location("depot", 6)],
                current=Location("depot", 0),
            ),
        ],
        client_caps=(0, 0),
        dynamic_enabled=False,
        horizon_seconds=40,
        edges=edges,
    )
    cpn, marking, context = build(config)
    seed_post_init(
        marking,
        clients=clients,
        vehicles=vehicles,
        edges=edges,
        client_caps=(0, 0),
    )
    return cpn, marking, context


def interleaved_smoke_world():
    """Quiet topology with dynamic enabled but no in-flight request.

    Sizes: clients=1, vehicles=1, horizon_seconds=5, dynamic_handle_delay=1.
    Post-init seed; library SSA runs StartRun through deadlock.
    """
    clients = ("c1",)
    vehicles = ("v1",)
    edges = pairwise_map_edges(["depot", "unload", *clients])
    config = mini_config(
        clients=clients,
        vehicles=vehicles,
        routes=[
            batch_route(
                "v1",
                locations=[Location("c1", 8), Location("depot", 20)],
                current=Location("depot", 0),
            )
        ],
        dynamic_enabled=True,
        horizon_seconds=5,
        dynamic_handle_delay=1,
        dynamic_algorithm=StubDynamic(None),
        edges=edges,
    )
    cpn, marking, context = build(config)
    seed_post_init(
        marking,
        clients=clients,
        vehicles=vehicles,
        edges=edges,
        client_caps=(100,),
    )
    return cpn, marking, context


def dynamic_race_world(*, group: RouteUpdateGroup | None = None, handle_delay: int = 2):
    """Seeded freeze-ready marking on the full net.

    Sizes: clients=1, vehicles=1, horizon_seconds=8, dynamic_handle_delay=2.
    """
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=True,
        horizon_seconds=8,
        dynamic_handle_delay=handle_delay,
        dynamic_algorithm=StubDynamic(group if group is not None else update_group()),
        edges=[{"from": "c1", "to": "c2", "e_dist": 2, "e_time": 1}],
    )
    cpn, marking, context = build(config)
    route = route_token(
        "v1",
        "c1",
        leave_at=100,
        locs=[{"id": "c2", "leave_at": 200}, {"id": "depot", "leave_at": 300}],
    )
    marking.set_tokens("main.CurrentRoutes", [[route]])
    marking.set_tokens("execute_route.Waiting", [route])
    marking.set_tokens(
        "main.Map",
        [[
            {"from": "c1", "to": "c2", "e_time": 1, "e_dist": 2},
            {"from": "c2", "to": "depot", "e_time": 1, "e_dist": 2},
            {"from": "c2", "to": "cX", "e_time": 1, "e_dist": 1},
            {"from": "cX", "to": "depot", "e_time": 1, "e_dist": 1},
        ]],
    )
    marking.set_tokens(
        "main.ClientStates",
        [[{"id": "c1", "cap": 10}, {"id": "c2", "cap": 10}, {"id": "cX", "cap": 10}]],
    )
    marking.set_tokens(
        "dynamic_algorithm.InProgress",
        [{"_$1": {"c_id": "cX", "r_time": 50, "overflow": False}, "_$2": 1}],
    )
    quiesce_batch_kickoff(marking)
    marking.global_clock = 60
    return cpn, marking, context


def dynamic_ignore_world():
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=True,
        horizon_seconds=5,
        dynamic_handle_delay=1,
        dynamic_algorithm=StubDynamic(None),
        edges=[],
    )
    cpn, marking, context = build(config)
    route = route_token("v1", "depot", leave_at=0, locs=[])
    marking.set_tokens("main.CurrentRoutes", [[route]])
    marking.set_tokens("main.Map", [[]])
    marking.set_tokens(
        "dynamic_algorithm.InProgress",
        [{"_$1": {"c_id": "missing", "r_time": 1, "overflow": False}, "_$2": 1}],
    )
    quiesce_batch_kickoff(marking)
    return cpn, marking, context


def dynamic_inflight_world():
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=True,
        horizon_seconds=8,
        dynamic_handle_delay=4,
        dynamic_algorithm=StubDynamic(update_group()),
        service_seconds=5,
        edges=[{"from": "c1", "to": "c2", "e_dist": 2, "e_time": 1}],
    )
    cpn, marking, context = build(config)
    serving = route_token("v1", "c1", leave_at=80, locs=[], cap=5000)
    waiting = route_token("v1", "c1", leave_at=80, locs=[{"id": "c2", "leave_at": 200}])
    marking.set_tokens("execute_route.Serving", [serving])
    marking.set_tokens("execute_route.Waiting", [waiting])
    marking.set_tokens(
        "main.ClientStates",
        [[{"id": "c1", "cap": 10}, {"id": "c2", "cap": 10}, {"id": "cX", "cap": 10}]],
    )
    marking.set_tokens("main.CurrentRoutes", [[waiting]])
    marking.set_tokens(
        "main.Map",
        [[
            {"from": "c1", "to": "c2", "e_time": 1, "e_dist": 2},
            {"from": "c2", "to": "cX", "e_time": 1, "e_dist": 1},
        ]],
    )
    marking.set_tokens(
        "dynamic_algorithm.InProgress",
        [{"_$1": {"c_id": "cX", "r_time": 50, "overflow": False}, "_$2": 1}],
    )
    quiesce_batch_kickoff(marking)
    marking.global_clock = 80
    return cpn, marking, context


def dynamic_stale_world():
    """Seeded Apply-ready OCC mismatch (live list versions 2, update still expects 1)."""
    cpn, marking, context = dynamic_race_world(group=update_group(expected_version=1), handle_delay=2)
    current = tokens(marking, "main.CurrentRoutes")[0]
    bumped = []
    for r in current:
        vs, locs, _ver = vehicle_route_product_parts(r)
        bumped.append(vehicle_route_product_token(vs, locs, 2))
    group = update_group(expected_version=1)
    rug = {
        "route_updates": [
            {
                "v_id": update.id,
                "after_loc": {
                    "id": update.after_location.id,
                    "leave_at": update.after_location.leave_at,
                },
                "updated_locs": [
                    {"id": loc.id, "leave_at": loc.leave_at} for loc in update.updated_locations
                ],
                "expected_version": update.expected_version,
            }
            for update in group.updates
        ],
        "related_requests": [dcr_to_token(request) for request in group.related_requests],
    }
    marking.set_tokens("main.CurrentRoutes", [bumped])
    marking.set_tokens("dynamic_algorithm.InProgress", [])
    marking.set_tokens(
        "dynamic_algorithm.RouteUpdateGroup",
        [rug],
        timestamps=[marking.global_clock],
    )
    return cpn, marking, context, bumped


def drive_corners_world():
    """Seeded one-vehicle drive marking on the full net (overflow + map hop).

    Sizes: clients=1, vehicles=1, horizon_seconds=6.
    """
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=False,
        horizon_seconds=6,
        vehicle_cap_max=VEHICLE_TRUNK_CAPACITY,
        edges=[
            {"from": "c1", "to": "unload", "e_dist": 1, "e_time": 1},
            {"from": "unload", "to": "depot", "e_dist": 1, "e_time": 1},
        ],
    )
    cpn, marking, context = build(config)
    r = route_token(
        "v1",
        "c1",
        leave_at=100,
        locs=[{"id": "unload", "leave_at": 0}],
        cap=80,
    )
    marking.set_tokens("execute_route.Driving", [r])
    marking.set_tokens("main.ClientStates", [[{"id": "c1", "cap": 200}]])
    marking.set_tokens("main.CurrentRoutes", [[r]])
    marking.set_tokens("main.Map", [[{"from": "c1", "to": "unload", "e_time": 1, "e_dist": 1}]])
    marking.set_tokens("main.BatchVehicleIds", [["v1"]])
    quiesce_batch_kickoff(marking)
    marking.global_clock = 50
    return cpn, marking, context


def drive_missing_hop_world():
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=False,
        horizon_seconds=4,
        edges=[],
    )
    cpn, marking, context = build(config)
    waiting = route_token("v1", "depot", leave_at=0, locs=[{"id": "c1", "leave_at": 50}])
    marking.set_tokens("execute_route.Waiting", [waiting])
    marking.set_tokens("main.CurrentRoutes", [[waiting]])
    marking.set_tokens("main.Map", [[]])
    quiesce_batch_kickoff(marking)
    return cpn, marking, context


def drive_park_world():
    config = mini_config(
        clients=("c1",),
        vehicles=("v1",),
        dynamic_enabled=False,
        horizon_seconds=4,
        edges=[],
    )
    cpn, marking, context = build(config)
    r = route_token(
        "v1",
        "depot",
        leave_at=0,
        locs=[],
        cap=context.env["vehicle_cap_max"],
    )
    marking.set_tokens("execute_route.Driving", [r])
    marking.set_tokens("main.CurrentRoutes", [[r]])
    marking.set_tokens("main.BatchVehicleIds", [["v1"]])
    quiesce_batch_kickoff(marking)
    return cpn, marking, context
