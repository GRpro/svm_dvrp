"""Scheduler / batch-join / vehicle-finish properties on full-net SSA worlds."""

from __future__ import annotations

from test.ssa.harness import (
    ACTIVE_EXECUTE_PLACES,
    analyze,
    fired_transitions,
    successor_markings,
    tokens,
)
from test.ssa.invariants import (
    assert_exclusive_execute_places,
    assert_no_duplicate_vehicle_ids,
    sweep_quiet_invariants,
)
from test.ssa.worlds import interleaved_smoke_world, quiet_hv_world, quiet_two_vehicle_join_world


def test_h1_startrun_deposits_one_horizon_end_token():
    """Horizon kickoff timestamp.

    World: quiet control-flow (1 vehicle, 1 client, dynamic off), post-init
    with ``RunStart`` still present. Library SSA runs StartRun through deadlock.

    Verifies on every ``scheduler.StartRun`` successor:
    - exactly one ``HorizonEndToken`` exists
    - its timestamp is ``global_clock + horizon_seconds`` (the sim end, not a
      relative delay stamped twice)

    Fails if StartRun drops the token, drops several, or stamps the wrong time.
    """
    cpn, marking, context = quiet_hv_world()
    horizon = context.env["horizon_seconds"]
    analyzer = analyze(cpn, marking, context)
    successors = list(successor_markings(analyzer, "scheduler.StartRun"))
    assert successors
    for _node_id, mk in successors:
        ends = mk.get_multiset("scheduler.HorizonEndToken").tokens
        assert len(ends) == 1
        assert ends[0].timestamp == mk.global_clock + horizon


def test_h2_h3_h4_h6_v_quiet_world_ssa():
    """Quiet control-flow on the full net.

    World: same quiet post-init marking, then the library reachability graph of
    the unmodified topology (dynamic subnet present but idle) through deadlock.

    Verifies on every reachable marking / fired edge:
    - ``CompleteHorizon`` is reachable (edge fired, or ``HorizonCompleted``
      token appears)
    - ``main.Measure`` and ``dynamic_algorithm.Accept`` never fire when dynamic
      is off
    - ``WriteInput`` is enabled only while ``BatchTrainEnabled`` still holds
      the one-shot fuse
    - ``CurrentRoutes`` never lists the same vehicle id twice
    - no vehicle sits on two of Driving / Waiting / Serving / Unloading / Depot
      at once
    - if a vehicle finishes (``FinishedRoutes``), active execute places are empty

    Fails if the scheduler cannot end, dynamic accept leaks in with dynamic off,
    batch write can re-fire without the fuse, or a vehicle is duplicated / left
    mid-route after join-complete.
    """
    cpn, marking, context = quiet_hv_world()
    analyzer = analyze(cpn, marking, context)
    sweep_quiet_invariants(analyzer)
    fired = fired_transitions(analyzer)
    for node_id, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        enabled = analyzer.marking_to_enabled_transitions[node_id]
        if "batch_algorithm.WriteInput" in enabled:
            assert tokens(mk, "main.BatchTrainEnabled")
    assert "batch_algorithm.WriteInput" in fired or not tokens(marking, "main.BatchTrainEnabled")
    if "execute_route.RoutesFinished" in fired or "execute_route.FinishVehicleRoute" in fired:
        for _, node in analyzer.RG.nodes(data=True):
            mk = node["marking"]
            if tokens(mk, "execute_route.FinishedRoutes"):
                for place in ACTIVE_EXECUTE_PLACES:
                    assert tokens(mk, place) == []


def test_h5_interleaved_disable_clears_dynamic_enabled():
    """Horizon Disable turns dynamic requests off.

    World: interleaved smoke (tiny full net, ``dynamic_enabled=True``, no
    in-flight request), library RG from the post-init marking through deadlock.

    Verifies:
    - ``scheduler.Disable`` occurs on some path
    - some reachable marking has empty ``main.DynamicRequestEnabled``

    Fails if Disable is unreachable or the enable token is never consumed, so
    Accept could keep running after the horizon fuse.
    """
    cpn, marking, context = interleaved_smoke_world()
    analyzer = analyze(cpn, marking, context)
    fired = fired_transitions(analyzer)
    assert "scheduler.Disable" in fired
    assert any(
        tokens(node["marking"], "main.DynamicRequestEnabled") == []
        for _, node in analyzer.RG.nodes(data=True)
    )


def test_two_vehicle_batch_join_ssa():
    """Two-vehicle batch join on a quiet StartRun world.

    World: 2 vehicles / 2 clients, dynamic off, zero client demand, post-init
    with ``RunStart`` present. Library SSA runs StartRun through deadlock.

    Verifies:
    - ``StartRun``, ``WriteInput``, ``FinishVehicleRoute``, and ``RoutesFinished``
      all fire
    - some marking has ``FinishedRoutes`` and empty ``BatchVehicleIds``
    - no duplicate vehicle ids in ``CurrentRoutes``
    - no vehicle sits on two exclusive execute places at once

    Fails if only one vehicle leaves the join list, RoutesFinished never
    enables, or ids collide on execute places / CurrentRoutes.
    """
    cpn, marking, context = quiet_two_vehicle_join_world()
    analyzer = analyze(cpn, marking, context)
    fired = fired_transitions(analyzer)
    assert "scheduler.StartRun" in fired
    assert "batch_algorithm.WriteInput" in fired
    assert "execute_route.FinishVehicleRoute" in fired
    assert "execute_route.RoutesFinished" in fired
    saw_join = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        assert_exclusive_execute_places(mk)
        assert_no_duplicate_vehicle_ids(mk)
        if tokens(mk, "execute_route.FinishedRoutes"):
            saw_join = True
            assert tokens(mk, "main.BatchVehicleIds") in ([], [[]])
    assert saw_join
