"""Dynamic accept e2e: planned client re-fills and real solver re-inserts.

Trip 1 serves c1; trip 2 is planned without c1. After refill (t=1000) Measure
emits a request; handle_dynamic_request inserts c1 into trip 2 (unique cheap
c2→c1→unload). Routes start and end at depot. Full MetricBundle golden.
"""

from __future__ import annotations

import importlib
from collections import Counter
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
    run_sim_pipeline,
)

# Refill before Measure@1120 so SetState applies before sensors read caps.
REFILL_AT = 1000
CLIENT_CAP_FULL = 100
SENSOR_PERIOD = 1120
HORIZON_SECONDS = 5000

GOLDEN = {
    "drive_routes": [
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c1", "s_time": 0, "e_time": 100,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c1", "e_loc": "c2", "s_time": 280, "e_time": 380,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 560, "e_time": 660,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 1020, "e_time": 1120,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c2", "s_time": 1240, "e_time": 1340,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "c1", "s_time": 1520, "e_time": 1530,
         "drive_time": 10, "drive_distance": 10},
        {"v_id": "v1", "s_loc": "c1", "e_loc": "unload", "s_time": 1710, "e_time": 1720,
         "drive_time": 10, "drive_distance": 10},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 2140, "e_time": 2240,
         "drive_time": 100, "drive_distance": 100},
    ],
    "vehicle_unloads": [
        {"v_id": "v1", "dist_trvl": 300, "u_time": 660, "cap": 100},
        {"v_id": "v1", "dist_trvl": 520, "u_time": 1720, "cap": 100},
    ],
    "client_states": [
        {"c_id": "c1", "s_time": 0, "cap": 50, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 0, "cap": 50, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 100, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 380, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 1000, "cap": 100, "full": True, "overflow": False},
        {"c_id": "c2", "s_time": 1000, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 1340, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 1530, "cap": 0, "full": False, "overflow": False},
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
        {"v_id": "v1", "loc": "depot", "event": "depot", "e_time": 1240},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 1240},
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 1240},
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 1340},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 1520},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 1520},
        {"v_id": "v1", "loc": "c1", "event": "finished_drive", "e_time": 1530},
        {"v_id": "v1", "loc": "c1", "event": "finished_wait", "e_time": 1710},
        {"v_id": "v1", "loc": "c1", "event": "serve", "e_time": 1710},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 1720},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 2080},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 2140},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 2240},
    ],
    "client_served": [
        {"v_id": "v1", "c_id": "c1", "cap": 50, "overflow": False, "done": True, "s_time": 100},
        {"v_id": "v1", "c_id": "c2", "cap": 50, "overflow": False, "done": True, "s_time": 380},
        {"v_id": "v1", "c_id": "c2", "cap": 0, "overflow": False, "done": True, "s_time": 1340},
        {"v_id": "v1", "c_id": "c1", "cap": 100, "overflow": False, "done": True, "s_time": 1530},
    ],
}


def _accept_map_edges():
    """Pairwise map with uniquely cheapest c2→c1→unload insert on trip 2."""
    locs = ["depot", "unload", "c1", "c2"]
    edges = [
        {"from": a, "to": b, "e_dist": MAP_EDGE, "e_time": MAP_EDGE}
        for a, b in permutations(locs, 2)
    ]
    for e in edges:
        if (e["from"], e["to"]) == ("c2", "c1"):
            e["e_dist"] = e["e_time"] = 10
        if (e["from"], e["to"]) == ("c1", "unload"):
            e["e_dist"] = e["e_time"] = 10
        if (e["from"], e["to"]) in (("unload", "c1"), ("c1", "depot")):
            e["e_dist"] = e["e_time"] = 500
    return edges


def _accept_config() -> NetConfig:
    """depot→c1→c2→unload→depot→c2→(insert c1)→unload→depot."""
    clients = ["c1", "c2"]
    edges = _accept_map_edges()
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
        dynamic_retry_enabled=False,
        client_cap_full=CLIENT_CAP_FULL,
        client_cap_overflow=CLIENT_CAP_FULL * 10,
        sensor_measure_period=SENSOR_PERIOD,
        horizon_seconds=HORIZON_SECONDS,
    )


def test_dynamic_accept_refill(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, live, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_accept_config(),
        )
        n_live = normalize_metric_bundle(live)
        n_proj = normalize_metric_bundle(projected)
        n_gold = normalize_metric_bundle(GOLDEN)
        # live flush must match the locked accept golden
        assert n_live == n_gold
        # OCEL projection must reproduce the same MetricBundle
        assert n_proj == n_gold
        # live and projected must agree
        assert n_live == n_proj

        served_counts = Counter(row["c_id"] for row in live["client_served"])
        # planned trip-1 serve plus dynamic re-insert on trip 2
        assert served_counts["c1"] >= 2
        # dynamic insert appears as c2 → c1 on trip 2
        assert any(
            r["s_loc"] == "c2" and r["e_loc"] == "c1" and r["drive_distance"] == 10
            for r in live["drive_routes"]
        )
        # week still ends at depot
        assert max(r["e_time"] for r in live["drive_routes"] if r["e_loc"] == "depot") == 2240

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        # real Accept → Handle → Apply path (no stubs)
        assert int(acts.get("dynamic_algorithm.Accept", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.DynamicRequestHandle", 0)) >= 1
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) >= 1
