import importlib
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROUTES_FILE = PROJECT_ROOT / "simulate" / "model" / "result_batch_routes_1.txt"


def _load_global_module():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


class TestBatchRoutesIO(unittest.TestCase):

    def test_input_path_batch_routes(self):
        global_mod = _load_global_module()
        path = global_mod.input_path_batch_routes(1)
        self.assertTrue(path.endswith("simulate/model/result_batch_routes_1.txt"))

    def test_read_batch_routes_from_file(self):
        global_mod = _load_global_module()
        routes = global_mod.read_batch_routes_from_file(str(ROUTES_FILE))
        self.assertEqual(2, len(routes))
        self.assertEqual("v1", routes[0].state.vehicle_id)
        self.assertEqual("v2", routes[1].state.vehicle_id)
        self.assertGreater(len(routes[0].locations.locations), 0)
        self.assertEqual(1, routes[0].version)

    def test_read_batch_routes_missing_file(self):
        global_mod = _load_global_module()
        with self.assertRaises(FileNotFoundError):
            global_mod.read_batch_routes_from_file(
                str(PROJECT_ROOT / "simulate" / "model" / "missing_routes.txt")
            )


if __name__ == "__main__":
    unittest.main()
