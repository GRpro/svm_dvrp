"""Tests for the composable execute_route + dynamic_algorithm subnet."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

from cpnpy.visualization.streamlit.helpers import validate_net_for_simulation

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _load_user():
    return importlib.import_module("swmdcvrptw.sim_user")


def test_full_build_net_keeps_metric_sc_and_drop():
    from swmdcvrptw.mtdvrptw import NetConfig, build_net

    cpn, marking, _ctx = build_net(_load_user(), NetConfig.from_defaults())
    places = {p.name for p in cpn.places}
    trans = {t.name for t in cpn.transitions}
    assert "execute_route.Metric_SC" in places
    assert "execute_route.DropServedClient" in trans
    assert "execute_route.FinishVehicleRoute" in trans
    assert "execute_route.RoutesFinished" in trans
    assert "execute_route.FinishedRoutes" in places
    assert "main.BatchVehicleIds" in places
    assert "main.DynamicRequestEnabled" in places
    assert "execute_route.Drive" in trans
    assert "dynamic_algorithm.Accept" in trans
    for name in (
        "execute_route.Driving",
        "execute_route.Waiting",
        "execute_route.Serving",
        "execute_route.Unloading",
        "execute_route.Depot",
    ):
        assert name in places
    serve_to_sc = [
        a
        for a in cpn.arcs
        if getattr(a.source, "name", None) == "execute_route.Serve"
        and getattr(a.target, "name", None) == "execute_route.Metric_SC"
    ]
    assert serve_to_sc, "Serve → Metric_SC arc must remain on full net"
    assert validate_net_for_simulation(cpn, marking) == []


def test_main_net_dynamic_guards_use_helpers():
    from swmdcvrptw.execute_dynamic_subnet import (
        is_attempt_allowed,
        not_handled_before,
    )
    from swmdcvrptw.mtdvrptw import NetConfig, build_net

    cpn, _marking, context = build_net(_load_user(), NetConfig.from_defaults(dynamic_enabled=True))
    assert context.env["not_handled_before"] is not_handled_before
    assert context.env["is_attempt_allowed"] is is_attempt_allowed

    by_name = {t.name: t for t in cpn.transitions}
    assert by_name["dynamic_algorithm.Accept"].guard_expr == (
        "dynamic_enabled and not_handled_before(cr, m_handled)"
    )
    assert by_name["dynamic_algorithm.DynamicRequestHandle"].guard_expr == (
        "len(vrs) > 0 and is_attempt_allowed(dcr, dynamic_max_attempts)"
    )
    assert by_name["dynamic_algorithm.Skip"].guard_expr == (
        "not is_attempt_allowed(dcr, dynamic_max_attempts)"
    )

    cr = {"c_id": "c1", "r_time": 10, "overflow": False}
    assert context.evaluate_guard(
        by_name["dynamic_algorithm.Accept"].guard_expr,
        {"cr": cr, "i": 1, "m_handled": []},
    ) is True
    assert context.evaluate_guard(
        by_name["dynamic_algorithm.Accept"].guard_expr,
        {"cr": cr, "i": 1, "m_handled": [cr]},
    ) is False
    dcr = {"_$1": cr, "_$2": 1}
    assert context.evaluate_guard(
        by_name["dynamic_algorithm.DynamicRequestHandle"].guard_expr,
        {"dcr": dcr, "vrs": [{}], "rts": {}},
    ) is True
    assert context.evaluate_guard(
        by_name["dynamic_algorithm.Skip"].guard_expr,
        {"dcr": {"_$1": cr, "_$2": 99}},
    ) is True
