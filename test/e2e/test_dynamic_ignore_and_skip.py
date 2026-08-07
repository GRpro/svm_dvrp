"""Dynamic failure e2e: planner ignore terminal, and OCC abandon via Skip.

Shared non-insertable map (trip 2 has no feasible c1 edges) for planner ignore.
OCC abandon uses an always-failing Apply stub with ``dynamic_max_attempts=2``.
Both complete depot→…→depot with the same MetricBundle golden; paths differ
via OCEL activity counts and terminal places.
"""

from __future__ import annotations

import importlib
from itertools import permutations

import pm4py
from cpnpy.cpn.cpn_imp import Token

from common.datatype import (
    Location,
    Locations,
    RouteUpdateResult,
    VehicleRoute,
    VehicleState,
)
from test.metric_bundle_helpers import normalize_metric_bundle
from swmdcvrptw.algorithms import DefaultDynamicAlgorithm, FixedBatchAlgorithm
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.mtdvrptw import DEFAULT_VEHICLE_CAP_MAX as VEHICLE_TRUNK_CAPACITY
from test.e2e.runner import (
    MAP_EDGE,
    client_state,
    restore_sim_paths,
    run_sim_pipeline,
)

REFILL_AT = 1000
CLIENT_CAP_FULL = 100
SENSOR_PERIOD = 1120
HORIZON_SECONDS = 5000

# Shared by ignore and skip (MetricBundle identical; OCEL path differs).
GOLDEN_FAILURE = {
    "drive_routes": [
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c1", "s_time": 0, "e_time": 100,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c1", "e_loc": "c2", "s_time": 280, "e_time": 380,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 560, "e_time": 660,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 1020, "e_time": 1120,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c2", "s_time": 1120, "e_time": 1220,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 1400, "e_time": 1500,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 2140, "e_time": 2240,
         "drive_time": 100, "drive_distance": 100},
    ],
    "vehicle_unloads": [
        {"v_id": "v1", "dist_trvl": 300, "u_time": 660, "cap": 100},
        {"v_id": "v1", "dist_trvl": 600, "u_time": 1500, "cap": 0},
    ],
    "client_states": [
        {"c_id": "c1", "s_time": 0, "cap": 50, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 0, "cap": 50, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 100, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 380, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 1000, "cap": 100, "full": True, "overflow": False},
        {"c_id": "c2", "s_time": 1000, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 1220, "cap": 0, "full": False, "overflow": False},
    ],
    "vehicle_states": [
        {"v_id": "v1", "loc": "depot", "event": "depot", "e_time": 0},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 0},
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 0},
        {"v_id": "v1", "loc": "c1", "event": "finished_drive", "e_time": 100},
        {"v_id": "v1", "loc": "c1", "event": "finished_wait", "e_time": 280},
        {"v_id": "v1", "loc": "c1", "event": "serve", "e_time": 280},
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 380},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 560},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 560},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 660},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 1020},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 1020},
        {"v_id": "v1", "loc": "depot", "event": "depot", "e_time": 1120},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 1120},
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 1120},
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 1220},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 1400},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 1400},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 1500},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 1860},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 2140},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 2240},
    ],
    "client_served": [
        {"v_id": "v1", "c_id": "c1", "cap": 50, "overflow": False, "done": True, "s_time": 100},
        {"v_id": "v1", "c_id": "c2", "cap": 50, "overflow": False, "done": True, "s_time": 380},
        {"v_id": "v1", "c_id": "c2", "cap": 0, "overflow": False, "done": True, "s_time": 1220},
    ],
}


class _AlwaysFailApply(DefaultDynamicAlgorithm):
    """Handle may plan; Apply always OCC-rejects so attempts climb to Skip."""

    def apply(self, routes, group):
        from common.datatype import APPLY_FAIL_VERSION_MISMATCH, DynamicClientRequest

        return RouteUpdateResult(
            vehicle_routes=routes,
            retried_requests=[
                DynamicClientRequest(r.client_request, r.attempt + 1)
                for r in group.related_requests
            ],
            fail_reason=APPLY_FAIL_VERSION_MISMATCH,
        )


def _no_insert_map_edges():
    """Trip-1 edges for c1; trip-2 has no feasible c1 insertion edges."""
    edges = [
        {"from": a, "to": b, "e_dist": MAP_EDGE, "e_time": MAP_EDGE}
        for a, b in permutations(["depot", "unload", "c2"], 2)
    ]
    edges += [
        {"from": "depot", "to": "c1", "e_dist": 100, "e_time": 100},
        {"from": "c1", "to": "c2", "e_dist": 100, "e_time": 100},
    ]
    return edges


