"""Shared SSA mini-net builders and library analyzer entry."""

from __future__ import annotations

import importlib
import sys
from itertools import permutations
from pathlib import Path
from typing import Any, Iterator, Sequence

from cpnpy.analysis.analyzer import StateSpaceAnalyzer
from cpnpy.cpn.cpn_imp import Token
from cpnpy.simulation.simu import get_enabled_transitions
from cpnpy.visualization.streamlit.helpers import validate_net_for_simulation

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from swmdcvrptw.algorithms import FixedBatchAlgorithm
from swmdcvrptw.cpn_tokens import vehicle_route_product_token
from swmdcvrptw.mtdvrptw import NetConfig, build_net
from swmdcvrptw.mtdvrptw import DEFAULT_VEHICLE_CAP_MAX as VEHICLE_TRUNK_CAPACITY

REPO_ROOT = Path(__file__).resolve().parents[2]

ACTIVE_EXECUTE_PLACES = (
    "execute_route.Driving",
    "execute_route.Waiting",
    "execute_route.Serving",
    "execute_route.Unloading",
)

EXCLUSIVE_EXECUTE_PLACES = (
    *ACTIVE_EXECUTE_PLACES,
    "execute_route.Depot",
)


def load_sim_user():
    sys.path.insert(0, str(REPO_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


def tokens(marking, place: str) -> list:
    return [t.value for t in marking.get_multiset(place).tokens]


def ready_tokens(marking, place: str) -> list:
    clock = marking.global_clock
    return [t for t in marking.get_multiset(place).tokens if t.timestamp <= clock]


def route_token(
    v_id: str,
    loc_id: str,
    leave_at: int,
    locs: Sequence[dict],
    *,
    version: int = 1,
    cap: int = VEHICLE_TRUNK_CAPACITY,
    dist: int = 0,
):
    return vehicle_route_product_token(
        {"id": v_id, "cap": cap, "dist_trvl": dist, "loc": {"id": loc_id, "leave_at": leave_at}},
        list(locs),
        version,
    )


def pairwise_map_edges(locations: Sequence[str], *, edge: int = 10) -> list[dict]:
    return [
        {"from": a, "to": b, "e_dist": edge, "e_time": edge}
        for a, b in permutations(locations, 2)
    ]


def batch_route(
    vehicle_id: str = "v1",
    *,
    cap: int = VEHICLE_TRUNK_CAPACITY,
    locations: Sequence[Location] | None = None,
    current: Location | None = None,
    version: int = 1,
) -> VehicleRoute:
    return VehicleRoute(
        state=VehicleState(
            vehicle_id=vehicle_id,
            capacity=cap,
            distance_travelled=0,
            current_location=current or Location("depot", 0),
        ),
        locations=Locations(list(locations or [Location("c1", 30), Location("depot", 80)])),
        version=version,
    )


def mini_config(
    *,
    clients: Sequence[str] = ("c1",),
    vehicles: Sequence[str] = ("v1",),
    edges: Sequence[dict] | None = None,
    routes: Sequence[VehicleRoute] | None = None,
    client_caps: Sequence[int] | None = None,
    dynamic_enabled: bool = False,
    horizon_seconds: int = 80,
    dynamic_handle_delay: int = 5,
    dynamic_algorithm=None,
    vehicle_cap_max: int = VEHICLE_TRUNK_CAPACITY,
    **kwargs,
) -> NetConfig:
    client_list = list(clients)
    vehicle_list = list(vehicles)
    map_edges = list(edges) if edges is not None else pairwise_map_edges(
        ["depot", "unload", *client_list]
    )
    batch_routes = list(routes) if routes is not None else [batch_route(v) for v in vehicle_list]
    caps = list(client_caps) if client_caps is not None else [100] * len(client_list)
    states = [{"id": c, "cap": cap} for c, cap in zip(client_list, caps)]
    fields = dict(
        load_clients=lambda: list(client_list),
        load_vehicles=lambda: list(vehicle_list),
        load_client_state_partitions=lambda: [Token(0, 0)],
        load_client_states=lambda _partition: list(states),
        load_route_partitions=lambda: [Token(0, 0)],
        load_route_states=lambda _partition: list(map_edges),
        batch_algorithm=FixedBatchAlgorithm.from_routes(batch_routes),
        dynamic_enabled=dynamic_enabled,
        horizon_seconds=horizon_seconds,
        dynamic_handle_delay=dynamic_handle_delay,
        vehicle_cap_max=vehicle_cap_max,
        **kwargs,
    )
    if dynamic_algorithm is not None:
        fields["dynamic_algorithm"] = dynamic_algorithm
    return NetConfig(**fields)


def build(config: NetConfig | None = None):
    return build_net(load_sim_user(), config or mini_config())


def enabled_names(cpn, marking, context, *, only_best_priority: bool = False) -> list[str]:
    return [
        t.name
        for t in get_enabled_transitions(
            cpn, marking, context, only_best_priority=only_best_priority
        )
    ]


def analyze(cpn, marking, context) -> StateSpaceAnalyzer:
    """Explore the full net from ``marking`` until no more transitions can fire."""
    return StateSpaceAnalyzer(cpn, marking, context)


def fired_transitions(analyzer: StateSpaceAnalyzer) -> set[str]:
    return {
        data.get("transition")
        for _, _, data in analyzer.RG.edges(data=True)
        if data.get("transition")
    }


def successor_markings(analyzer: StateSpaceAnalyzer, transition: str) -> Iterator[tuple[Any, Any]]:
    """RG successor node id and marking for each firing of ``transition``."""
    for _src, dst, data in analyzer.RG.edges(data=True):
        if data.get("transition") == transition:
            yield dst, analyzer.RG.nodes[dst]["marking"]


def assert_valid(cpn, marking) -> None:
    errors = validate_net_for_simulation(cpn, marking)
    assert not errors, errors
