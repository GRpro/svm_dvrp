from typing import List, Dict, Optional
from dataclasses import dataclass, field
import unittest

# --- Core Data Types ---

@dataclass
class ClientRequest:
    c_id: str
    r_time: int
    overflow: bool

@dataclass
class Location:
    id: str
    leave_at: int

@dataclass
class VehicleRouteUpdate:
    id: str
    from_location: Location
    new_clients: List[Location]

@dataclass
class RouteUpdateGroup:
    updates: List[VehicleRouteUpdate]
    related_requests: List[ClientRequest]
    applied_vehicles: List[str] = field(default_factory=list)

@dataclass
class VehicleRoute:
    id: str
    loc: Location
    future_locs: List[Location]

@dataclass
class UpdateGroupResult:
    vehicle_route: VehicleRoute
    update_groups: List[RouteUpdateGroup]
    requeued_requests: List[ClientRequest]
    is_applied: bool

# --- DVRP Update Manager ---

class DVRPUpdateManager:

    def apply_update(self, arrived_vehicle: VehicleRoute, current_vehicle_routes: List[VehicleRoute], all_route_group_updates: List[RouteUpdateGroup]) -> UpdateGroupResult:
        vehicle_id = arrived_vehicle.id
        requeued_requests = []
        is_applied = False
        updated_groups = []

        vehicle_state = {v.id: v for v in current_vehicle_routes}

        relevant_groups = [g for g in all_route_group_updates if any(u.id == vehicle_id for u in g.updates)]

        valid_relevant_groups = []
        for group in relevant_groups:
            is_valid = True
            for update in group.updates:
                if update.id in vehicle_state and not self._can_apply_update(vehicle_state[update.id], update):
                    is_valid = False
                    break
            if is_valid:
                valid_relevant_groups.append(group)
            else:
                requeued_requests.extend(group.related_requests)

        if not valid_relevant_groups:
            return UpdateGroupResult(
                vehicle_route=arrived_vehicle,
                update_groups=[g for g in all_route_group_updates if g not in relevant_groups],
                requeued_requests=requeued_requests,
                is_applied=False
            )

        group_to_apply = None
        for group in valid_relevant_groups:
            if vehicle_id in group.applied_vehicles:
                if group_to_apply:
                    raise Exception("Multiple partially applied groups detected for the same vehicle.")
                group_to_apply = group

        if not group_to_apply:
            group_to_apply = valid_relevant_groups[0]

        for update in group_to_apply.updates:
            if update.id == vehicle_id and vehicle_id not in group_to_apply.applied_vehicles:
                arrived_vehicle.future_locs = self._apply_update_to_route(arrived_vehicle, update)
                group_to_apply.applied_vehicles.append(vehicle_id)
                is_applied = True

        updated_groups = [g for g in all_route_group_updates if g not in relevant_groups] + [group_to_apply]

        return UpdateGroupResult(
            vehicle_route=arrived_vehicle,
            update_groups=updated_groups,
            requeued_requests=requeued_requests,
            is_applied=is_applied
        )

    def _apply_update_to_route(self, vehicle_route: VehicleRoute, update: VehicleRouteUpdate) -> List[Location]:
        result = []

        if vehicle_route.loc == update.from_location:
            result.extend(update.new_clients)
            return result

        for loc in vehicle_route.future_locs:
            result.append(loc)
            if loc.id == update.from_location.id and loc.leave_at == update.from_location.leave_at:
                result.extend(update.new_clients)
                return result

        return vehicle_route.future_locs

    def _can_apply_update(self, vehicle_route: VehicleRoute, update: VehicleRouteUpdate) -> bool:
        for loc in [vehicle_route.loc] + vehicle_route.future_locs:
            if loc.id == update.from_location.id and loc.leave_at == update.from_location.leave_at:
                return True
        return False

# --- Unit Tests ---

