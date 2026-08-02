"""Integration: pretrained batch model completes one scheduler horizon with drive metrics."""

import importlib
import random
import sys
from pathlib import Path

from cpnpy.simulation.ocel_simu import simulate_cpn_to_ocel

from metric.ocel_project import OcelIndex, project_all_metrics
from swmdcvrptw.mtdvrptw import NetConfig, build_net

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


def _run_pretrained_ocel_metrics(*, seed: int = 0):
    sim_user = _load_sim_user()
    config = NetConfig.from_defaults()
    cpn, marking, context = build_net(sim_user, config)
    random.seed(seed)
    ocel = simulate_cpn_to_ocel(cpn, marking, context)
    metrics = project_all_metrics(OcelIndex.from_ocel(ocel))
    return ocel, metrics


def test_pretrained_produces_drive_metrics():
    ocel, metrics = _run_pretrained_ocel_metrics(seed=0)
    assert metrics["drive_routes"]
    assert any(r["drive_distance"] > 0 for r in metrics["drive_routes"])
    assert "scheduler.CompleteHorizon" in set(ocel.events["ocel:activity"])


def test_natural_enabled_order_reaches_horizon():
    """simulate_cpn_to_ocel picks randomly among equal-priority enabled transitions."""
    ocel, metrics = _run_pretrained_ocel_metrics(seed=0)
    assert metrics["drive_routes"]
    assert any(r["drive_distance"] > 0 for r in metrics["drive_routes"])
    assert "scheduler.CompleteHorizon" in set(ocel.events["ocel:activity"])
