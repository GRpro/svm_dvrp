import importlib
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_global_module():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


class TestMetricFileIo(unittest.TestCase):

    def test_write_metric_drive_routes_uses_action_field_names(self):
        global_mod = _load_global_module()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "drive_routes.csv"
            global_mod.write_metric_drive_routes_to_file(
                str(path),
                [
                    {
                        "v_id": "v1",
                        "s_loc": "depot",
                        "e_loc": "c1",
                        "s_time": 100.0,
                        "e_time": 200.0,
                        "drive_time": 100,
                        "drive_distance": 42,
                    }
                ],
            )
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("\\n", content)
            self.assertEqual(
                content,
                "vehicle_id,start_loc,end_loc,start_time,end_time,drive_time,drive_distance\n"
                "v1,depot,c1,100.0,200.0,100,42\n",
            )

    def test_write_metric_vehicle_unloads_uses_action_field_names(self):
        global_mod = _load_global_module()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vehicle_unloads.csv"
            global_mod.write_metric_vehicle_unloads_to_file(
                str(path),
                [
                    {
                        "v_id": "v1",
                        "dist_trvl": 500,
                        "u_time": 604800.0,
                        "cap": 80,
                    }
                ],
            )
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("\\n", content)
            self.assertEqual(
                content,
                "vehicle_id,dist_traveled,unload_time,capacity\n"
                "v1,500,604800.0,80\n",
            )

    def test_write_metric_vehicle_states_uses_cpn_ide_column_names(self):
        global_mod = _load_global_module()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vehicle_states.csv"
            global_mod.write_metric_vehicle_states_to_file(
                str(path),
                [
                    {
                        "v_id": "v1",
                        "loc": "c1",
                        "event": "serve",
                        "e_time": 1234.0,
                    }
                ],
            )
            content = path.read_text(encoding="utf-8")
            self.assertEqual(
                content,
                "vehicle_id,location,event,time\n"
                "v1,c1,serve,1234.0\n",
            )

    def test_write_metric_client_served_uses_cpn_ide_column_names(self):
        global_mod = _load_global_module()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client_served.csv"
            global_mod.write_metric_client_served_to_file(
                str(path),
                [
                    {
                        "v_id": "v1",
                        "c_id": "c1",
                        "cap": 500,
                        "overflow": True,
                        "done": False,
                        "s_time": 604800.0,
                    }
                ],
            )
            content = path.read_text(encoding="utf-8")
            self.assertEqual(
                content,
                "vehicle_id,client_id,cap,overflow,done,served_time\n"
                "v1,c1,500,True,False,604800.0\n",
            )

    def test_write_metric_client_states_uses_real_newlines(self):
        global_mod = _load_global_module()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client_states.csv"
            global_mod.write_metric_client_states_to_file(
                str(path),
                [
                    {
                        "c_id": "c1",
                        "s_time": 1780822725.337,
                        "cap": 0,
                        "full": False,
                        "overflow": False,
                    }
                ],
            )
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("\\n", content)
            self.assertEqual(
                content,
                "client_id,start_time,capacity,full,overflow\n"
                "c1,1780822725.337,0,False,False\n",
            )


if __name__ == "__main__":
    unittest.main()