class TestDVRPUpdateManager(unittest.TestCase):

    def setUp(self):
        self.manager = DVRPUpdateManager()

    def test_can_apply_update(self):
        route = VehicleRoute("v1", Location("c1", 100), [Location("c2", 200), Location("c3", 300)])
        assert True == self.manager._can_apply_update(route, VehicleRouteUpdate("v1", Location("c2", 200), [Location("c4", 300)]))
        assert True == self.manager._can_apply_update(route, VehicleRouteUpdate("v1", Location("c1", 100), [Location("c4", 300)]))
        assert False == self.manager._can_apply_update(route, VehicleRouteUpdate("v1", Location("c1", 200), [Location("c4", 300)]))
        assert False == self.manager._can_apply_update(route, VehicleRouteUpdate("v1", Location("c0", 50), [Location("c4", 300)]))

    def test_apply_update_to_route(self):
        route = VehicleRoute("v1", Location("c1", 100), [Location("c2", 200), Location("c3", 300)])

        self.assertEqual(self.manager._apply_update_to_route(route, VehicleRouteUpdate("v1", Location("c2", 200),
                                                                                       [Location("c4", 300), Location("c3", 400)])),
                         [Location("c2", 200), Location("c4", 300), Location("c3", 400)])

        self.assertEqual(self.manager._apply_update_to_route(route, VehicleRouteUpdate("v1", Location("c1", 100),
                                                                                       [Location("c3", 200), Location("c2", 300)])),
                         [Location("c3", 200), Location("c2", 300)])

        self.assertEqual(self.manager._apply_update_to_route(route, VehicleRouteUpdate("v1", Location("c3", 300),
                                                                                       [Location("c4", 400)])),
                         [Location("c2", 200), Location("c3", 300), Location("c4", 400)])

        self.assertEqual(self.manager._apply_update_to_route(route, VehicleRouteUpdate("v1", Location("c3", 300),
                                                                                       [])),
                         [Location("c2", 200), Location("c3", 300)])


    def test_apply_update_success(self):
        arrived_vehicle = VehicleRoute("v1", Location("c1", 100), [Location("c2", 200)])
        update = VehicleRouteUpdate("v1", Location("c1", 100), [Location("c2", 150)])
        group = RouteUpdateGroup([update], [])

        result = self.manager.apply_update(arrived_vehicle, [arrived_vehicle], [group])
        self.assertTrue(result.is_applied)
        self.assertEqual([loc.id for loc in result.vehicle_route.future_locs], ["X", "B"])

    def test_conflicting_groups_requeue(self):
        arrived_vehicle = VehicleRoute("v1", Location("A", 100), [Location("B", 200)])
        update1 = VehicleRouteUpdate("v1", Location("A", 100), [Location("X", 150)])
        update2 = VehicleRouteUpdate("v1", Location("A", 100), [Location("Y", 160)])
        group1 = RouteUpdateGroup([update1], [ClientRequest("c1", 1000, False)])
        group2 = RouteUpdateGroup([update2], [ClientRequest("c2", 1100, False)])

        result = self.manager.apply_update(arrived_vehicle, [arrived_vehicle], [group1, group2])
        self.assertTrue(len(result.requeued_requests) > 0)

    def test_no_applicable_update(self):
        arrived_vehicle = VehicleRoute("v1", Location("A", 100), [Location("B", 200)])
        group = RouteUpdateGroup([], [])

        result = self.manager.apply_update(arrived_vehicle, [arrived_vehicle], [group])
        self.assertFalse(result.is_applied)

    def test_multiple_vehicles_in_group(self):
        arrived_vehicle = VehicleRoute("v1", Location("A", 100), [Location("B", 200)])
        other_vehicle = VehicleRoute("v2", Location("C", 300), [Location("D", 400)])
        update1 = VehicleRouteUpdate("v1", Location("A", 100), [Location("X", 150)])
        update2 = VehicleRouteUpdate("v2", Location("C", 300), [Location("Y", 350)])
        group = RouteUpdateGroup([update1, update2], [])

        result = self.manager.apply_update(arrived_vehicle, [arrived_vehicle, other_vehicle], [group])
        self.assertTrue(result.is_applied)
        self.assertIn("v1", result.update_groups[0].applied_vehicles)
        self.assertNotIn("v2", result.update_groups[0].applied_vehicles)

    def test_partial_group_application_then_completion(self):
        arrived_vehicle1 = VehicleRoute("v1", Location("A", 100), [Location("B", 200)])
        arrived_vehicle2 = VehicleRoute("v2", Location("C", 300), [Location("D", 400)])
        update1 = VehicleRouteUpdate("v1", Location("A", 100), [Location("X", 150)])
        update2 = VehicleRouteUpdate("v2", Location("C", 300), [Location("Y", 350)])
        group = RouteUpdateGroup([update1, update2], [])

        # First vehicle applies its update
        result1 = self.manager.apply_update(arrived_vehicle1, [arrived_vehicle1, arrived_vehicle2], [group])
        self.assertTrue(result1.is_applied)
        self.assertIn("v1", result1.update_groups[0].applied_vehicles)

        # Second vehicle applies its update later
        result2 = self.manager.apply_update(arrived_vehicle2, [arrived_vehicle1, arrived_vehicle2], result1.update_groups)
        self.assertTrue(result2.is_applied)
        self.assertIn("v2", result2.update_groups[0].applied_vehicles)

if __name__ == "__main__":
    unittest.main()
