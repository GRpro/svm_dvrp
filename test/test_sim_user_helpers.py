"""Business-layer helpers — must not import the Petri net or cpnpy."""

import importlib
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_sim_user():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        return importlib.import_module("swmdcvrptw.sim_user")
    finally:
        sys.path.pop(0)


class TestSimUserHelpers(unittest.TestCase):
    def test_find_route_returns_matching_edge(self):
        mod = _load_sim_user()
        routes = [
            {"from": "depot", "to": "c1", "e_time": 10, "e_dist": 5},
            {"from": "c1", "to": "depot", "e_time": 12, "e_dist": 5},
        ]
        found = mod.find_route(routes, "c1", "depot")
        self.assertEqual(12, found["e_time"])

    def test_find_client_state_raises_when_missing(self):
        mod = _load_sim_user()
        with self.assertRaises(ValueError):
            mod.find_client_state("missing", [{"id": "c1", "cap": 0}])

    def test_update_client_states_updates_capacity(self):
        mod = _load_sim_user()
        states = [{"id": "c1", "cap": 10}, {"id": "c2", "cap": 0}]
        new_states, updated = mod.update_client_states({"id": "c1", "cap": 99}, states)
        self.assertEqual(109, updated["cap"])
        self.assertEqual(109, next(s["cap"] for s in new_states if s["id"] == "c1"))

    def test_module_has_no_product_token_helpers(self):
        mod = _load_sim_user()
        for name in (
            "vehicle_route_vehicle",
            "current_routes_upsert",
            "parse_vehicle_route_line",
            "delay_at_location",
        ):
            self.assertFalse(hasattr(mod, name), f"{name} should live in cpn_tokens, not sim_user")


class TestCpnTokens(unittest.TestCase):
    def test_vehicle_route_token_round_trip(self):
        from common.datatype import Location, Locations, VehicleRoute, VehicleState
        from swmdcvrptw import cpn_tokens

        vr = VehicleRoute(
            state=VehicleState("v1", 100, 0, Location("depot", 0)),
            locations=Locations([Location("c1", 50), Location("depot", 100)]),
            version=2,
        )
        tokens = cpn_tokens.vehicle_routes_to_tokens([vr])
        self.assertEqual(1, len(tokens))
        self.assertIn("_$1", tokens[0])
        back = cpn_tokens.tokens_to_vehicle_routes(tokens)
        self.assertEqual("v1", back[0].state.vehicle_id)
        self.assertEqual(2, back[0].version)
        self.assertEqual("c1", back[0].locations.locations[0].id)


if __name__ == "__main__":
    unittest.main()
