"""Mid-route capacity overflow e2e: Serve inserts unload between two c2 visits.

Trunk vehicle_cap_max=150, clients start at 100. After c1, remaining trunk is 50;
first c2 overflows (done=False, cap=50), Serve prepends unload, then second c2
finishes leftover. Batch is depot→…→depot (trailing unload+depot). Dynamic off.
"""

from __future__ import annotations

import importlib

from cpnpy.cpn.cpn_imp import Token

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from metric.bundle import normalize_metric_bundle
from swmdcvrptw.mtdvrptw import NetConfig
from test.e2e.runner import (
    client_state,
    pairwise_map_edges,
    restore_sim_paths,
    run_week_pipeline,
)

_VEHICLE_CAP = 150

GOLDEN = {
    "drive_routes": [
        {"v_id": "v1", "s_loc": "depot", "e_loc": "c1", "s_time": 0, "e_time": 100,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c1", "e_loc": "c2", "s_time": 280, "e_time": 380,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 560, "e_time": 660,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "c2", "s_time": 1020, "e_time": 1120,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "c2", "e_loc": "unload", "s_time": 1300, "e_time": 1400,
         "drive_time": 100, "drive_distance": 100},
        {"v_id": "v1", "s_loc": "unload", "e_loc": "depot", "s_time": 1760, "e_time": 1860,
         "drive_time": 100, "drive_distance": 100},
    ],
    "vehicle_unloads": [
        {"v_id": "v1", "dist_trvl": 300, "u_time": 660, "cap": 150},
        {"v_id": "v1", "dist_trvl": 500, "u_time": 1400, "cap": 50},
    ],
    "client_states": [
        {"c_id": "c1", "s_time": 0, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 0, "cap": 100, "full": False, "overflow": False},
        {"c_id": "c1", "s_time": 100, "cap": 0, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 380, "cap": 50, "full": False, "overflow": False},
        {"c_id": "c2", "s_time": 1120, "cap": 0, "full": False, "overflow": False},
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
        {"v_id": "v1", "loc": "c2", "event": "finished_drive", "e_time": 1120},
        {"v_id": "v1", "loc": "c2", "event": "serve", "e_time": 1300},
        {"v_id": "v1", "loc": "c2", "event": "finished_wait", "e_time": 1300},
        {"v_id": "v1", "loc": "unload", "event": "finished_drive", "e_time": 1400},
        {"v_id": "v1", "loc": "unload", "event": "unload", "e_time": 1760},
        {"v_id": "v1", "loc": "unload", "event": "finished_wait", "e_time": 1760},
        {"v_id": "v1", "loc": "depot", "event": "finished_drive", "e_time": 1860},
    ],
    "client_served": [
        {"v_id": "v1", "c_id": "c1", "cap": 100, "overflow": False, "done": True, "s_time": 100},
        {"v_id": "v1", "c_id": "c2", "cap": 50, "overflow": False, "done": False, "s_time": 380},
        {"v_id": "v1", "c_id": "c2", "cap": 50, "overflow": False, "done": True, "s_time": 1120},
    ],
}


def _on_demand_unload_config() -> NetConfig:
    """depot → c1 → c2 → c2 → unload → depot (Serve inserts unload between the c2s)."""
    clients = ["c1", "c2"]
    edges = pairwise_map_edges(["depot", "unload", "c1", "c2"])
    route = VehicleRoute(
        state=VehicleState(
            vehicle_id="v1",
            capacity=_VEHICLE_CAP,
            distance_travelled=0,
            current_location=Location("depot", 0),
        ),
        locations=Locations(
            locations=[
                Location("c1", 0),
                Location("c2", 0),
                Location("c2", 0),
                Location("unload", 0),
                Location("depot", 0),
            ]
        ),
    )
    return NetConfig(
        load_clients=lambda: list(clients),
        load_vehicles=lambda: ["v1"],
        load_client_state_partitions=lambda: [Token(0, 0)],
        load_client_states=lambda _partition: [client_state(c, 100) for c in clients],
        load_route_partitions=lambda: [Token(0, 0)],
        load_route_states=lambda _partition: list(edges),
        load_batch_routes=lambda: [route],
        vehicle_cap_max=_VEHICLE_CAP,
        dynamic_enabled=False,
    )


def test_on_demand_unload_dynamic_disabled(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    # dynamic must stay off so Measure/Accept cannot rewrite the fixed batch route
    assert sim_user.dynamic_enabled is False
    with restore_sim_paths(sim_user):
        _ocel_path, live, projected = run_week_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_on_demand_unload_config(),
        )
        n_live = normalize_metric_bundle(live)
        n_proj = normalize_metric_bundle(projected)
        n_gold = normalize_metric_bundle(GOLDEN)
        # live flush must match the locked golden for this scenario
        assert n_live == n_gold
        # OCEL domain projection must reproduce the same MetricBundle
        assert n_proj == n_gold
        # live and projected must agree with each other
        assert n_live == n_proj

        # capacity overflow on first c2 visit: partial serve then unload
        partial = [r for r in live["client_served"] if r["c_id"] == "c2" and r["done"] is False]
        assert len(partial) == 1
        assert partial[0]["cap"] == 50
        # leftover after unload is completed on the second c2 stop
        done_c2 = [r for r in live["client_served"] if r["c_id"] == "c2" and r["done"] is True]
        assert len(done_c2) == 1
        assert done_c2[0]["cap"] == 50
        # Serve-inserted mid-route unload appears as c2 → unload before returning to c2
        assert any(
            r["s_loc"] == "c2" and r["e_loc"] == "unload" and r["s_time"] == 560
            for r in live["drive_routes"]
        )
        assert any(
            r["s_loc"] == "unload" and r["e_loc"] == "c2"
            for r in live["drive_routes"]
        )
        # first unload dumps the full mid-route load (150); second dumps leftover (50)
        caps = sorted(r["cap"] for r in live["vehicle_unloads"])
        assert caps == [50, 150]
