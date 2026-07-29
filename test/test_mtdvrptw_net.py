import importlib
import sys
from pathlib import Path

import pytest

from cpnpy.visualization.streamlit import (
    raise_if_invalid_net,
    validate_net_for_simulation,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_global_module():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("sim_user")
    finally:
        sys.path.pop(0)


def test_build_net_passes_validation():
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, marking, _context = build_net(global_mod)

    errors = validate_net_for_simulation(cpn, marking)
    assert errors == [], f"Net validation errors: {errors}"
    raise_if_invalid_net(cpn, marking)


def test_initial_marking_places_exist_in_net():
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, marking, _context = build_net(global_mod)

    cpn_place_names = {p.name for p in cpn.places}
    for place_name in marking._marking:
        assert place_name in cpn_place_names, f"Marking place {place_name!r} not in CPN"


@pytest.mark.parametrize(
    ("transition_name", "binding", "expected"),
    [
        (
            "execute_route.RoutesFinished",
            {"mm_batch": {"v_ids": []}},
            True,
        ),
        (
            "execute_route.RoutesFinished",
            {"mm_batch": {"v_ids": [1]}},
            False,
        ),
        (
            "main.Metric",
            {"cr": {"c_id": 1, "r_time": 10}, "m_sensor": []},
            True,
        ),
        (
            "dynamic_algorithm.Accept",
            {"cr": {"c_id": 1, "r_time": 10}, "i": None, "m_handled": []},
            False,
        ),
    ],
)
def test_multiline_guards_evaluate_without_syntax_error(transition_name, binding, expected):
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    transition = cpn.get_transition_by_name(transition_name)
    assert transition is not None
    assert context.evaluate_guard(transition.guard_expr, binding) is expected


def test_dynamic_client_request_token_matches_colorset():
    global_mod = _load_global_module()
    from swmdcvrptw.cpn_tokens import dynamic_client_request_product_token
    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    place = next(p for p in cpn.places if p.name == "dynamic_algorithm.InProgress")
    cr = {"c_id": "c7", "r_time": 1780726596.459145, "overflow": True}
    token = dynamic_client_request_product_token(cr, 1)
    assert place.colorset.is_member(token)

    namespace = {**context.env, "cr": cr}
    out_vals = eval('[{"_$1": cr, "_$2": 1}]', namespace, namespace)
    assert place.colorset.is_member(out_vals[0])


def test_dynamic_algorithm_disabled_via_setup_flag():
    import setup

    assert setup.DYNAMIC_ALGORITHM_ENABLED is False
    global_mod = _load_global_module()
    assert global_mod.dynamic_enabled is False

    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    assert context.env["dynamic_enabled"] is False

    measure = cpn.get_transition_by_name("main.Measure")
    accept = cpn.get_transition_by_name("dynamic_algorithm.Accept")
    binding = {
        "c_sts": [],
        "c": "c1",
        "cr": {"c_id": "c1", "r_time": 10, "overflow": False},
        "i": 1,
        "m_handled": [],
    }
    assert context.evaluate_guard(measure.guard_expr, binding) is False
    assert context.evaluate_guard(accept.guard_expr, binding) is False


def test_main_metric_guard_with_populated_sensor():
    """Regression: genexpr guards must see cr after m_sensor grows."""
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    transition = cpn.get_transition_by_name("main.Metric")
    binding = {
        "cr": {"c_id": 1, "r_time": 10, "overflow": False},
        "m_sensor": [{"c_id": 99, "r_time": 0, "overflow": False}],
    }
    assert context.evaluate_guard(transition.guard_expr, binding) is True


def test_build_net_has_no_env_metric_collectors():
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    _cpn, marking, context = build_net(global_mod)
    for key in (
        "metric_drive_route",
        "metric_client_state",
        "metric_vehicle_state",
        "handled_dynamic_client_requests",
        "_sim_time",
    ):
        assert key not in context.env
    drive = marking.get_multiset("metrics.DriveRoute").tokens
    assert len(drive) == 1
    assert drive[0].value == []


def test_start_route_guard_accepts_dict_vehicle_route_token():
    """Regression: WriteInput emits product-record routes; StartRoute must not use tuple indexing."""
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    transition = cpn.get_transition_by_name("execute_route.StartRoute")
    route = {
        "_$1": {"id": "v1", "cap": 100, "dist_trvl": 0, "loc": {"id": "depot", "leave_at": 0}},
        "_$2": [{"id": "c1", "leave_at": 100}],
        "_$3": 1,
    }
    binding = {"v_id": "v1", "r": route, "vrs": [], "rts": {}}
    assert context.evaluate_guard(transition.guard_expr, binding) is True


def test_write_input_guard_rejects_empty_client_or_vehicle_lists():
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net

    cpn, _marking, context = build_net(global_mod)
    transition = cpn.get_transition_by_name("batch_algorithm.WriteInput")
    assert context.evaluate_guard(transition.guard_expr, {"cs": [], "v_ids": ["v1"], "i": 1}) is False
    assert context.evaluate_guard(transition.guard_expr, {"cs": ["c1"], "v_ids": [], "i": 1}) is False
    assert context.evaluate_guard(transition.guard_expr, {"cs": ["c1"], "v_ids": ["v1"], "i": 1}) is True
