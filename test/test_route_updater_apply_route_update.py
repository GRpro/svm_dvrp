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

    def test_successful_update_after_current_location(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 100, 100, Location("c1", 3600)),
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
            after_location=Location("c1", 3600),
            updated_locations=[
                Location("cX", 4500),
                Location("c2", 7200),
                Location("depot", 10800)
            ],
            expected_version=1
        )
        group = RouteUpdateGroup(updates=[update], related_requests=[DynamicClientRequest(ClientRequest("cX", 0, True),1)])

        result = apply_route_update(vehicle_routes, group)

        self.assertEqual([], result.retried_requests)
        self.assertEqual(VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 100, 100, Location("c1", 3600)),
                    locations=Locations([
                        Location("cX", 4500),
                        Location("c2", 7200),
                        Location("depot", 10800)
                    ]),
                    version=2
                )
            ]
        ), result.vehicle_routes)

    def test_successful_update_after_current_depot_replaces_all_future(self):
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
            after_location=Location("depot", 0),
            updated_locations=[
                Location("R", 100),
                Location("c1", 3700),
                Location("c2", 7300),
                Location("depot", 10800),
            ],
            expected_version=1,
        )
        group = RouteUpdateGroup(
            updates=[update],
            related_requests=[DynamicClientRequest(ClientRequest("R", 0, False), 1)],
        )
        result = apply_route_update(vehicle_routes, group)
        self.assertEqual([], result.retried_requests)
        self.assertEqual(
            ["R", "c1", "c2", "depot"],
            [loc.id for loc in result.vehicle_routes.vehicle_routes[0].future_locs()],
        )
        self.assertEqual(2, result.vehicle_routes.vehicle_routes[0].version)

    def test_after_later_depot_keeps_future_id_path(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 0, 0, Location("depot", 0)),
                    locations=Locations([
                        Location("c1", 3600),
                        Location("depot", 10800),
                    ]),
                    version=1
                )
            ]
        )
        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("depot", 10800),
            updated_locations=[],
            expected_version=1,
        )
        group = RouteUpdateGroup(
            updates=[update],
            related_requests=[DynamicClientRequest(ClientRequest("R", 0, False), 1)],
        )
        result = apply_route_update(vehicle_routes, group)
        self.assertEqual([], result.retried_requests)
        self.assertEqual(
            ["c1", "depot"],
            [loc.id for loc in result.vehicle_routes.vehicle_routes[0].future_locs()],
        )

    def test_update_rejected_when_anchor_neither_current_nor_future(self):
        vehicle_routes = VehicleRoutes(
            vehicle_routes=[
                VehicleRoute(
                    state=VehicleState("v1", 100, 100, Location("c2", 7200)),
                    locations=Locations([
                        Location("c3", 9000),
                        Location("depot", 10800)
                    ]),
                    version=1
                )
            ]
        )
        update = VehicleRouteUpdate(
            id="v1",
            after_location=Location("c1", 3600),
            updated_locations=[Location("cX", 4500)],
            expected_version=1,
        )
        group = RouteUpdateGroup(
            updates=[update],
            related_requests=[DynamicClientRequest(ClientRequest("cX", 0, True), 1)],
        )
        result = apply_route_update(vehicle_routes, group)
        self.assertEqual(
            [DynamicClientRequest(ClientRequest("cX", 0, True), 2)],
            result.retried_requests,
        )
        self.assertEqual(vehicle_routes, result.vehicle_routes)
        self.assertEqual("lost_anchor", result.fail_reason)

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
