"""Integration: pretrained batch model completes one scheduler week with drive metrics."""

import csv
import importlib
import sys
from pathlib import Path

import pytest

import setup

PROJECT_ROOT = Path(__file__).resolve().parents[1]
METRIC_DIR = PROJECT_ROOT / "simulate" / "metric"

PERIOD1_METRIC_STEMS = (
    "metric_drive_routes_1",
    "metric_vehicle_states_1",
    "metric_vehicle_unloads_1",
    "metric_client_states_1",
    "metric_client_served_1",
)


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("sim_user")
    finally:
        sys.path.pop(0)


def _assert_period1_metric_csvs_nonempty():
    for stem in PERIOD1_METRIC_STEMS:
        path = METRIC_DIR / f"{stem}.csv"
        assert path.is_file(), f"missing {path.name}"
        with path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert rows, f"{path.name} has headers only"


def _run_until_write_metrics(cpn, marking, context, prefer_write_metrics: bool):
    from cpnpy.simulation.simu import get_enabled_transitions

    class WeekDone(Exception):
        pass

    orig_fire = cpn.fire_transition

    def fire(t, marking, context, binding=None):
        result = orig_fire(t, marking, context, binding)
        if t.name == "scheduler.WriteMetrics":
            raise WeekDone()
        return result

    cpn.fire_transition = fire

    step = 0
    max_steps = 100000
    with pytest.raises(WeekDone):
        while step < max_steps:
            while True:
                enabled = get_enabled_transitions(cpn, marking, context)
                if not enabled:
                    break
                if prefer_write_metrics:
                    by_name = {t.name: t for t in enabled}
                    t = by_name.get("scheduler.WriteMetrics") or enabled[0]
                else:
                    t = enabled[0]
                step += 1
                cpn.fire_transition(t, marking, context)
            before = marking.global_clock
            cpn.advance_global_clock(marking)
            if marking.global_clock == before:
                pytest.fail("deadlock before WriteMetrics")

    assert marking.global_clock == 604800


def test_week1_pretrained_produces_drive_metrics():
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()

    for stale in METRIC_DIR.glob("metric_*_1.csv"):
        stale.unlink(missing_ok=True)

    from swmdcvrptw.mtdvrptw import build_net

    cpn, marking, context = build_net(sim_user)
    assert context.env["USE_PRETRAINED_BATCH_MODEL"] is True

    _run_until_write_metrics(cpn, marking, context, prefer_write_metrics=True)

    _assert_period1_metric_csvs_nonempty()
    drive = METRIC_DIR / "metric_drive_routes_1.csv"
    with drive.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert any(float(r["drive_distance"]) > 0 for r in rows)


def test_week1_natural_enabled_order_flushes_metrics_before_schedule_next():
    """Regression: Streamlit-style enabled[0] must flush period-1 metrics at week end.

    Preferring WriteMetrics by name masks a priority race where ScheduleNext
    (same P_LOW) advances ThisPeriod and crashes on missing period-2 pretrained
    routes before WriteMetrics can write CSVs.
    """
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()

    for stale in METRIC_DIR.glob("metric_*_1.csv"):
        stale.unlink(missing_ok=True)

    from swmdcvrptw.mtdvrptw import build_net

    cpn, marking, context = build_net(sim_user)

    write_metrics = cpn.get_transition_by_name("scheduler.WriteMetrics")
    schedule_next = cpn.get_transition_by_name("scheduler.ScheduleNext")
    assert write_metrics.priority < schedule_next.priority

    _run_until_write_metrics(cpn, marking, context, prefer_write_metrics=False)

    _assert_period1_metric_csvs_nonempty()
    drive = METRIC_DIR / "metric_drive_routes_1.csv"
    with drive.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert any(float(r["drive_distance"]) > 0 for r in rows)
