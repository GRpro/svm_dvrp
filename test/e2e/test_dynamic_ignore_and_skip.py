"""Dynamic failure e2e: unable-to-handle ignore, and attempts-exceeded Skip.

Shared non-insertable map (trip 2 has no feasible c1 edges). Ignore leaves
tokens in IgnoredUnableToHandle (retry off). Skip enables RetryUnable so
attempt climbs past 3. Both complete depot→…→depot with the same MetricBundle
golden; Skip is distinguished via OCEL activity counts.
"""

from __future__ import annotations

import importlib
from itertools import permutations

import pm4py
from cpnpy.cpn.cpn_imp import Token

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from metric.bundle import normalize_metric_bundle
from setup import VEHICLE_TRUNK_CAPACITY
from swmdcvrptw.mtdvrptw import NetConfig
from test.e2e.runner import (
    MAP_EDGE,
    client_state,
    restore_sim_paths,
    run_week_pipeline,
)

REFILL_AT = 1000
CLIENT_CAP_FULL = 100
SENSOR_PERIOD = 1120
PERIOD_SECONDS = 5000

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


def _failure_config(*, dynamic_retry_enabled: bool) -> NetConfig:
    clients = ["c1", "c2"]
    edges = _no_insert_map_edges()
    route = VehicleRoute(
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
        load_batch_routes=lambda: [route],
        dynamic_enabled=True,
        dynamic_retry_enabled=dynamic_retry_enabled,
        client_cap_full=CLIENT_CAP_FULL,
        client_cap_overflow=CLIENT_CAP_FULL * 10,
        sensor_measure_period=SENSOR_PERIOD,
        period_seconds=PERIOD_SECONDS,
    )


def _assert_failure_golden(live, projected):
    n_live = normalize_metric_bundle(live)
    n_proj = normalize_metric_bundle(projected)
    n_gold = normalize_metric_bundle(GOLDEN_FAILURE)
    # live flush must match the locked failure golden
    assert n_live == n_gold
    # OCEL projection must reproduce the same MetricBundle
    assert n_proj == n_gold
    # live and projected must agree
    assert n_live == n_proj
    # no dynamic second serve of c1
    assert sum(1 for r in live["client_served"] if r["c_id"] == "c1") == 1
    # no c2 → c1 insert edge on trip 2
    assert not any(r["s_loc"] == "c2" and r["e_loc"] == "c1" for r in live["drive_routes"])
    # week still ends at depot
    assert max(r["e_time"] for r in live["drive_routes"] if r["e_loc"] == "depot") == 2240


def test_dynamic_unable_to_handle_metrics(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, live, projected = run_week_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_failure_config(dynamic_retry_enabled=False),
        )
        _assert_failure_golden(live, projected)

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        # Handle ran but could not insert; Apply never succeeds
        assert int(acts.get("dynamic_algorithm.DynamicRequestHandle", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) == 0
        # retry off → Skip never fires
        assert int(acts.get("dynamic_algorithm.Skip", 0)) == 0
        assert int(acts.get("dynamic_algorithm.RetryUnable", 0)) == 0


def test_dynamic_attempts_exceeded_skip(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, live, projected = run_week_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_failure_config(dynamic_retry_enabled=True),
        )
        _assert_failure_golden(live, projected)

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        # retries climb attempt past 3 → Skip
        assert int(acts.get("dynamic_algorithm.RetryUnable", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.Skip", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) == 0
