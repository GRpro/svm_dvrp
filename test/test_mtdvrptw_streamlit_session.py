"""Streamlit reruns must reuse one SimulationRuntime; sensor places hold list tokens."""

import importlib
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]

METRIC_PLACES = (
    "metrics.ClientRequestSensor",
    "metrics.HandledDynamicRequests",
)


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


def _metric_list(marking, place_name: str):
    toks = marking.get_multiset(place_name).tokens
    assert len(toks) == 1
    return toks[0].value


def test_get_or_build_runtime_reuses_runtime_and_metric_places():
    """Regression: rebuilding the net on every Streamlit rerun wiped metric collectors."""
    sim_user = _load_sim_user()

    from run_streamlit import STREAMLIT_SESSION_RUNTIME, get_or_build_runtime_for_streamlit

    session = {}
    runtime1 = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime1.marking.set_tokens("metrics.ClientRequestSensor", [[{"probe": 1}]])

    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session)
    assert runtime2 is runtime1
    assert session[STREAMLIT_SESSION_RUNTIME] is runtime1
    assert runtime2.cpn is runtime1.cpn
    assert runtime2.marking is runtime1.marking
    assert runtime2.context is runtime1.context
    assert _metric_list(runtime2.marking, "metrics.ClientRequestSensor") == [{"probe": 1}]
    for key in (
        "metric_drive_route",
        "metric_vehicle_state",
        "handled_dynamic_client_requests",
        "_sim_time",
    ):
        assert key not in runtime2.context.env


def test_complete_horizon_across_streamlit_style_rerun():
    """Session reuse preserves runtime through CompleteHorizon; HorizonCompleted gets a token."""
    sim_user = _load_sim_user()

    from cpnpy.simulation.simu import get_enabled_transitions
    from run_streamlit import get_or_build_runtime_for_streamlit
    from swmdcvrptw.mtdvrptw import NetConfig

    session = {}
    config = NetConfig.from_defaults(horizon_seconds=0)
    runtime = get_or_build_runtime_for_streamlit(sim_user, session, config=config)
    cpn, marking, context = runtime.cpn, runtime.marking, runtime.context

    runtime.marking.set_tokens("metrics.ClientRequestSensor", [[{"probe": 1}]])

    step = 0
    max_steps = 100000
    while step < max_steps:
        enabled = get_enabled_transitions(cpn, marking, context)
        if not enabled:
            before = marking.global_clock
            cpn.advance_global_clock(marking)
            if marking.global_clock == before:
                pytest.fail("deadlock before CompleteHorizon enabled")
            step += 1
            continue
        by_name = {t.name: t for t in enabled}
        if "scheduler.CompleteHorizon" in by_name:
            break
        t = enabled[0]
        cpn.fire_transition(t, marking, context)
        step += 1
    else:
        pytest.fail("max steps before CompleteHorizon")

    assert _metric_list(marking, "metrics.ClientRequestSensor") == [{"probe": 1}]

    runtime2 = get_or_build_runtime_for_streamlit(sim_user, session, config=config)
    assert runtime2 is runtime
    assert runtime2.context is context
    assert runtime2.marking is marking
    assert _metric_list(runtime2.marking, "metrics.ClientRequestSensor") == [{"probe": 1}]

    ch = cpn.get_transition_by_name("scheduler.CompleteHorizon")
    assert cpn.is_enabled(ch, marking, context)
    cpn.fire_transition(ch, marking, context)
    assert marking.get_multiset("scheduler.HorizonCompleted").tokens


def test_initial_metrics_places_are_empty_lists():
    from run_streamlit import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    runtime = get_or_build_runtime_for_streamlit(sim_user, {})
    for place in METRIC_PLACES:
        assert _metric_list(runtime.marking, place) == []


def test_reset_marking_clears_metric_places_and_time():
    """Reset restores empty metric lists; global_marking.time tracks marking.global_clock."""
    from run_streamlit import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)
    runtime.marking.set_tokens("metrics.ClientRequestSensor", [[{"probe": 1}]])
    runtime.marking.global_clock = 12_345
    runtime.context.bind_marking(runtime.marking)
    assert runtime.context.env["global_marking"].time == 12_345

    runtime.reset_marking()
    runtime.context.bind_marking(runtime.marking)
    assert runtime.marking.global_clock == 0
    assert runtime.context.env["global_marking"].time == 0
    assert _metric_list(runtime.marking, "metrics.ClientRequestSensor") == []


def test_reset_marking_restores_week_start():
    """Reset restores RunStart from the initial marking."""
    from run_streamlit import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    session = {}
    runtime = get_or_build_runtime_for_streamlit(sim_user, session)

    assert runtime.marking.get_multiset("scheduler.RunStart").tokens[0].value == 1
    runtime.marking.set_tokens("scheduler.RunStart", [])

    runtime.reset_marking()
    assert runtime.marking.get_multiset("scheduler.RunStart").tokens[0].value == 1


def test_start_week_emits_period_begin_and_end_gate():
    """StartRun fans out: BatchTrainEnabled, DynamicKick, HorizonEndToken at horizon end."""
    from run_streamlit import get_or_build_runtime_for_streamlit

    sim_user = _load_sim_user()
    runtime = get_or_build_runtime_for_streamlit(sim_user, {})
    cpn, marking, context = runtime.cpn, runtime.marking, runtime.context

    assert marking.get_multiset("scheduler.RunStart").tokens[0].value == 1

    start = next(t for t in cpn.transitions if t.name == "scheduler.StartRun")
    cpn.fire_transition(start, marking, context)
    assert len(marking.get_multiset("scheduler.RunStart").tokens) == 0
    assert marking.get_multiset("main.BatchTrainEnabled").tokens[0].value == 1
    assert marking.get_multiset("scheduler.DynamicKick").tokens[0].value == 1
    end_toks = marking.get_multiset("scheduler.HorizonEndToken").tokens
    assert len(end_toks) == 1
    assert end_toks[0].value == 1
    assert end_toks[0].timestamp >= 604800

    dyn = next(t for t in cpn.transitions if t.name == "scheduler.DynamicPeriod")
    cpn.fire_transition(dyn, marking, context)
    assert marking.get_multiset("main.DynamicRequestEnabled").tokens[0].value == 1
    disable_toks = marking.get_multiset("scheduler.DisableToken").tokens
    assert len(disable_toks) == 1
    assert disable_toks[0].timestamp >= 604800


def test_legacy_session_keys_do_not_rehydrate_as_runtime():
    """Old marking/cpn keys must be ignored; build a fresh SimulationRuntime."""
    from cpnpy.visualization.streamlit import SimulationRuntime
    from run_streamlit import STREAMLIT_SESSION_RUNTIME, get_or_build_runtime_for_streamlit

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
