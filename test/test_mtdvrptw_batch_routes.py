"""Tests for batch WriteInput: always loads pretrained routes from file."""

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


def _build_write_input_context(*, batch_routes_path=None):
    global_mod = _load_global_module()
    from swmdcvrptw.mtdvrptw import build_net
    from swmdcvrptw.mtdvrptw import NetConfig

    cpn, marking, context = build_net(
        global_mod, NetConfig.from_defaults(batch_routes_path=batch_routes_path)
    )
    transition = next(
        t for t in cpn.transitions if t.name == "batch_algorithm.WriteInput"
    )
    return cpn, marking, context, transition, global_mod


def _route_values(out_r0):
    return [tok.value if hasattr(tok, "value") else tok for tok in out_r0]


class TestMtdvrptwBatchRoutes(unittest.TestCase):

    def test_write_input_loads_routes_from_file(self):
        _cpn, _marking, context, transition, _global_mod = _build_write_input_context()

        out = context.evaluate_action(
            transition.action,
            {"cs": ["c1", "c2"], "v_ids": ["v1", "v2"], "i": 1},
        )

        values = _route_values(out.r0)
        self.assertEqual(2, len(values))
        self.assertEqual("v1", values[0]["_$1"]["id"])
        self.assertEqual("v2", values[1]["_$1"]["id"])

    def test_write_input_missing_file_raises(self):
        _cpn, _marking, context, transition, _ = _build_write_input_context(
            batch_routes_path="/nonexistent/result_batch_routes.txt"
        )

        with self.assertRaises(FileNotFoundError):
            context.evaluate_action(
                transition.action,
                {"cs": ["c1"], "v_ids": ["v1"], "i": 1},
            )

    def test_write_input_deposits_absolute_timestamps_on_pending(self):
        """Distinct file @N values become distinct PendingVehicleRoute timestamps."""
        global_mod = _load_global_module()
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

        try:
            cpn, marking, context, transition, _ = _build_write_input_context(
                batch_routes_path=routes_path
            )
            marking.global_clock = 50
            marking.set_tokens("main.AvailableClients", [["c1", "c2"]])
            marking.set_tokens("main.AvailableVehicles", [["v1", "v2"]])
            marking.set_tokens("main.BatchTrainEnabled", [1])

            cpn.fire_transition(transition, marking, context)

            pending = marking.get_multiset("main.PendingVehicleRoute").tokens
            by_id = {t.value["_$1"]["id"]: t.timestamp for t in pending}
            self.assertEqual({"v1": 100, "v2": 200}, by_id)
        finally:
            Path(routes_path).unlink(missing_ok=True)

    def test_write_input_empty_routes_deposit_zero_tokens(self):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            routes_path = fh.name  # empty file

        try:
            cpn, marking, context, transition, _ = _build_write_input_context(
                batch_routes_path=routes_path
            )
            marking.set_tokens("main.AvailableClients", [["c1"]])
            marking.set_tokens("main.AvailableVehicles", [["v1"]])
            marking.set_tokens("main.BatchTrainEnabled", [1])
            cpn.fire_transition(transition, marking, context)
            self.assertEqual(
                0, len(marking.get_multiset("main.PendingVehicleRoute").tokens)
            )
        finally:
            Path(routes_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
