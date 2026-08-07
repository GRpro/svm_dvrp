import unittest

from common.datatype import VehicleRoute, VehicleState, Location, VehicleRouteUpdate, VehicleRoutes, RouteUpdateGroup, \
    ClientRequest, Locations, DynamicClientRequest
from dynamic.routes_dynamic import handle_dynamic_request, apply_route_update


class TestApplyRouteUpdateLogic(unittest.TestCase):

    def test_successful_update_after_first_location(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 0, 0, Location("depot", 0)),
                    locations=Locations([
                        Location("c1", 3600),
                        Location("c2", 7200),
                        Location("depot", 10800)
                    ]),
                    version=1
                )
            ]
        )

        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("c1", 3600),  # insert after this location
            updated_locations=[
                Location("cX", 4500),
                Location("cY", 6000),
                Location("c2", 7200),
                Location("depot", 10800)
            ],
            expected_version=1
        )
        group = RouteUpdateGroup(updates=[update], related_requests=[
            DynamicClientRequest(ClientRequest("cX", 0, True),1),
            DynamicClientRequest(ClientRequest("cY", 0, True),1)]
                                 )

        result = apply_route_update(vehicle_routes, group)

        self.assertEqual([], result.retried_requests)

        self.assertEqual(VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 0, 0, Location("depot", 0)),
                    locations=Locations([
                        Location("c1", 3600),
                        Location("cX", 4500),
                        Location("cY", 6000),
                        Location("c2", 7200),
                        Location("depot", 10800)
                    ]),
                    version=2  # version is incremented after successful update
                )
            ]
        ), result.vehicle_routes
        )

    def test_successful_update_after_middle_location(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 0, 0, Location("depot", 0)),
                    locations=Locations([
                        Location("c1", 3600),
                        Location("c2", 7200),
                        Location("depot", 10800)
                    ]),
                    version=1
                )
            ]
        )

        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("c2", 3600),  # insert after this location
            updated_locations=[
                Location("cX", 8000),
                Location("depot", 10800)
            ],
            expected_version=1
        )
        group = RouteUpdateGroup(updates=[update], related_requests=[DynamicClientRequest(ClientRequest("cX", 0, True),2)])

        result = apply_route_update(vehicle_routes, group)

        self.assertEqual([], result.retried_requests)

        self.assertEqual(VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 0, 0, Location("depot", 0)),
                    locations=Locations([
                        Location("c1", 3600),
                        Location("c2", 7200),
                        Location("cX", 8000),
                        Location("depot", 10800)
                    ]),
                    version=2  # version is incremented after successful update
                )
            ]
        ),
            result.vehicle_routes
        )

    def test_update_rejected_after_vehicle_travelled_to_from_location(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 100, 100, Location("c1", 3600)),  # vehicle already at c1
                    locations=Locations([
                        Location("c2", 7200),
                        Location("depot", 10800)
                    ]),
                    version=1
                )
            ]
        )

        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("c1", 3600),  # insert after this location
            updated_locations=[
                Location("cX", 4500),
                Location("c2", 7200),
                Location("depot", 10800)
            ],
            expected_version=1
        )
        group = RouteUpdateGroup(updates=[update], related_requests=[DynamicClientRequest(ClientRequest("cX", 0, True),1)])

        result = apply_route_update(vehicle_routes, group)

        self.assertEqual([DynamicClientRequest(ClientRequest("cX", 0, True),2)], result.retried_requests)

        self.assertEqual(vehicle_routes, result.vehicle_routes)

    def test_update_rejected_due_to_wrong_version(self):
        route = VehicleRoute(
            state=VehicleState("v1", 0, 0, Location("depot", 0)),
            locations=Locations([
                Location("c1", 3600),
                Location("depot", 7200)
            ]),
            version=2
        )
        vehicle_routes = VehicleRoutes([route])

        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("c1", 3600),
            updated_locations=[
                Location("cX", 4500),
                Location("depot", 7200)
            ],
            expected_version=1
        )
        group = RouteUpdateGroup(
            updates=[update],
            related_requests=[DynamicClientRequest(ClientRequest("cX", 0, True),1)]
        )

        result = apply_route_update(vehicle_routes, group)

        self.assertEqual([DynamicClientRequest(ClientRequest("cX", 0, True),2)], result.retried_requests)
        self.assertEqual(vehicle_routes, result.vehicle_routes)
        self.assertEqual("version_mismatch", result.fail_reason)


if __name__ == "__main__":
    unittest.main()
