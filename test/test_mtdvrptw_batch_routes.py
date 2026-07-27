import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_global_module():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("sim_user")
    finally:
        sys.path.pop(0)


def _build_write_input_context(use_pretrained: bool, solver_mock=None):
    global_mod = _load_global_module()
    global_mod.USE_PRETRAINED_BATCH_MODEL = use_pretrained
    if solver_mock is not None:
        global_mod.create_batch_weekly_routes = solver_mock
    from swmdcvrptw.mtdvrptw import build_net

    cpn, marking, context = build_net(global_mod)
    transition = next(
        t for t in cpn.transitions if t.name == "batch_algorithm.WriteInput"
    )
    return cpn, marking, context, transition, global_mod


def _restore_sim_user(global_mod, pretrained, create_batch_fn):
    global_mod.USE_PRETRAINED_BATCH_MODEL = pretrained
    global_mod.create_batch_weekly_routes = create_batch_fn


def _route_values(out_r0):
    return [tok.value if hasattr(tok, "value") else tok for tok in out_r0]


class TestMtdvrptwBatchRoutes(unittest.TestCase):

    def setUp(self):
        self._global_mod = _load_global_module()
        self._saved_pretrained = self._global_mod.USE_PRETRAINED_BATCH_MODEL
        self._saved_create_batch = self._global_mod.create_batch_weekly_routes
        self._saved_input_path = self._global_mod.input_path_batch_routes

    def tearDown(self):
        _restore_sim_user(
            self._global_mod,
            self._saved_pretrained,
            self._saved_create_batch,
        )
        self._global_mod.input_path_batch_routes = self._saved_input_path

    def test_pretrained_write_input_loads_routes_from_file(self):
        solver = MagicMock(side_effect=AssertionError("solver should not run"))
        _cpn, _marking, context, transition, _global_mod = _build_write_input_context(
            use_pretrained=True,
            solver_mock=solver,
        )

        out = context.evaluate_action(
            transition.action,
            {"cs": ["c1", "c2"], "v_ids": ["v1", "v2"], "i": 1, "tp": 1},
        )

        values = _route_values(out.r0)
        self.assertEqual(2, len(values))
        self.assertEqual("v1", values[0]["_$1"]["id"])
        self.assertEqual("v2", values[1]["_$1"]["id"])
        solver.assert_not_called()

    def test_train_write_input_invokes_solver(self):
        global_mod = _load_global_module()
        route = MagicMock()
        route.to_vehicle_route.return_value = global_mod.VehicleRoute.new(
            "v1",
            global_mod.Location("depot", 0),
            [global_mod.Location("c1", 100)],
        )
        solver = MagicMock(return_value=[route])
        _cpn, _marking, context, transition, _global_mod = _build_write_input_context(
            use_pretrained=False,
            solver_mock=solver,
        )

        out = context.evaluate_action(
            transition.action,
            {"cs": ["c1"], "v_ids": ["v1"], "i": 1, "tp": 1},
        )

        solver.assert_called_once()
        values = _route_values(out.r0)
        self.assertEqual(1, len(values))
        self.assertEqual("v1", values[0]["_$1"]["id"])

    def test_pretrained_write_input_missing_file_raises(self):
        _cpn, _marking, context, transition, _global_mod = _build_write_input_context(
            use_pretrained=True
        )

        with self.assertRaises(FileNotFoundError):
            context.evaluate_action(
                transition.action,
                {"cs": ["c1"], "v_ids": ["v1"], "i": 1, "tp": 999},
            )

    def test_write_input_deposits_absolute_timestamps_on_pending(self):
        """Distinct file @N values become distinct PendingVehicleRoute timestamps."""
        from swmdcvrptw.mtdvrptw import build_net

        global_mod = _load_global_module()
        global_mod.USE_PRETRAINED_BATCH_MODEL = True
        vr_a = global_mod.VehicleRoute.new(
            "v1",
            global_mod.Location("depot", 0),
            [global_mod.Location("c1", 10)],
        )
        vr_a.timestamp = 100
        vr_b = global_mod.VehicleRoute.new(
            "v2",
            global_mod.Location("depot", 0),
            [global_mod.Location("c2", 20)],
        )
        vr_b.timestamp = 200

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(vr_a.as_cpn_ms() + "\n")
            fh.write(vr_b.as_cpn_ms() + "\n")
            routes_path = fh.name

        global_mod.input_path_batch_routes = lambda day: routes_path
        cpn, marking, context = build_net(global_mod)
        transition = cpn.get_transition_by_name("batch_algorithm.WriteInput")
        marking.global_clock = 50
        marking.set_tokens("main.AvailableClients", [["c1", "c2"]])
        marking.set_tokens("main.AvailableVehicles", [["v1", "v2"]])
        marking.set_tokens("main.BatchTrainEnabled", [1])
        marking.set_tokens("scheduler.ThisPeriod", [1])

        cpn.fire_transition(transition, marking, context)

        pending = marking.get_multiset("main.PendingVehicleRoute").tokens
        by_id = {t.value["_$1"]["id"]: t.timestamp for t in pending}
        self.assertEqual({"v1": 100, "v2": 200}, by_id)
        Path(routes_path).unlink(missing_ok=True)

    def test_write_input_empty_routes_deposit_zero_tokens(self):
        from swmdcvrptw.mtdvrptw import build_net

        global_mod = _load_global_module()
        global_mod.USE_PRETRAINED_BATCH_MODEL = True
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            routes_path = fh.name  # empty file
        global_mod.input_path_batch_routes = lambda day: routes_path
        cpn, marking, context = build_net(global_mod)
        transition = cpn.get_transition_by_name("batch_algorithm.WriteInput")
        marking.set_tokens("main.AvailableClients", [["c1"]])
        marking.set_tokens("main.AvailableVehicles", [["v1"]])
        marking.set_tokens("main.BatchTrainEnabled", [1])
        marking.set_tokens("scheduler.ThisPeriod", [1])
        cpn.fire_transition(transition, marking, context)
        self.assertEqual(0, len(marking.get_multiset("main.PendingVehicleRoute").tokens))
        Path(routes_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
