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
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


def _build_net(user_mod):
    from swmdcvrptw.mtdvrptw import build_net
    from swmdcvrptw.mtdvrptw import NetConfig

    return build_net(user_mod, NetConfig.from_defaults())


def test_build_net_passes_validation():
    cpn, marking, _context = _build_net(_load_global_module())

    errors = validate_net_for_simulation(cpn, marking)
    assert errors == [], f"Net validation errors: {errors}"
    raise_if_invalid_net(cpn, marking)


def test_build_net_uses_config_algorithms_not_context_env():
    """Algorithms come from NetConfig; actions close over config, not env keys."""
    from swmdcvrptw.algorithms import DefaultDynamicAlgorithm, PretrainedBatchAlgorithm
    from swmdcvrptw.mtdvrptw import NetConfig

    config = NetConfig.from_defaults()
    assert isinstance(config.batch_algorithm, PretrainedBatchAlgorithm)
    assert isinstance(config.dynamic_algorithm, DefaultDynamicAlgorithm)

    _cpn, _marking, context = _build_net(_load_global_module())
    assert "handle_dynamic_request" not in context.env
    assert "apply_route_update" not in context.env


def test_initial_marking_places_exist_in_net():
    cpn, marking, _context = _build_net(_load_global_module())

    cpn_place_names = {p.name for p in cpn.places}
    for place_name in marking._marking:
        assert place_name in cpn_place_names, f"Marking place {place_name!r} not in CPN"


@pytest.mark.parametrize(
    ("transition_name", "binding", "expected"),
    [
        (
            "execute_route.RoutesFinished",
            {"v_ids": []},
            True,
        ),
        (
            "execute_route.RoutesFinished",
            {"v_ids": [1]},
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
    cpn, _marking, context = _build_net(_load_global_module())
    transition = cpn.get_transition_by_name(transition_name)
    assert transition is not None
    assert context.evaluate_guard(transition.guard_expr, binding) is expected


def test_dynamic_client_request_token_matches_colorset():
    from swmdcvrptw.cpn_tokens import dynamic_client_request_product_token

    cpn, _marking, context = _build_net(_load_global_module())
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

    cpn, _marking, context = _build_net(global_mod)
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
    cpn, _marking, context = _build_net(_load_global_module())
    transition = cpn.get_transition_by_name("main.Metric")
    binding = {
        "cr": {"c_id": 1, "r_time": 10, "overflow": False},
        "m_sensor": [{"c_id": 99, "r_time": 0, "overflow": False}],
    }
    assert context.evaluate_guard(transition.guard_expr, binding) is True


def test_build_net_has_no_env_metric_collectors():
    _cpn, marking, context = _build_net(_load_global_module())
    for key in (
        "metric_drive_route",
        "metric_client_state",
        "metric_vehicle_state",
        "handled_dynamic_client_requests",
        "_sim_time",
        "last_metric_flush",
    ):
        assert key not in context.env
    sensor = marking.get_multiset("metrics.ClientRequestSensor").tokens
    assert len(sensor) == 1
    assert sensor[0].value == []
    assert _cpn.get_transition_by_name("scheduler.CompleteHorizon") is not None
    assert _cpn.get_transition_by_name("scheduler.DynamicPeriod") is not None
    assert _cpn.get_place_by_name("scheduler.DynamicKick") is not None
    for gone in (
        "scheduler.HorizonBegin",
        "scheduler.BatchTrainPermit",
        "scheduler.DynamicRequestPermit",
        "scheduler.Enable",
        "scheduler.AddToken1",
        "scheduler.AddToken2",
    ):
        assert _cpn.get_place_by_name(gone) is None
        assert _cpn.get_transition_by_name(gone) is None
    assert _cpn.get_place_by_name("metrics.DriveRoute") is None


def test_start_route_guard_accepts_dict_vehicle_route_token():
    """Regression: WriteInput emits product-record routes; StartRoute must not use tuple indexing."""
    cpn, _marking, context = _build_net(_load_global_module())
    transition = cpn.get_transition_by_name("execute_route.StartRoute")
    route = {
        "_$1": {"id": "v1", "cap": 100, "dist_trvl": 0, "loc": {"id": "depot", "leave_at": 0}},
        "_$2": [{"id": "c1", "leave_at": 100}],
        "_$3": 1,
    }
    binding = {"v_id": "v1", "r": route, "vrs": [], "rts": {}}
    assert context.evaluate_guard(transition.guard_expr, binding) is True


def test_write_input_guard_rejects_empty_client_or_vehicle_lists():
    cpn, _marking, context = _build_net(_load_global_module())
    transition = cpn.get_transition_by_name("batch_algorithm.WriteInput")
    assert context.evaluate_guard(transition.guard_expr, {"cs": [], "v_ids": ["v1"], "i": 1}) is False
    assert context.evaluate_guard(transition.guard_expr, {"cs": ["c1"], "v_ids": [], "i": 1}) is False
    assert context.evaluate_guard(transition.guard_expr, {"cs": ["c1"], "v_ids": ["v1"], "i": 1}) is True


def test_client_state_partition_tokens_keep_absolute_timestamps(tmp_path):
    """Timed partition lines must deposit future-ready tokens, not all at clock 0."""
    from swmdcvrptw.simulation_paths import SimulationPaths

    (tmp_path / "model").mkdir()
    (tmp_path / "metric").mkdir()
    (tmp_path / "clients.txt").write_text('1`"c1"@0\n', encoding="utf-8")
    (tmp_path / "vehicles.txt").write_text('1`"v1"@0\n', encoding="utf-8")
    (tmp_path / "route_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
    (tmp_path / "route_states_0.txt").write_text("", encoding="utf-8")
    (tmp_path / "client_states_partitions.txt").write_text(
        "1`0@0\n1`1400@1400\n", encoding="utf-8"
    )
    (tmp_path / "client_states_0.txt").write_text(
        '1`{id="c1",cap=100}@0\n', encoding="utf-8"
    )
    (tmp_path / "client_states_1400.txt").write_text(
        '1`{id="c1",cap=100}@1400\n', encoding="utf-8"
    )
    (tmp_path / "model" / "result_batch_routes.txt").write_text("", encoding="utf-8")

    sim_user = _load_global_module()
    default = SimulationPaths.default_repo_simulate(PROJECT_ROOT)
    try:
        SimulationPaths.from_root(tmp_path).apply_to_user_module(sim_user)
        cpn, marking, context = _build_net(sim_user)
        transition = cpn.get_transition_by_name("init_client_states.LoadPartitions")
        marking.set_tokens("init_client_states.Init", [1])
        cpn.fire_transition(transition, marking, context)
        tokens = marking.get_multiset("init_client_states.Partitions").tokens
        by_value = {t.value: t.timestamp for t in tokens}
        assert by_value == {0: 0, 1400: 1400}
    finally:
        default.apply_to_user_module(sim_user)


def test_routes_finished_deposits_at_current_clock_not_doubled():
    """Regression: ``@+global_marking.time`` stamped FinishedRoutes at 2× clock."""
    cpn, marking, context = _build_net(_load_global_module())
    clock = 530_391
    marking.global_clock = clock
    marking.set_tokens("main.BatchVehicleIds", [[]])

    transition = cpn.get_transition_by_name("execute_route.RoutesFinished")
    cpn.fire_transition(transition, marking, context)

    tokens = marking.get_multiset("execute_route.FinishedRoutes").tokens
    assert len(tokens) == 1
    assert tokens[0].value == 1
    assert tokens[0].timestamp == clock
    assert tokens[0].timestamp != 2 * clock
