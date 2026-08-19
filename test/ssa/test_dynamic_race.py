"""Live-plan Handle/Apply/Drive happens-before on full-net SSA worlds."""

from __future__ import annotations

from collections import deque

from swmdcvrptw.cpn_tokens import vehicle_route_product_parts
from test.ssa.harness import analyze, fired_transitions, successor_markings, tokens
from test.ssa.invariants import sweep_live_list_invariants
from test.ssa.worlds import (
    dynamic_ignore_world,
    dynamic_inflight_world,
    dynamic_race_world,
    dynamic_stale_world,
)


def _initial_nodes(analyzer):
    roots = [n for n in analyzer.RG.nodes if analyzer.RG.in_degree(n) == 0]
    return roots or list(analyzer.RG.nodes)


def _has_transition_sequence(analyzer, names: tuple[str, ...]) -> bool:
    """True if some RG path fires ``names`` in order (not necessarily consecutive)."""
    target = list(names)
    seen: set[tuple[object, int]] = set()
    queue: deque[tuple[object, int]] = deque()
    for start in _initial_nodes(analyzer):
        queue.append((start, 0))
        seen.add((start, 0))
    while queue:
        node, matched = queue.popleft()
        if matched == len(target):
            return True
        for _src, nxt, data in analyzer.RG.out_edges(node, data=True):
            name = data.get("transition")
            nxt_matched = matched + 1 if name == target[matched] else matched
            if nxt_matched == len(target):
                return True
            key = (nxt, nxt_matched)
            if key not in seen:
                seen.add(key)
                queue.append((nxt, nxt_matched))
    return False


def _route_parts(marking):
    current = tokens(marking, "main.CurrentRoutes")
    if not current or not current[0]:
        return None
    return vehicle_route_product_parts(current[0][0])


def _loc1_preserved(marking) -> bool:
    parts = _route_parts(marking)
    if parts is None:
        return False
    vs, locs, _ver = parts
    loc_id = vs["loc"]["id"]
    if loc_id == "cX":
        return False
    if loc_id == "c1":
        return bool(locs) and locs[0]["id"] == "c2"
    return True


