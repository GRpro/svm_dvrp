import importlib
import sys
import unittest
from unittest.mock import MagicMock

PROJECT_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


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

    cpn, _marking, context = build_net(global_mod)
    transition = next(
        t for t in cpn.transitions if t.name == "batch_algorithm.WriteInput"
    )
    return context, transition, global_mod


class TestMtdvrptwBatchRoutes(unittest.TestCase):

    def test_pretrained_write_input_loads_routes_from_file(self):
        solver = MagicMock(side_effect=AssertionError("solver should not run"))
        context, transition, _global_mod = _build_write_input_context(
            use_pretrained=True,
            solver_mock=solver,
        )

        out = context.evaluate_action(
            transition.action,
            {"cs": ["c1", "c2"], "v_ids": ["v1", "v2"], "i": 1, "tp": 1},
        )

        self.assertEqual(2, len(out.r0))
        self.assertEqual("v1", out.r0[0]["_$1"]["id"])
        self.assertEqual("v2", out.r0[1]["_$1"]["id"])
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
        context, transition, _global_mod = _build_write_input_context(
            use_pretrained=False,
            solver_mock=solver,
        )

        out = context.evaluate_action(
            transition.action,
            {"cs": ["c1"], "v_ids": ["v1"], "i": 1, "tp": 1},
        )

        solver.assert_called_once()
        self.assertEqual(1, len(out.r0))
        self.assertEqual("v1", out.r0[0]["_$1"]["id"])

    def test_pretrained_write_input_missing_file_raises(self):
        context, transition, _global_mod = _build_write_input_context(use_pretrained=True)

        with self.assertRaises(FileNotFoundError):
            context.evaluate_action(
                transition.action,
                {"cs": ["c1"], "v_ids": ["v1"], "i": 1, "tp": 999},
            )


if __name__ == "__main__":
    unittest.main()
