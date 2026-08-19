"""Unit tests for injectable batch / dynamic algorithm adapters."""

from pathlib import Path

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from swmdcvrptw.algorithms import (
    DefaultDynamicAlgorithm,
    FixedBatchAlgorithm,
    NextStopDynamicAlgorithm,
    PretrainedBatchAlgorithm,
)
from swmdcvrptw.sim_user import read_batch_routes_from_file


def _sample_route(v_id: str = "v1") -> VehicleRoute:
    return VehicleRoute(
        state=VehicleState(
            vehicle_id=v_id,
            capacity=100,
            distance_travelled=0,
            current_location=Location("depot", 0),
        ),
        locations=Locations(locations=[Location("c1", 10)]),
    )


def test_fixed_batch_algorithm_returns_routes():
    route = _sample_route()
    alg = FixedBatchAlgorithm.from_routes([route])
    loaded = alg.load_routes()
    assert len(loaded) == 1
    assert loaded[0].state.vehicle_id == "v1"


def test_pretrained_batch_matches_direct_file_read(tmp_path: Path):
    # Reuse repo simulate routes when present; otherwise skip via empty write not needed.
    from swmdcvrptw.sim_user import input_path_batch_routes

    path = input_path_batch_routes()
    if not Path(path).is_file():
        return
    direct = read_batch_routes_from_file(path)
    via_alg = PretrainedBatchAlgorithm.from_path(path).load_routes()
    assert len(via_alg) == len(direct)
    assert [r.state.vehicle_id for r in via_alg] == [r.state.vehicle_id for r in direct]


def test_default_dynamic_algorithm_handle_empty_returns_none():
    from common.datatype import DynamicClientRequests, Map, VehicleRoutes

    alg = DefaultDynamicAlgorithm()
    assert (
        alg.handle(DynamicClientRequests([]), VehicleRoutes([]), Map({})) is None
    )


def _next_stop_rest_map():
    from common.datatype import RouteKey, RouteMetadata

    return {
        RouteKey("c1", "c2"): RouteMetadata(distance=10, time=10),
        RouteKey("c1", "r1"): RouteMetadata(distance=50, time=50),
        RouteKey("r1", "c2"): RouteMetadata(distance=50, time=50),
        RouteKey("c2", "depot"): RouteMetadata(distance=10, time=10),
        RouteKey("c2", "r1"): RouteMetadata(distance=50, time=50),
        RouteKey("r1", "depot"): RouteMetadata(distance=50, time=50),
        RouteKey("c1", "r2"): RouteMetadata(distance=40, time=40),
        RouteKey("r1", "r2"): RouteMetadata(distance=20, time=20),
        RouteKey("r2", "c2"): RouteMetadata(distance=40, time=40),
        RouteKey("c2", "r2"): RouteMetadata(distance=40, time=40),
        RouteKey("r2", "depot"): RouteMetadata(distance=40, time=40),
    }


def test_next_stop_inserts_after_loc1_at_rest():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([Location("c2", 200), Location("depot", 300)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 50, False), 1)]
    )
    group = NextStopDynamicAlgorithm().handle(
        requests, routes, Map(_next_stop_rest_map())
    )
    assert group is not None
    update = group.updates[0]
    assert update.after_location == Location("c2", 200)
    assert [loc.id for loc in update.updated_locations] == ["r1", "depot"]
    assert update.updated_locations[0].leave_at == 250
    assert update.updated_locations[1].leave_at == 300


def test_next_stop_inserts_after_in_flight_current():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        RouteKey,
        RouteMetadata,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    edges = {
        RouteKey("c2", "c3"): RouteMetadata(distance=10, time=10),
        RouteKey("c2", "r1"): RouteMetadata(distance=30, time=30),
        RouteKey("r1", "c3"): RouteMetadata(distance=30, time=30),
        RouteKey("c3", "depot"): RouteMetadata(distance=10, time=10),
        RouteKey("c3", "r1"): RouteMetadata(distance=30, time=30),
        RouteKey("r1", "depot"): RouteMetadata(distance=30, time=30),
    }
    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c2", 200)),
                locations=Locations([Location("c3", 300), Location("depot", 400)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 180, False), 1)]
    )
    group = NextStopDynamicAlgorithm().handle(requests, routes, Map(edges))
    assert group is not None
    update = group.updates[0]
    assert update.after_location == Location("c3", 300)
    assert [loc.id for loc in update.updated_locations] == ["r1", "depot"]


def test_next_stop_missing_map_edge_returns_none():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([Location("c2", 200), Location("depot", 300)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 50, False), 1)]
    )
    assert NextStopDynamicAlgorithm().handle(requests, routes, Map({})) is None


def test_next_stop_missing_new_to_next_omits_request():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        RouteKey,
        RouteMetadata,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    edges = {
        RouteKey("c1", "r1"): RouteMetadata(distance=50, time=50),
        RouteKey("c1", "c2"): RouteMetadata(distance=10, time=10),
    }
    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([Location("c2", 200), Location("depot", 300)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 50, False), 1)]
    )
    assert NextStopDynamicAlgorithm().handle(requests, routes, Map(edges)) is None


def test_next_stop_single_future_stop_returns_none():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        RouteKey,
        RouteMetadata,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    edges = {
        RouteKey("c1", "r1"): RouteMetadata(distance=10, time=10),
        RouteKey("r1", "depot"): RouteMetadata(distance=10, time=10),
        RouteKey("c1", "depot"): RouteMetadata(distance=10, time=10),
    }
    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([Location("depot", 300)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 50, False), 1)]
    )
    assert NextStopDynamicAlgorithm().handle(requests, routes, Map(edges)) is None


def test_next_stop_empty_future_returns_none():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        RouteKey,
        RouteMetadata,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    edges = {RouteKey("c1", "r1"): RouteMetadata(distance=10, time=10)}
    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [DynamicClientRequest(ClientRequest("r1", 50, False), 1)]
    )
    assert NextStopDynamicAlgorithm().handle(requests, routes, Map(edges)) is None


def test_next_stop_two_requests_fifo_after_current():
    from common.datatype import (
        ClientRequest,
        DynamicClientRequest,
        DynamicClientRequests,
        Location,
        Locations,
        Map,
        VehicleRoute,
        VehicleRoutes,
        VehicleState,
    )

    routes = VehicleRoutes(
        [
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 100)),
                locations=Locations([Location("c2", 200), Location("depot", 300)]),
                version=1,
            )
        ]
    )
    requests = DynamicClientRequests(
        [
            DynamicClientRequest(ClientRequest("r2", 80, False), 1),
            DynamicClientRequest(ClientRequest("r1", 50, False), 1),
        ]
    )
    group = NextStopDynamicAlgorithm().handle(
        requests, routes, Map(_next_stop_rest_map())
    )
    assert group is not None
    ids = [loc.id for loc in group.updates[0].updated_locations]
    assert group.updates[0].after_location == Location("c2", 200)
    assert ids[:2] == ["r1", "r2"]