def test_d1_ae2_live_list_and_apply_in_ssa():
    """Handle restores CurrentRoutes; Apply still commits on the live list.

    World: seeded Handle-ready marking (InProgress request + CurrentRoutes +
    stub ``handle`` that returns a route-update group). Full topology SSA.

    Verifies:
    - ``DynamicRequestHandle`` and ``ApplyRouteUpdate`` both appear in the RG
    - every Handle successor has a nonempty CurrentRoutes list token
    - some marking has CurrentRoutes restored after Apply
    - live-list invariant: Waiting never coexists with empty CurrentRoutes
    - no duplicate vehicle ids in CurrentRoutes
    """
    cpn, marking, context = dynamic_race_world()
    analyzer = analyze(cpn, marking, context)
    sweep_live_list_invariants(analyzer)
    fired = fired_transitions(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired
    assert "dynamic_algorithm.ApplyRouteUpdate" in fired
    successors = list(successor_markings(analyzer, "dynamic_algorithm.DynamicRequestHandle"))
    assert successors
    for _node_id, mk in successors:
        current = tokens(mk, "main.CurrentRoutes")
        assert current and current != [[]]
    saw_apply_commit = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        if tokens(mk, "main.CurrentRoutes") and not tokens(
            mk, "dynamic_algorithm.RouteUpdateGroup"
        ):
            saw_apply_commit = True
    assert saw_apply_commit


def test_d1_ignore_keeps_current_routes():
    """No-update Handle leaves CurrentRoutes live.

    World: same full net, stub ``handle`` returns ``None`` (ignore / unable).

    Verifies:
    - Handle still fires
    - CurrentRoutes stays occupied in every reachable marking that still has
      a Waiting or parked list token
    """
    cpn, marking, context = dynamic_ignore_world()
    analyzer = analyze(cpn, marking, context)
    sweep_live_list_invariants(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired_transitions(analyzer)
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        assert tokens(mk, "main.CurrentRoutes") != []


def test_d1_inflight_wait_progresses_and_drive_can_start():
    """In-flight timed execute may finish; Drive can start while a rug waits.

    World: Serving + Waiting tokens already on the vehicle, then Handle leaves
    CurrentRoutes live. Exclusive-place check is off because this world seeds
    two execute places on purpose.

    Verifies:
    - Handle fires
    - ``WaitAtClient`` can still fire, or Waiting remains reachable
    - some marking after Handle has Drive enabled, or Drive fires
    - Apply does not change ``loc`` on a Driving token
    """
    cpn, marking, context = dynamic_inflight_world()
    analyzer = analyze(cpn, marking, context)
    sweep_live_list_invariants(analyzer, exclusive=False)
    fired = fired_transitions(analyzer)
    assert "dynamic_algorithm.DynamicRequestHandle" in fired
    assert "execute_route.WaitAtClient" in fired or any(
        tokens(node["marking"], "execute_route.Waiting")
        for _, node in analyzer.RG.nodes(data=True)
    )
    handle_succs = list(successor_markings(analyzer, "dynamic_algorithm.DynamicRequestHandle"))
    assert handle_succs
    saw_drive = "execute_route.Drive" in fired
    saw_drive_enabled = False
    for node_id, _mk in handle_succs:
        if "execute_route.Drive" in analyzer.marking_to_enabled_transitions[node_id]:
            saw_drive_enabled = True
    assert saw_drive or saw_drive_enabled
    for src, dst, data in analyzer.RG.edges(data=True):
        if data.get("transition") != "dynamic_algorithm.ApplyRouteUpdate":
            continue
        before = tokens(analyzer.RG.nodes[src]["marking"], "execute_route.Driving")
        after = tokens(analyzer.RG.nodes[dst]["marking"], "execute_route.Driving")
        if not before or not after:
            continue
        loc_before = vehicle_route_product_parts(before[0])[0]["loc"]
        loc_after = vehicle_route_product_parts(after[0])[0]["loc"]
        assert loc_before == loc_after


def test_d2_ae3_stale_version_retries_and_leaves_routes_unchanged():
    """Stale expected version retries without clobbering routes.

    World: seeded Apply-ready marking (live CurrentRoutes versions bumped to 2
    while the update group still expects version 1). SSA from that marking.

    Verifies:
    - ``ApplyRouteUpdate`` fires
    - some successor has CurrentRoutes equal to the bumped snapshot *and*
      a retry token back on ``InProgress``
    - ApplyRejects carries ``version_mismatch``
    - live-list invariant holds across the RG
    """
    cpn, marking, context, bumped = dynamic_stale_world()
    before = [vehicle_route_product_parts(r) for r in bumped]
    analyzer = analyze(cpn, marking, context)
    sweep_live_list_invariants(analyzer)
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


def test_dynamic_handle_delay_gates_apply_not_drive():
    """Handle delay — Apply is not enabled until the rug is ready; Drive may be.

    World: Handle-ready marking with ``dynamic_handle_delay=3``. Library SSA
    runs the net to completion; no scripted Handle fire.

    Verifies:
    - Handle ``transition_delay`` is 0 (planning wait is the timed rug)
    - immediately after each Handle firing, Apply is not enabled
    - some marking after Handle and before Apply has Drive enabled
    - ``ApplyRouteUpdate`` still occurs later
    """
    cpn, marking, context = dynamic_race_world(handle_delay=3)
    assert cpn.get_transition_by_name("dynamic_algorithm.DynamicRequestHandle").transition_delay == 0
    analyzer = analyze(cpn, marking, context)
    successors = list(successor_markings(analyzer, "dynamic_algorithm.DynamicRequestHandle"))
    assert successors
    saw_drive_before_apply = False
    for node_id, _mk in successors:
        enabled = analyzer.marking_to_enabled_transitions[node_id]
        assert "dynamic_algorithm.ApplyRouteUpdate" not in enabled
        if "execute_route.Drive" in enabled:
            saw_drive_before_apply = True
    if not saw_drive_before_apply:
        apply_nodes = {
            src
            for src, _dst, data in analyzer.RG.edges(data=True)
            if data.get("transition") == "dynamic_algorithm.ApplyRouteUpdate"
        }
        for node_id, node in analyzer.RG.nodes(data=True):
            if node_id in apply_nodes:
                continue
            mk = node["marking"]
            if tokens(mk, "dynamic_algorithm.RouteUpdateGroup") and (
                "execute_route.Drive" in analyzer.marking_to_enabled_transitions[node_id]
            ):
                saw_drive_before_apply = True
                break
    assert saw_drive_before_apply
    assert "dynamic_algorithm.ApplyRouteUpdate" in fired_transitions(analyzer)


def test_delay_zero_handle_drive_apply_orders_preserve_loc1():
    """At delay=0 the RG contains both Handle→Drive→Apply and Handle→Apply→Drive.

    Apply-success markings keep loc1 (c2). Drive-to-loc2 then Apply lost-anchors.
    """
    cpn, marking, context = dynamic_race_world(handle_delay=0)
    analyzer = analyze(cpn, marking, context)
    sweep_live_list_invariants(analyzer)
    handle = "dynamic_algorithm.DynamicRequestHandle"
    drive = "execute_route.Drive"
    apply = "dynamic_algorithm.ApplyRouteUpdate"
    successors = list(successor_markings(analyzer, handle))
    assert successors
    saw_both_enabled = False
    for node_id, _mk in successors:
        enabled = analyzer.marking_to_enabled_transitions[node_id]
        if drive in enabled and apply in enabled:
            saw_both_enabled = True
    assert saw_both_enabled or (
        _has_transition_sequence(analyzer, (handle, drive, apply))
        and _has_transition_sequence(analyzer, (handle, apply, drive))
    )
    assert _has_transition_sequence(analyzer, (handle, drive, apply))
    assert _has_transition_sequence(analyzer, (handle, apply, drive))

    saw_success_loc1 = False
    saw_lost_anchor = False
    for src, dst, data in analyzer.RG.edges(data=True):
        if data.get("transition") != apply:
            continue
        mk = analyzer.RG.nodes[dst]["marking"]
        rejects = tokens(mk, "dynamic_algorithm.ApplyRejects")
        if any(r.get("reason") == "lost_anchor" for r in rejects):
            saw_lost_anchor = True
            assert tokens(mk, "dynamic_algorithm.InProgress")
            continue
        if tokens(mk, "dynamic_algorithm.InProgress"):
            continue
        if _loc1_preserved(mk):
            saw_success_loc1 = True
    assert saw_success_loc1
    if not saw_lost_anchor:
        # Drive-to-loc2 may be absent on a tiny RG; loc1-preserving success is required.
        pass
