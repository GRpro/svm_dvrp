"""simulate_mini OCC showcase: Wave A lost_anchor + Wave B version_mismatch.

Disk fixture (``simulate_mini/`` + ``config.py``) is the operator source of truth.
In-memory ``_showcase_config`` keeps the same topology and non-zero delays.
"""

from __future__ import annotations

import importlib
import shutil
from collections import Counter
from pathlib import Path

import pm4py
from cpnpy.cpn.cpn_imp import Token

from common.datatype import Location, Locations, VehicleRoute, VehicleState
from metric.ocel_project import project_dynamic_requests, OcelIndex
from swmdcvrptw.algorithms import FixedBatchAlgorithm
from swmdcvrptw.mtdvrptw import DEFAULT_VEHICLE_CAP_MAX as VEHICLE_TRUNK_CAPACITY
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.run_config import load_build_config
from swmdcvrptw.simulation_paths import SimulationPaths
from test.e2e.runner import (
    MAP_EDGE,
    client_state,
    pairwise_map_edges,
    restore_sim_paths,
    run_sim_pipeline,
)

REFILL_AT = 3500
CLIENT_CAP_FULL = 4000
SENSOR_PERIOD = 3600
HORIZON_SECONDS = 8000
IN_MEMORY_DYNAMIC_DISABLE_AT = 4000
HANDLE_DELAY = 500

MINI_ROOT = Path(__file__).resolve().parents[2] / "simulate_mini"


def _showcase_map_edges():
    """Complete graph; cheap Wave A triangles; expensive unload→c1 / c1→depot."""
    edges = pairwise_map_edges(
        ["depot", "unload", "c1", "c2", "c3", "c4"], edge=MAP_EDGE
    )
    cheap = {
        ("c2", "c1"): 10,
        ("c1", "unload"): 10,
        ("c1", "c3"): 5,
        ("c3", "c2"): 5,
        ("unload", "c3"): 5,
        ("c3", "depot"): 5,
    }
    expensive = {
        ("unload", "c1"): 500,
        ("c1", "depot"): 500,
        ("c2", "c3"): 500,
        ("c3", "unload"): 500,
    }
    for e in edges:
        key = (e["from"], e["to"])
        if key in cheap:
            e["e_dist"] = e["e_time"] = cheap[key]
        elif key in expensive:
            e["e_dist"] = e["e_time"] = expensive[key]
    return edges


def _showcase_config(*, dynamic_enabled: bool = True) -> NetConfig:
    clients = ["c1", "c2", "c3", "c4"]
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
                Location("c2", 5000),
                Location("unload", 5460),
                Location("depot", 5560),
            ]
        ),
    )
    states_by_partition = {
        0: [
            client_state("c1", 2000),
            client_state("c2", 2000),
            client_state("c3", 4000),
            client_state("c4", 0),
        ],
        REFILL_AT: [
            client_state("c1", 4000),
            client_state("c2", 0),
            client_state("c3", 0),
            client_state("c4", 4000),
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
        dynamic_disable_at=IN_MEMORY_DYNAMIC_DISABLE_AT,
        dynamic_handle_delay=HANDLE_DELAY,
    )


def _assert_showcase_outcomes(dyn_rows, projected, *, horizon: int, handle_delay: int):
    by_outcome = Counter(r["outcome"] for r in dyn_rows)
    assert by_outcome.get("inserted", 0) == 3
    assert by_outcome.get("planner_ignored", 0) == 0
    assert len(dyn_rows) == 3

    by_id = {r["c_id"]: r for r in dyn_rows}
    assert set(by_id) == {"c1", "c3", "c4"}

    wave_a = by_id["c3"]
    assert wave_a["outcome"] == "inserted"
    assert int(wave_a["attempts"]) >= 2
    assert wave_a.get("fail_reason") == "lost_anchor"
    wave_b = [by_id["c1"], by_id["c4"]]
    assert all(r["outcome"] == "inserted" for r in wave_b)
    first_ok = [r for r in wave_b if int(r["attempts"]) == 1]
    retried = [r for r in wave_b if r.get("fail_reason") == "version_mismatch"]
    assert len(first_ok) == 1
    assert len(retried) == 1
    assert int(retried[0]["attempts"]) >= 2
    wave_a_done = int(wave_a["outcome_time"])
    for r in wave_b:
        assert int(r["accept_time"]) > wave_a_done
        if r.get("accept_time") not in (None, ""):
            assert int(r["accept_time"]) <= horizon
    assert int(first_ok[0].get("freeze_seconds") or 0) >= handle_delay

    for r in dyn_rows:
        assert int(r["r_time"]) <= horizon

    served = Counter(row["c_id"] for row in projected["client_served"])
    assert served["c1"] >= 1
    assert served["c2"] >= 1
    assert any(
        r["s_loc"] == "c1" and r["e_loc"] == "c2" for r in projected["drive_routes"]
    )


def test_dynamic_showcase_occ_waves(tmp_path):
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    config = _showcase_config(dynamic_enabled=True)
    with restore_sim_paths(sim_user):
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            tmp_path,
            seed=0,
            config=config,
        )
        dyn_rows = project_dynamic_requests(OcelIndex.from_path(ocel_path))
        _assert_showcase_outcomes(
            dyn_rows,
            projected,
            horizon=config.horizon_seconds,
            handle_delay=config.dynamic_handle_delay,
        )

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        assert int(acts.get("dynamic_algorithm.Accept", 0)) >= 3
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) >= 4


def test_simulate_mini_files_dynamic_showcase(tmp_path):
    """Copy ``simulate_mini/`` inputs; use run-root ``config.py`` factory."""
    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    fixture = tmp_path / "mini"
    shutil.copytree(
        MINI_ROOT,
        fixture,
        ignore=shutil.ignore_patterns("metric", "*.jsonocel", "__pycache__"),
    )
    (fixture / "metric").mkdir(exist_ok=True)
    (fixture / "model").mkdir(exist_ok=True)
    batch_src = MINI_ROOT / "model" / "result_batch_routes.txt"
    batch_dst = fixture / "model" / "result_batch_routes.txt"
    if batch_src.exists() and not batch_dst.exists():
        shutil.copy(batch_src, batch_dst)
    with restore_sim_paths(sim_user):
        paths = SimulationPaths.from_root(fixture)
        config = load_build_config(paths)
        assert config.dynamic_enabled is True
        assert config.dynamic_disable_at == 4000
        assert config.dynamic_handle_delay == 500
        assert config.service_seconds == 180
        assert config.unload_seconds == 360
        ocel_path, projected = run_sim_pipeline(
            sim_user,
            fixture,
            seed=0,
            config=config,
        )
        dyn_rows = project_dynamic_requests(OcelIndex.from_path(ocel_path))
        _assert_showcase_outcomes(
            dyn_rows,
            projected,
            horizon=config.horizon_seconds,
            handle_delay=config.dynamic_handle_delay,
        )

        ocel = pm4py.read_ocel2(str(ocel_path))
        acts = ocel.events["ocel:activity"].value_counts()
        assert int(acts.get("dynamic_algorithm.Accept", 0)) >= 3
        assert int(acts.get("dynamic_algorithm.ApplyRouteUpdate", 0)) >= 4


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
