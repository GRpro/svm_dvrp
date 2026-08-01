"""Ideal-case e2e: 1 vehicle, 2 clients, 2 trips each, dynamic disabled.

In-memory ``NetConfig`` — no fixture input files. Map edges use e_dist=100,
e_time=100. SERVICE_SECONDS=180, UNLOAD_SECONDS=360. Clients start with cap=100
and refill +100 when trip 1 returns to depot (t=1120). Each trip ends with
unload. Routes start and end at depot. Clean lane only.
"""

from __future__ import annotations

import importlib
from collections import Counter
from dataclasses import replace

import pytest
from cpnpy.cpn.cpn_imp import Token

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from metric.bundle import normalize_metric_bundle
from setup import VEHICLE_TRUNK_CAPACITY
from swmdcvrptw.mtdvrptw import NetConfig
from test.e2e.runner import (
    client_state,
    pairwise_map_edges,
    restore_sim_paths,
    run_week_pipeline,
)

# Closed-form leave_at schedule; trip 1 returns to depot at 1120 for refill.
REFILL_AT = 1120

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
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c1", "s_time": 1120, "e_time": 1220,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c1", "e_loc": "c2", "s_time": 1400, "e_time": 1500,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 1680, "e_time": 1780,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 2140, "e_time": 2240,
         "drive_time": 100, "drive_distance": 100},
    ],
    "vehicle_unloads": [
        {"v_id": "v1", "dist_trvl": 300, "u_time": 660, "cap": 200},
        {"v_id": "v1", "dist_trvl": 700, "u_time": 1780, "cap": 200},
    ],
    "client_states": [
        {"c_id": "c1", "s_time": 0, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 0, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 100, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 380, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 1120, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 1120, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 1220, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 1500, "cap": 0, "full": False, "overflow": False},
    ],
    "vehicle_states": [
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 0},
        {"v_id": "v1", "loc": "depot", "event": "depot", "e_time": 0},
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 0},
        {"v_id": "v1", "loc": "c1", "event": "finished_drive", "e_time": 100},
        {"v_id": "v1", "loc": "c1", "event": "serve", "e_time": 280},
        {"v_id": "v1", "loc": "c1", "event": "finished_wait", "e_time": 280},
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 380},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 560},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 560},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 660},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 1020},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 1020},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 1120},
        {"v_id": "v1", "loc": "depot", "event": "depot", "e_time": 1120},
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 1120},
        {"v_id": "v1", "loc": "c1", "event": "finished_drive", "e_time": 1220},
        {"v_id": "v1", "loc": "c1", "event": "serve", "e_time": 1400},
        {"v_id": "v1", "loc": "c1", "event": "finished_wait", "e_time": 1400},
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 1500},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 1680},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 1680},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 1780},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 2140},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 2140},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 2240},
    ],
    "client_served": [
        {"v_id": "v1", "c_id": "c1", "cap": 100, "overflow": False, "done": True, "s_time": 100},
        {"v_id": "v1", "c_id": "c2", "cap": 100, "overflow": False, "done": True, "s_time": 380},
        {"v_id": "v1", "c_id": "c1", "cap": 100, "overflow": False, "done": True, "s_time": 1220},
        {"v_id": "v1", "c_id": "c2", "cap": 100, "overflow": False, "done": True, "s_time": 1500},
    ],
}


def _ideal_case_config() -> NetConfig:
    """depot → c1 → c2 → unload → depot → c1 → c2 → unload → depot."""
    clients = ["c1", "c2"]
    edges = pairwise_map_edges(["depot", "unload", "c1", "c2"])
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
                Location("c1", 1400),
                Location("c2", 1680),
                Location("unload", 2140),
                Location("depot", 2240),
            ]
        ),
    )
    states_by_partition = {
        0: [client_state(c, 100) for c in clients],
        REFILL_AT: [client_state(c, 100) for c in clients],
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
        dynamic_enabled=False,
    )


def test_complete_match_dynamic_disabled(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    # dynamic must stay off so Measure/Accept cannot rewrite the fixed batch route
    assert sim_user.dynamic_enabled is False
    with restore_sim_paths(sim_user):
        _ocel_path, live, projected = run_week_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_ideal_case_config(),
        )
        n_live = normalize_metric_bundle(live)
        n_proj = normalize_metric_bundle(projected)
        n_gold = normalize_metric_bundle(GOLDEN)
        # live WriteMetrics flush must match the locked ideal golden
        assert n_live == n_gold
        # OCEL domain projection must reproduce the same MetricBundle
        assert n_proj == n_gold
        # live and projected must agree with each other
        assert n_live == n_proj

        served_counts = Counter(row["c_id"] for row in live["client_served"])
        # two trips × two clients
        assert served_counts == {"c1": 2, "c2": 2}
        # each serve empties a full 100 fill (no mid-route overflow)
        assert all(row["cap"] == 100 for row in live["client_served"])
        # ideal case never leaves a client partially served
        assert all(row["overflow"] is False and row["done"] is True for row in live["client_served"])
        # client state rows never hit full/overflow thresholds
        assert all(row["overflow"] is False and row["full"] is False for row in live["client_states"])
        # initial partition puts both clients at cap 100
        assert any(row["s_time"] == 0 and row["cap"] == 100 for row in live["client_states"])
        # refill at trip-1 depot return time
        assert any(row["s_time"] == REFILL_AT and row["cap"] == 100 for row in live["client_states"])
        # one unload per trip
        assert len(live["vehicle_unloads"]) == 2
        # each unload dumps both clients' fills
        assert all(row["cap"] == 200 for row in live["vehicle_unloads"])
        # uniform map edge length in this closed-form scenario
        assert all(row["drive_distance"] == 100 for row in live["drive_routes"])
        # trip ends unload then depot
        assert live["drive_routes"][-2]["e_loc"] == "unload"
        assert live["drive_routes"][-1]["e_loc"] == "depot"
