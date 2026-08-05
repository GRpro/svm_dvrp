"""Invariant sweeps over a library-built reachability graph."""

from __future__ import annotations

from cpnpy.analysis.analyzer import StateSpaceAnalyzer
from swmdcvrptw.cpn_tokens import vehicle_route_product_parts
from test.ssa.harness import EXCLUSIVE_EXECUTE_PLACES, fired_transitions, tokens


def vehicle_ids_on(marking, place: str) -> set[str]:
    ids = set()
    if place not in marking._marking:
        return ids
    for tok in marking.get_multiset(place).tokens:
        vs, _, _ = vehicle_route_product_parts(tok.value)
        ids.add(vs["id"])
    return ids


def assert_exclusive_execute_places(marking) -> None:
    """A vehicle id appears on at most one exclusive execute_route place."""
    seen: dict[str, str] = {}
    for place in EXCLUSIVE_EXECUTE_PLACES:
        for vid in vehicle_ids_on(marking, place):
            assert vid not in seen, (vid, seen[vid], place)
            seen[vid] = place


def assert_no_duplicate_vehicle_ids(marking) -> None:
    """CurrentRoutes list tokens do not contain two entries for one vehicle."""
    if "main.CurrentRoutes" not in marking._marking:
        return
    for group in tokens(marking, "main.CurrentRoutes"):
        ids = [vehicle_route_product_parts(r)[0]["id"] for r in group]
        assert len(ids) == len(set(ids)), ids


def assert_cap_bounds(marking, cap_max: int) -> None:
    """Vehicle ``cap`` stays in ``[0, vehicle_cap_max]`` on execute/route tokens."""
    places = (
        "execute_route.Driving",
        "execute_route.Waiting",
        "execute_route.Serving",
        "execute_route.Unloading",
        "execute_route.Depot",
    )
    for place in places:
        if place not in marking._marking:
            continue
        for tok in marking.get_multiset(place).tokens:
            vs, _, _ = vehicle_route_product_parts(tok.value)
            assert 0 <= vs["cap"] <= cap_max, (place, vs)
    if "main.CurrentRoutes" not in marking._marking:
        return
    for group in tokens(marking, "main.CurrentRoutes"):
        for r in group:
            vs, _, _ = vehicle_route_product_parts(r)
            assert 0 <= vs["cap"] <= cap_max, vs


def assert_freeze_drive_invariant(marking, enabled: list[str]) -> None:
    """While Pending holds the snapshot, CurrentRoutes is empty and Drive is off."""
    pending = tokens(marking, "dynamic_algorithm.PendingCurrentRoutes")
    current = tokens(marking, "main.CurrentRoutes")
    if pending:
        assert current == [] or current == [[]], current
        assert "execute_route.Drive" not in enabled


def sweep_quiet_invariants(analyzer: StateSpaceAnalyzer) -> None:
    """Quiet-world RG: CompleteHorizon reachable; Measure/Accept never fire."""
    fired = fired_transitions(analyzer)
    assert "scheduler.CompleteHorizon" in fired or any(
        tokens(node["marking"], "scheduler.HorizonCompleted")
        for _, node in analyzer.RG.nodes(data=True)
        if "scheduler.HorizonCompleted" in node["marking"]._marking
    )
    assert "main.Measure" not in fired
    assert "dynamic_algorithm.Accept" not in fired
    dead = set(analyzer.list_dead_transitions())
    assert "main.Measure" in dead or "main.Measure" not in fired
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        assert_exclusive_execute_places(mk)
        assert_no_duplicate_vehicle_ids(mk)


def sweep_drive_invariants(analyzer: StateSpaceAnalyzer, cap_max: int) -> None:
    """Capacity bounds and exclusive execute places over every drive-world marking."""
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        assert_exclusive_execute_places(mk)
        assert_cap_bounds(mk, cap_max)


def sweep_freeze_invariants(analyzer: StateSpaceAnalyzer, *, exclusive: bool = True) -> None:
    """Freeze sweep; ``exclusive=False`` when a world seeds two execute places."""
    for node_id, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        enabled = analyzer.marking_to_enabled_transitions[node_id]
        assert_freeze_drive_invariant(mk, enabled)
        if exclusive:
            assert_exclusive_execute_places(mk)
        assert_no_duplicate_vehicle_ids(mk)
