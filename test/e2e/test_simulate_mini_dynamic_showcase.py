"""simulate_mini-shaped showcase: inserted + planner_ignored + planned serves.

In-memory NetConfig mirrors the redesigned ``simulate_mini`` topology (c1
insertable, c3 ignored, c2 planned) with short horizon for CI.
"""

from __future__ import annotations

import importlib
from collections import Counter
from itertools import permutations

import pm4py
from cpnpy.cpn.cpn_imp import Token

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from metric.ocel_project import project_dynamic_requests, OcelIndex
from swmdcvrptw.algorithms import FixedBatchAlgorithm
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.sim_user import vehicle_cap_max as VEHICLE_TRUNK_CAPACITY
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


def _showcase_map_edges():
    """c1 has cheap trip-2 insert (c2→c1→unload); c3 has no trip-2 insert edges."""
    edges = [
        {"from": a, "to": b, "e_dist": MAP_EDGE, "e_time": MAP_EDGE}
        for a, b in permutations(["depot", "unload", "c1", "c2"], 2)
    ]
    for e in edges:
        if (e["from"], e["to"]) == ("c2", "c1"):
            e["e_dist"] = e["e_time"] = 10
        if (e["from"], e["to"]) == ("c1", "unload"):
            e["e_dist"] = e["e_time"] = 10
        if (e["from"], e["to"]) in (("unload", "c1"), ("c1", "depot")):
            e["e_dist"] = e["e_time"] = 500
    # c3 reachable only for trip-1 bookkeeping edges; no c2/c3/unload triangle.
    edges += [
        {"from": "depot", "to": "c3", "e_dist": 100, "e_time": 100},
        {"from": "c3", "to": "depot", "e_dist": 100, "e_time": 100},
    ]
    return edges


def _showcase_config(*, dynamic_enabled: bool = True) -> NetConfig:
    clients = ["c1", "c2", "c3"]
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
        0: [
            client_state("c1", 50),
            client_state("c2", 50),
            client_state("c3", 0),
        ],
        REFILL_AT: [
            client_state("c1", 100),
            client_state("c2", 0),
            client_state("c3", 100),
        ],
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
        load_route_states=lambda _partition: list(_showcase_map_edges()),
        batch_algorithm=FixedBatchAlgorithm.from_routes([route]),
        dynamic_enabled=dynamic_enabled,
        client_cap_full=CLIENT_CAP_FULL,
        client_cap_overflow=CLIENT_CAP_FULL * 10,
        sensor_measure_period=SENSOR_PERIOD,
        horizon_seconds=HORIZON_SECONDS,
        dynamic_handle_delay=0,
    )


def test_dynamic_showcase_inserted_and_planner_ignored(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_showcase_config(dynamic_enabled=True),
        )
        dyn_rows = project_dynamic_requests(OcelIndex.from_path(ocel_path))
        assert any(r["c_id"] == "c1" and r["outcome"] == "inserted" for r in dyn_rows)
        assert any(
            r["c_id"] == "c3" and r["outcome"] == "planner_ignored" for r in dyn_rows
        )

        served = Counter(row["c_id"] for row in projected["client_served"])
        assert served["c1"] >= 1  # planned trip-1
        assert served["c2"] >= 1  # planned
        assert any(
            r["s_loc"] == "c2" and r["e_loc"] == "c1"
            for r in projected["drive_routes"]
        )

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        assert int(acts.get("dynamic_algorithm.Accept", 0)) >= 2
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) >= 1


def test_simulate_mini_files_dynamic_showcase(tmp_path):
    """Copy ``simulate_mini/`` inputs; default caps/sensor; short horizon for CI."""
    import shutil
    from pathlib import Path

    from swmdcvrptw.mtdvrptw import NetConfig
    from swmdcvrptw.simulation_paths import SimulationPaths

    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    mini_root = Path(__file__).resolve().parents[2] / "simulate_mini"
    fixture = tmp_path / "mini"
    shutil.copytree(
        mini_root,
        fixture,
        ignore=shutil.ignore_patterns("metric", "*.jsonocel"),
    )
    (fixture / "metric").mkdir(exist_ok=True)
    (fixture / "model").mkdir(exist_ok=True)
    batch_src = mini_root / "model" / "result_batch_routes.txt"
    batch_dst = fixture / "model" / "result_batch_routes.txt"
    if batch_src.exists() and not batch_dst.exists():
        shutil.copy(batch_src, batch_dst)
    with restore_sim_paths(sim_user):
        paths = SimulationPaths.from_root(fixture)
        config = NetConfig.from_defaults(
            batch_routes_path=paths.batch_routes(),
            dynamic_enabled=True,
            horizon_seconds=8000,
            dynamic_handle_delay=0,
        )
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            fixture,
            seed=0,
            config=config,
        )
        dyn_rows = project_dynamic_requests(OcelIndex.from_path(ocel_path))
        assert any(r["c_id"] == "c1" and r["outcome"] == "inserted" for r in dyn_rows)
        assert any(
            r["c_id"] == "c3" and r["outcome"] == "planner_ignored" for r in dyn_rows
        )
        served = Counter(row["c_id"] for row in projected["client_served"])
        assert served["c1"] >= 1
        assert served["c2"] >= 1


def test_dynamic_showcase_without_dynamic_no_accept(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    with restore_sim_paths(sim_user):
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=_showcase_config(dynamic_enabled=False),
        )
        assert project_dynamic_requests(OcelIndex.from_path(ocel_path)) == []
        served = Counter(row["c_id"] for row in projected["client_served"])
        assert served["c1"] >= 1
        assert served["c2"] >= 1
