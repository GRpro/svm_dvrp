"""Harness smoke: mini build and library analyzer on full topology."""

from __future__ import annotations

from cpnpy.analysis.analyzer import StateSpaceAnalyzer
from cpnpy.simulation.ocel_simu import simulate_cpn_to_ocel

from test.ssa.harness import analyze, assert_valid, build, fired_transitions, mini_config
from test.ssa.worlds import (
    drive_corners_world,
    dynamic_race_world,
    interleaved_smoke_world,
    quiet_hv_world,
    quiet_two_vehicle_join_world,
)


def test_mini_build_is_valid_and_startrun_fires():
    """Smoke — production ``build_net`` mini instance runs to completion.

    Verifies the net passes Streamlit/sim validation and the library OCEL
    simulator (priority order, until deadlock) fires ``StartRun`` and
    ``CompleteHorizon``. Catches broken colorsets, missing arcs, or a fuse
    that never enables kickoff.
    """
    cpn, marking, context = build(mini_config(horizon_seconds=8, dynamic_enabled=False))
    assert_valid(cpn, marking)
    ocel = simulate_cpn_to_ocel(cpn, marking, context)
    activities = set(ocel.events["ocel:activity"])
    assert "scheduler.StartRun" in activities
    assert "scheduler.CompleteHorizon" in activities


def test_horizon_zero_still_builds():
    """Smoke — ``horizon_seconds=0`` still constructs a valid net.

    Verifies degenerate horizon does not crash ``build_net`` / context env.
    """
    cpn, marking, context = build(mini_config(horizon_seconds=0, dynamic_enabled=False))
    assert_valid(cpn, marking)
    assert context.env["horizon_seconds"] == 0


def test_analyze_uses_build_net_context_on_full_quiet_world():
    """Unreduced quiet world completes library SSA.

    Verifies ``StateSpaceAnalyzer`` runs on the full production topology
    (dynamic transitions still present), using the ``build_net`` evaluation
    context, and returns a non-empty reachability graph. No reduced-net slice.
    """
    cpn, marking, context = quiet_hv_world()
    analyzer = analyze(cpn, marking, context)
    assert isinstance(analyzer, StateSpaceAnalyzer)
    assert "horizon_seconds" in context.env
    assert analyzer.get_statistics()["RG_nodes"] >= 1
    assert any(t.name.startswith("dynamic_algorithm.") for t in cpn.transitions)


def test_family_worlds_complete_library_ssa():
    """Smoke — each family world finishes ``StateSpaceAnalyzer`` on full topology.

    Quiet H/V, two-vehicle join, interleaved smoke, dynamic race, and drive
    corners must each produce a finite RG. Fails (or hangs) if a world is still
    too large — shrink the instance; do not fall back to reduction or a custom
    budgeted search.
    """
    for factory in (
        quiet_hv_world,
        quiet_two_vehicle_join_world,
        interleaved_smoke_world,
        dynamic_race_world,
        drive_corners_world,
    ):
        cpn, marking, context = factory()
        analyzer = analyze(cpn, marking, context)
        assert analyzer.get_statistics()["RG_nodes"] >= 1
        if factory is quiet_two_vehicle_join_world:
            assert "scheduler.StartRun" in fired_transitions(analyzer)
