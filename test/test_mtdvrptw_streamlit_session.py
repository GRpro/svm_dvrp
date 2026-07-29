"""Streamlit reruns must reuse one SimulationRuntime; metrics live on list-token places."""

import csv
import importlib
import sys
from pathlib import Path

import pytest

import setup

PROJECT_ROOT = Path(__file__).resolve().parents[1]
METRIC_DIR = PROJECT_ROOT / "simulate" / "metric"

METRIC_PLACES = (
    "metrics.DriveRoute",
    "metrics.VehicleUnloads",
    "metrics.ClientStates",
    "metrics.VehicleStates",
    "metrics.ClientServed",
    "metrics.ClientRequestSensor",
    "metrics.ClientRequest",
    "metrics.HandledDynamicRequests",
)


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("sim_user")
    finally:
        sys.path.pop(0)


def _metric_list(marking, place_name: str):
    toks = marking.get_multiset(place_name).tokens
    assert len(toks) == 1
    return toks[0].value


def test_get_or_build_runtime_reuses_runtime_and_metric_places():
    """Regression: rebuilding the net on every Streamlit rerun wiped metric collectors."""
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()

    from swmdcvrptw.mtdvrptw import STREAMLIT_SESSION_RUNTIME, get_or_build_runtime_for_streamlit

    session = {}
    runtime1 = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime1.marking.set_tokens("metrics.DriveRoute", [[{"probe": 1}]])

    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session)
    assert runtime2 is runtime1
    assert session[STREAMLIT_SESSION_RUNTIME] is runtime1
    assert runtime2.cpn is runtime1.cpn
    assert runtime2.marking is runtime1.marking
    assert runtime2.context is runtime1.context
    assert _metric_list(runtime2.marking, "metrics.DriveRoute") == [{"probe": 1}]
    for key in (
        "metric_drive_route",
        "metric_vehicle_state",
        "handled_dynamic_client_requests",
        "_sim_time",
    ):
        assert key not in runtime2.context.env


def test_write_metrics_keeps_rows_across_streamlit_style_rerun():
    """Rebuild-before-WriteMetrics with session reuse must not write header-only CSVs."""
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()

    for stale in METRIC_DIR.glob("metric_*_1.csv"):
        stale.unlink(missing_ok=True)

    from cpnpy.simulation.simu import get_enabled_transitions
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    cpn, marking, context = runtime.cpn, runtime.marking, runtime.context

    step = 0
    max_steps = 100000
    while step < max_steps:
        enabled = get_enabled_transitions(cpn, marking, context)
        if not enabled:
            before = marking.global_clock
            cpn.advance_global_clock(marking)
            if marking.global_clock == before:
                pytest.fail("deadlock before WriteMetrics enabled")
            step += 1
            continue
        by_name = {t.name: t for t in enabled}
        if "scheduler.WriteMetrics" in by_name and _metric_list(marking, "metrics.DriveRoute"):
            break
        t = next(
            (x for x in enabled if x.name != "scheduler.WriteMetrics"),
            enabled[0],
        )
        if t.name == "scheduler.WriteMetrics":
            break
        cpn.fire_transition(t, marking, context)
        step += 1
    else:
        pytest.fail("max steps before WriteMetrics")

    drive_before = len(_metric_list(marking, "metrics.DriveRoute"))
    assert drive_before > 0

    # Streamlit script rerun: same session must reuse collectors via the runtime.
    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session)
    assert runtime2 is runtime
    assert runtime2.context is context
    assert runtime2.marking is marking
    assert len(_metric_list(runtime2.marking, "metrics.DriveRoute")) == drive_before

    wm = cpn.get_transition_by_name("scheduler.WriteMetrics")
    assert cpn.is_enabled(wm, marking, context)
    cpn.fire_transition(wm, marking, context)

    drive_csv = METRIC_DIR / "metric_drive_routes_1.csv"
    assert drive_csv.is_file()
    with drive_csv.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows, "WriteMetrics wrote headers only after Streamlit-style rerun"
    assert len(rows) == drive_before
    assert _metric_list(marking, "metrics.DriveRoute") == []


def test_initial_metrics_places_are_empty_lists():
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    runtime = get_or_build_runtime_for_streamlit(sim_user, {})
    for place in METRIC_PLACES:
        assert _metric_list(runtime.marking, place) == []


def test_reset_marking_clears_metric_places_and_time():
    """Reset restores empty metric lists; global_marking.time tracks marking.global_clock."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime.marking.set_tokens("metrics.DriveRoute", [[{"probe": 1}]])
    runtime.marking.set_tokens("metrics.VehicleStates", [[{"probe": 1}]])
    runtime.marking.global_clock = 12_345
    runtime.context.bind_marking(runtime.marking)
    assert runtime.context.env["global_marking"].time == 12_345

    runtime.reset_marking()
    runtime.context.bind_marking(runtime.marking)
    assert runtime.marking.global_clock == 0
    assert runtime.context.env["global_marking"].time == 0
    assert _metric_list(runtime.marking, "metrics.DriveRoute") == []
    assert _metric_list(runtime.marking, "metrics.VehicleStates") == []


def test_reset_marking_restores_this_period():
    """Reset restores ThisPeriod from the initial marking (no batch_routes mutable)."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)

    assert runtime.marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 0
    runtime.marking.set_tokens("scheduler.ThisPeriod", [2])

    runtime.reset_marking()
    assert runtime.marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 0


def test_schedule_next_increments_this_period():
    """ScheduleNext advances untimed ThisPeriod while delaying the week gate."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    runtime = get_or_build_runtime_for_streamlit(sim_user, {})
    cpn, marking, context = runtime.cpn, runtime.marking, runtime.context

    assert marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 0
    assert marking.get_multiset("scheduler.Period").tokens[0].value == 1

    schedule = next(t for t in cpn.transitions if t.name == "scheduler.ScheduleNext")
    cpn.fire_transition(schedule, marking, context)
    assert marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 1
    period_toks = marking.get_multiset("scheduler.Period").tokens
    assert len(period_toks) == 1
    assert period_toks[0].value == 2
    assert period_toks[0].timestamp >= 604800


def test_legacy_session_keys_do_not_rehydrate_as_runtime():
    """Old marking/cpn keys must be ignored; build a fresh SimulationRuntime."""
    from cpnpy.visualization.streamlit import SimulationRuntime
    from swmdcvrptw.mtdvrptw import STREAMLIT_SESSION_RUNTIME, get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {
        "mtdvrptw_cpn": object(),
        "mtdvrptw_marking": object(),
        "mtdvrptw_context": object(),
        "mtdvrptw_cpn_built": True,
    }
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    assert isinstance(runtime, SimulationRuntime)
    assert session[STREAMLIT_SESSION_RUNTIME] is runtime
    assert runtime.cpn is not session["mtdvrptw_cpn"]
