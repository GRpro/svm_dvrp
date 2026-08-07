"""Dynamic freeze / ignore / in-flight / stale-apply on full-net SSA worlds."""

from __future__ import annotations

from swmdcvrptw.cpn_tokens import vehicle_route_product_parts
from test.ssa.harness import analyze, fired_transitions, successor_markings, tokens
from test.ssa.invariants import sweep_freeze_invariants
from test.ssa.worlds import (
    dynamic_ignore_world,
    dynamic_inflight_world,
    dynamic_race_world,
    dynamic_stale_world,
)


def test_d1_ae2_freeze_and_restore_in_ssa():
    """Updates path freezes CurrentRoutes until Apply.

    World: seeded freeze-ready marking (InProgress request + CurrentRoutes +
    stub ``handle`` that returns a route-update group). Full topology SSA.

    Verifies:
    - ``DynamicRequestHandle`` and ``ApplyRouteUpdate`` both appear in the RG
    - some marking has ``PendingCurrentRoutes`` occupied (freeze)
    - some marking has ``CurrentRoutes`` restored and Pending empty (apply)
    - on every marking: if Pending is occupied, CurrentRoutes is empty and
      ``execute_route.Drive`` is not enabled
    - no duplicate vehicle ids in CurrentRoutes

    Fails if Handle leaves CurrentRoutes live during apply, Apply never
    restores, or a new Drive can start on a stale unfrozen list.
    """
    cpn, marking, context = dynamic_race_world()
    analyzer = analyze(cpn, marking, context)
    sweep_freeze_invariants(analyzer)
    fired = fired_transitions(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired
    assert "dynamic_algorithm.ApplyRouteUpdate" in fired
    saw_freeze = False
    saw_restore = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        pending = tokens(mk, "dynamic_algorithm.PendingCurrentRoutes")
        current = tokens(mk, "main.CurrentRoutes")
        if pending:
            saw_freeze = True
        if current and not pending:
            saw_restore = True
    assert saw_freeze
    assert saw_restore


def test_d1_ignore_never_occupies_pending():
    """No-update Handle restores CurrentRoutes immediately.

    World: same full net, stub ``handle`` returns ``None`` (ignore / unable).

    Verifies:
    - Handle still fires
    - ``PendingCurrentRoutes`` is empty in every reachable marking
    - freeze invariant still holds (no Drive-without-CurrentRoutes leak)

    Fails if the ignore path mistakenly moves the list onto Pending, or drops
    CurrentRoutes without restoring it.
    """
    cpn, marking, context = dynamic_ignore_world()
    analyzer = analyze(cpn, marking, context)
    sweep_freeze_invariants(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired_transitions(analyzer)
    for _, node in analyzer.RG.nodes(data=True):
        assert tokens(node["marking"], "dynamic_algorithm.PendingCurrentRoutes") == []


def test_d1_inflight_wait_progresses_drive_blocked_while_frozen():
    """In-flight timed execute may finish; new Drive cannot start.

    World: Serving + Waiting tokens already on the vehicle, then Handle freezes
    CurrentRoutes. Exclusive-place check is off because this world seeds two
    execute places on purpose.

    Verifies:
    - Handle fires (freeze begins)
    - ``WaitAtClient`` can still fire, or Waiting remains reachable
    - while Pending is occupied, ``Drive`` is never enabled

    Fails if freeze also deadlocks in-flight service, or if Drive can bind
    without the CurrentRoutes list token.
    """
    cpn, marking, context = dynamic_inflight_world()
    analyzer = analyze(cpn, marking, context)
    sweep_freeze_invariants(analyzer, exclusive=False)
    fired = fired_transitions(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired
    assert "execute_route.WaitAtClient" in fired or any(
        tokens(node["marking"], "execute_route.Waiting")
        for _, node in analyzer.RG.nodes(data=True)
    )
    for node_id, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        if tokens(mk, "dynamic_algorithm.PendingCurrentRoutes"):
            assert "execute_route.Drive" not in analyzer.marking_to_enabled_transitions[node_id]


def test_d2_ae3_stale_version_retries_and_leaves_routes_unchanged():
    """Stale expected version retries without clobbering routes.

    World: seeded Apply-ready marking (Pending snapshot versions bumped to 2
    while the update group still expects version 1). SSA from that marking.

    Verifies:
    - ``ApplyRouteUpdate`` fires
    - some successor has CurrentRoutes equal to the bumped snapshot *and*
      a retry token back on ``InProgress``
    - ApplyRejects carries ``version_mismatch``
    - freeze invariant holds across the RG

    Fails if Apply writes the stale update anyway, drops the retry, or unfreezes
    onto a corrupted route list.
    """
    cpn, marking, context, bumped = dynamic_stale_world()
    before = [vehicle_route_product_parts(r) for r in bumped]
    analyzer = analyze(cpn, marking, context)
    sweep_freeze_invariants(analyzer)
    assert "dynamic_algorithm.ApplyRouteUpdate" in fired_transitions(analyzer)
    saw_retry = False
    saw_reason = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        current = tokens(mk, "main.CurrentRoutes")
        if not current:
            continue
        after = [vehicle_route_product_parts(r) for r in current[0]]
        if after == before and tokens(mk, "dynamic_algorithm.InProgress"):
            saw_retry = True
        rejects = tokens(mk, "dynamic_algorithm.ApplyRejects")
        if any(r.get("reason") == "version_mismatch" for r in rejects):
            saw_reason = True
    assert saw_retry
    assert saw_reason


def test_dynamic_handle_delay_gates_apply_enablement():
    """Handle delay — Apply is not enabled until ``dynamic_handle_delay`` elapses.

    World: freeze-ready marking with ``dynamic_handle_delay=3``. Library SSA
    runs the net to completion; no scripted Handle fire.

    Verifies:
    - the Handle transition delay on the net equals the NetConfig value
    - immediately after each Handle firing, Apply is not enabled
    - ``ApplyRouteUpdate`` still occurs later (after the timed rug token is ready)

    Fails if delay is ignored (Apply ready at once) or never becomes ready.
    """
    cpn, marking, context = dynamic_race_world(handle_delay=3)
    assert cpn.get_transition_by_name("dynamic_algorithm.DynamicRequestHandle").transition_delay == 3
    analyzer = analyze(cpn, marking, context)
    successors = list(successor_markings(analyzer, "dynamic_algorithm.DynamicRequestHandle"))
    assert successors
    for node_id, _mk in successors:
        assert "dynamic_algorithm.ApplyRouteUpdate" not in analyzer.marking_to_enabled_transitions[node_id]
    assert "dynamic_algorithm.ApplyRouteUpdate" in fired_transitions(analyzer)
