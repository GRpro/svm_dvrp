"""Streamlit reruns must reuse one SimulationRuntime so metric collectors survive."""

import csv
import importlib
import sys
from pathlib import Path

import pytest

import setup

PROJECT_ROOT = Path(__file__).resolve().parents[1]
METRIC_DIR = PROJECT_ROOT / "simulate" / "metric"


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("sim_user")
    finally:
        sys.path.pop(0)


def test_get_or_build_runtime_reuses_runtime_and_metric_lists():
    """Regression: rebuilding the net on every Streamlit rerun wiped metric_* lists."""
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()
    sim_user.batch_routes = []

    from swmdcvrptw.mtdvrptw import STREAMLIT_SESSION_RUNTIME, get_or_build_runtime_for_streamlit

    session = {}
    runtime1 = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime1.context.env["metric_drive_route"].append({"probe": 1})

    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session)
    assert runtime2 is runtime1
    assert session[STREAMLIT_SESSION_RUNTIME] is runtime1
    assert runtime2.cpn is runtime1.cpn
    assert runtime2.marking is runtime1.marking
    assert runtime2.context is runtime1.context
    assert runtime2.context.env["metric_drive_route"] == [{"probe": 1}]


def test_write_metrics_keeps_rows_across_streamlit_style_rerun():
    """Rebuild-before-WriteMetrics with session reuse must not write header-only CSVs."""
    assert setup.TRAIN_BATCH_MODEL_ON_STARTUP is False
    assert setup.USE_PRETRAINED_BATCH_MODEL is True

    sim_user = _load_sim_user()
    sim_user.batch_routes = []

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
        if "scheduler.WriteMetrics" in by_name and context.env["metric_drive_route"]:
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

    drive_before = len(context.env["metric_drive_route"])
    assert drive_before > 0

    # Streamlit script rerun: same session must reuse collectors via the runtime.
    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session)
    assert runtime2 is runtime
    assert runtime2.context is context
    assert runtime2.marking is marking
    assert len(runtime2.context.env["metric_drive_route"]) == drive_before

    wm = cpn.get_transition_by_name("scheduler.WriteMetrics")
    assert cpn.is_enabled(wm, marking, context)
    cpn.fire_transition(wm, marking, context)

    drive_csv = METRIC_DIR / "metric_drive_routes_1.csv"
    assert drive_csv.is_file()
    with drive_csv.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows, "WriteMetrics wrote headers only after Streamlit-style rerun"
    assert len(rows) == drive_before


def test_clear_metric_collectors_empties_context_lists():
    from swmdcvrptw.mtdvrptw import clear_metric_collectors, get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime.context.env["metric_drive_route"].append({"probe": 1})
    runtime.context.env["metric_vehicle_state"].append({"probe": 1})
    clear_metric_collectors(runtime.context)
    assert runtime.context.env["metric_drive_route"] == []
    assert runtime.context.env["metric_vehicle_state"] == []


def test_sync_sim_time_from_marking_after_reset_style_clock():
    """Reset restores marking clock to 0; time() must not keep the pre-reset value."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit, sync_sim_time_from_marking

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    box = runtime.context.env["_sim_time"]
    box[0] = 12_345
    assert runtime.context.env["time"]() == 12_345

    runtime.reset_marking()
    sync_sim_time_from_marking(runtime.context, runtime.marking)
    assert runtime.marking.global_clock == 0
    assert runtime.context.env["time"]() == 0


def test_reset_run_mutables_clears_routes_and_marking_restores_this_period():
    """Reset clears batch_routes; ThisPeriod comes back from the initial marking."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit, reset_run_mutables

    sim_user = _load_sim_user()
    sim_user.batch_routes = []
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)

    assert runtime.marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 0
    # Simulate mid-run period counter (would be set by ScheduleNext arcs).
    runtime.marking.set_tokens("scheduler.ThisPeriod", [2])
    runtime.context.env["batch_routes"].append({"probe": "route"})
    if sim_user.batch_routes is not runtime.context.env["batch_routes"]:
        sim_user.batch_routes.append({"probe": "route-mod"})

    reset_run_mutables(runtime.context)
    runtime.reset_marking()
    assert runtime.context.env["batch_routes"] == []
    assert sim_user.batch_routes == []
    assert runtime.marking.get_multiset("scheduler.ThisPeriod").tokens[0].value == 0


def test_schedule_next_increments_this_period():
    """ScheduleNext advances untimed ThisPeriod while delaying the week gate."""
    from swmdcvrptw.mtdvrptw import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    sim_user.batch_routes = []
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
