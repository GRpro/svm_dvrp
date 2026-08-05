"""Unit tests for injectable batch / dynamic algorithm adapters."""

from pathlib import Path

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from swmdcvrptw.algorithms import (
    DefaultDynamicAlgorithm,
    FixedBatchAlgorithm,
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
