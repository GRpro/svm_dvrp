"""Drive lifecycle corners and invariants on full-net SSA worlds."""

from __future__ import annotations

from swmdcvrptw.cpn_tokens import current_routes_find, vehicle_route_product_parts
from swmdcvrptw.mtdvrptw import NetConfig
from test.ssa.harness import analyze, enabled_names, fired_transitions, ready_tokens, tokens
from test.ssa.invariants import sweep_drive_invariants
from test.ssa.worlds import drive_corners_world, drive_missing_hop_world, drive_park_world

SERVICE_SECONDS = NetConfig.__dataclass_fields__["service_seconds"].default


def test_dr1_dr2_dr5_dr6_drive_corners_ssa():
    """Overflow serve, wait timing, capacity bounds, and exclusive places.

    World: vehicle mid-hop at ``c1`` with remaining cap 80 and client cap 200,
    map edge to unload. Full topology SSA from that seeded marking.

    Verifies:
    - some reachable CurrentRoutes list inserts ``unload`` as the next stop
      after overflow Serve
    - Serve fires; either ``WaitAtClient`` fires or Serving is not ready
      before ``leave_at``
    - every vehicle-route token on execute places / CurrentRoutes has
      ``0 <= cap <= vehicle_cap_max``
    - no vehicle sits on two exclusive execute places at once

    Fails if overflow skips unload, service can start early, capacity goes
    negative / above max, or the same vehicle is Driving and Serving together.
    """
    cpn, marking, context = drive_corners_world()
    cap_max = context.env["vehicle_cap_max"]
    analyzer = analyze(cpn, marking, context)
    sweep_drive_invariants(analyzer, cap_max)
    fired = fired_transitions(analyzer)
    assert "execute_route.Serve" in fired
    saw_unload_insert = False
    saw_wait_not_early = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        groups = tokens(mk, "main.CurrentRoutes")
        if not groups:
            continue
        updated = current_routes_find(groups[0], "v1")
        if updated is None:
            continue
        _vs, locs, _ = vehicle_route_product_parts(updated)
        if locs and locs[0]["id"] == "unload":
            saw_unload_insert = True
        if tokens(mk, "execute_route.Serving") and mk.global_clock < 100:
            assert not ready_tokens(mk, "execute_route.Serving") or mk.global_clock + SERVICE_SECONDS >= 100
            saw_wait_not_early = True
    assert saw_unload_insert
    assert "execute_route.WaitAtClient" in fired or saw_wait_not_early


def test_dr3_park_frees_vehicle_in_ssa():
    """Park at depot completes the batch join.

    World: vehicle at depot, empty remaining stops, full trunk, listed in
    ``BatchVehicleIds``. Full topology SSA.

    Verifies:
    - ``Park``, ``FinishVehicleRoute``, and ``RoutesFinished`` all fire
    - some marking has ``FinishedRoutes`` and empty ``BatchVehicleIds``
    - cap bounds and exclusive execute places hold on every RG node

    Fails if Park does not free the vehicle, Finish drops the join token
    instead of depositing ``[[]]``, or RoutesFinished never enables.
    """
    cpn, marking, context = drive_park_world()
    analyzer = analyze(cpn, marking, context)
    sweep_drive_invariants(analyzer, context.env["vehicle_cap_max"])
    fired = fired_transitions(analyzer)
    assert "execute_route.Park" in fired
    assert "execute_route.FinishVehicleRoute" in fired
    assert "execute_route.RoutesFinished" in fired
    saw_finished = False
    for _, node in analyzer.RG.nodes(data=True):
        mk = node["marking"]
        if tokens(mk, "execute_route.FinishedRoutes"):
            saw_finished = True
            assert tokens(mk, "main.BatchVehicleIds") in ([], [[]])
    assert saw_finished


def test_dr4_ae5_missing_map_edge_disables_drive():
    """Drive cannot start without a map hop.

    World: vehicle Waiting at depot with next stop ``c1``, Map is an empty
    edge list. Full topology SSA.

    Verifies:
    - ``execute_route.Drive`` never fires
    - Drive is not enabled in any RG marking (and not on the seed marking)
    - cap / exclusive-place invariants still hold

    Fails if Drive is enabled without a matching ``from→to`` edge (crash or
    silent hop).
    """
    cpn, marking, context = drive_missing_hop_world()
    analyzer = analyze(cpn, marking, context)
    sweep_drive_invariants(analyzer, context.env["vehicle_cap_max"])
    assert "execute_route.Drive" not in fired_transitions(analyzer)
    for node_id, node in analyzer.RG.nodes(data=True):
        assert "execute_route.Drive" not in analyzer.marking_to_enabled_transitions[node_id]
    assert "execute_route.Drive" not in enabled_names(cpn, marking, context)