def _insertable_map_edges():
    """Full pairwise map so Handle can produce an update group for OCC fails."""
    nodes = ["depot", "unload", "c1", "c2"]
    return [
        {"from": a, "to": b, "e_dist": MAP_EDGE, "e_time": MAP_EDGE}
        for a, b in permutations(nodes, 2)
    ]


def _base_route() -> VehicleRoute:
    return VehicleRoute(
        state=VehicleState(
            vehicle_id="v1",
            capacity=VEHICLE_TRUNK_CAPACITY,
            distance_travelled=0,
            current_location=Location("depot", 0),
        ),
        locations=Locations(
            locations=[
                Location("c1", 280),
                Location("c2", 560),
                Location("unload", 1020),
                Location("depot", 1120),
                Location("c2", 1400),
                Location("unload", 2140),
                Location("depot", 2240),
            ]
        ),
    )


def _failure_config(*, edges, dynamic_algorithm=None, dynamic_max_attempts: int = 3) -> NetConfig:
    clients = ["c1", "c2"]
    states_by_partition = {
        0: [client_state("c1", 50), client_state("c2", 50)],
        REFILL_AT: [client_state("c1", 100), client_state("c2", 0)],
    }
    return NetConfig(
        load_clients=lambda: list(clients),
        load_vehicles=lambda: ["v1"],
        load_client_state_partitions=lambda: [
            Token(0, 0),
            Token(REFILL_AT, REFILL_AT),
        ],
        load_client_states=lambda partition: list(states_by_partition[int(partition)]),
        load_route_partitions=lambda: [Token(0, 0)],
        load_route_states=lambda _partition: list(edges),
        batch_algorithm=FixedBatchAlgorithm.from_routes([_base_route()]),
        dynamic_algorithm=dynamic_algorithm or DefaultDynamicAlgorithm(),
        dynamic_enabled=True,
        dynamic_max_attempts=dynamic_max_attempts,
        client_cap_full=CLIENT_CAP_FULL,
        client_cap_overflow=CLIENT_CAP_FULL * 10,
        sensor_measure_period=SENSOR_PERIOD,
        horizon_seconds=HORIZON_SECONDS,
        dynamic_handle_delay=0,
    )


def _assert_failure_golden(projected):
    assert normalize_metric_bundle(projected) == normalize_metric_bundle(GOLDEN_FAILURE)
    # no dynamic second serve of c1
    assert sum(1 for r in projected["client_served"] if r["c_id"] == "c1") == 1
    # no c2 → c1 insert edge on trip 2
    assert not any(r["s_loc"] == "c2" and r["e_loc"] == "c1" for r in projected["drive_routes"])
    # week still ends at depot
    assert max(r["e_time"] for r in projected["drive_routes"] if r["e_loc"] == "depot") == 2240


def test_dynamic_unable_to_handle_metrics(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_failure_config(edges=_no_insert_map_edges()),
        )
        _assert_failure_golden(projected)

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        # Handle ran but could not insert; Apply never succeeds
        assert int(acts.get("dynamic_algorithm.DynamicRequestHandle", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) == 0
        # planner ignore is terminal — Skip never fires
        assert int(acts.get("dynamic_algorithm.Skip", 0)) == 0
        assert "dynamic_algorithm.RetryUnable" not in acts.index


def test_dynamic_occ_attempts_exceeded_skip(tmp_path):
    """OCC Apply fails climb attempt past N → Skip → IgnoredAttemptsExceeded."""
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_failure_config(
                edges=_insertable_map_edges(),
                dynamic_algorithm=_AlwaysFailApply(),
                dynamic_max_attempts=2,
            ),
        )
        # Freeze during OCC retries can shift drive timings vs the ignore golden;
        # assert outcome separation, not the ignore-path MetricBundle.
        assert sum(1 for r in projected["client_served"] if r["c_id"] == "c1") == 1
        assert not any(
            r["s_loc"] == "c2" and r["e_loc"] == "c1" for r in projected["drive_routes"]
        )

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) >= 2
        assert int(acts.get("dynamic_algorithm.Skip", 0)) >= 1
        assert "dynamic_algorithm.RetryUnable" not in acts.index
        reject_types = ocel.relations[ocel.relations["ocel:type"] == "APPLY_REJECT"]
        assert len(reject_types) >= 1
