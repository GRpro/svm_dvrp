import unittest

from common.datatype import ClientRequest, Location, VehicleRoute, VehicleRoutes, VehicleState, Locations, Map, \
    RouteKey, RouteMetadata, RouteUpdateResult, RouteUpdateGroup, VehicleRouteUpdate, DynamicClientRequests, \
    DynamicClientRequest
from dynamic.routes_dynamic import handle_dynamic_request, apply_route_update


class TestRouteUpdaterHandleDynamicRequest(unittest.TestCase):

    def setUp(self):
        def bidirectional(a, b, dist, time):
            return {
                RouteKey(a, b): RouteMetadata(distance=dist, time=time),
                RouteKey(b, a): RouteMetadata(distance=dist, time=time)
            }

        routes = {}
        routes.update(bidirectional("c1", "c2", 5, 5 * 60))
        routes.update(bidirectional("c2", "c3", 5, 5 * 60))
        routes.update(bidirectional("c3", "depot", 5, 5 * 60))
        routes.update(bidirectional("c3", "cX", 2, 2 * 60))
        routes.update(bidirectional("cX", "depot", 3, 3 * 60))
        routes.update(bidirectional("c3", "c4", 5, 5 * 60))
        routes.update(bidirectional("c4", "depot", 5, 5 * 60))
        routes.update(bidirectional("c4", "cX", 10, 10 * 60))
        routes.update(bidirectional("cX", "c5", 10, 10 * 60))
        routes.update(bidirectional("c4", "c5", 15, 25 * 60))
        routes.update(bidirectional("c5", "c6", 10, 10 * 60))
        routes.update(bidirectional("c6", "depot", 10, 10 * 60))

        self.map = Map(routes=routes)

    def test_insert_in_later_trip_does_not_affect_monday_trip(self):
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("depot", 0)),
                locations=Locations([
                    Location("c1", 3600 * 8),
                    Location("c2", 3600 * 9),
                    Location("c3", 3600 * 10),
                    Location("depot", 3600 * 11),
                    Location("c4", 3600 * 24 * 3 + 8 * 3600),
                    Location("c5", 3600 * 24 * 3 + 9 * 3600),
                    Location("c6", 3600 * 24 * 3 + 10 * 3600),
                    Location("depot", 3600 * 24 * 3 + 11 * 3600)
                ]),
                version=1
            )
        ])

        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("cX", 3600 * 24 * 3 + 8 * 3600 + 300, True), 1)
        ])

        # define route map that makes c4→cX→c5 cheaper than other options
        route_keys = [
            ("c4", "cX", 5, 300), ("cX", "c5", 5, 300), ("c4", "c5", 20, 1200),
            ("c3", "cX", 25, 1200), ("cX", "depot", 25, 1200), ("c3", "depot", 10, 600),
            ("c5", "c6", 10, 600), ("c6", "depot", 10, 600)
        ]
        route_map = {
            RouteKey(a, b): RouteMetadata(distance=d, time=t)
            for a, b, d, t in route_keys
        }
        route_map.update({
            RouteKey(b, a): RouteMetadata(distance=d, time=t)
            for a, b, d, t in route_keys
        })

        test_map = Map(routes=route_map)

        groups = handle_dynamic_request(client_requests, vehicle_routes, test_map)
        self.assertEqual(RouteUpdateGroup(
            updates=[
                VehicleRouteUpdate(
                    id="v1",
                    after_location=Location("c4", 3600 * 24 * 3 + 8 * 3600),
                    updated_locations=[
                        Location("cX", 3600 * 24 * 3 + 8 * 3600 + 300),
                        Location("c5", 3600 * 24 * 3 + 9 * 3600),
                        Location("c6", 3600 * 24 * 3 + 10 * 3600),
                        Location("depot", 3600 * 24 * 3 + 11 * 3600)
                    ],
                    expected_version=1
                )
            ],
            related_requests=client_requests.client_requests,
        ),
            groups
        )

        # apply route update
        result = apply_route_update(vehicle_routes, groups)

        self.assertEqual(RouteUpdateResult(
            vehicle_routes=VehicleRoutes(
                vehicle_routes=[
                    VehicleRoute(
                        state=VehicleState("v1", 0, 0, Location("depot", 0)),
                        locations=Locations([
                            Location("c1", 3600 * 8),
                            Location("c2", 3600 * 9),
                            Location("c3", 3600 * 10),
                            Location("depot", 3600 * 11),
                            Location("c4", 3600 * 24 * 3 + 8 * 3600),
                            Location("cX", 3600 * 24 * 3 + 8 * 3600 + 300),
                            Location("c5", 3600 * 24 * 3 + 9 * 3600),
                            Location("c6", 3600 * 24 * 3 + 10 * 3600),
                            Location("depot", 3600 * 24 * 3 + 11 * 3600)
                        ]),
                        timestamp=vehicle_routes.vehicle_routes[0].timestamp,
                        version=2
                    )
                ]
            ),
            retried_requests=[]  # No requests were retried since the update was successful
        ), result)

    def test_insert_between_final_client_and_depot_no_changes_in_depot_time(self):
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("depot", 0)),
                locations=Locations([
                    Location("c1", 3600),
                    Location("c2", 7200),
                    Location("c3", 10800),
                    Location("depot", 14400)
                ])
            )
        ])

        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("cX", 100, False), 1)
        ])

        groups = handle_dynamic_request(client_requests, vehicle_routes, self.map)
        self.assertEqual(RouteUpdateGroup(
            updates=[
                VehicleRouteUpdate(id='v1',
                                   after_location=Location(id='c3',
                                                           leave_at=10800),
                                   updated_locations=[Location(id='cX',
                                                               leave_at=10920),
                                                      Location(id='depot',
                                                               leave_at=14400)],
                                   expected_version=0)],
            related_requests=[DynamicClientRequest(ClientRequest("cX", 100, False), 1)]), groups)

        # apply route update
        result = apply_route_update(vehicle_routes, groups)
        self.assertEqual(RouteUpdateResult(
            vehicle_routes=VehicleRoutes(
                vehicle_routes=[
                    VehicleRoute(
                        state=VehicleState("v1", 0, 0, Location("depot", 0)),
                        locations=Locations([
                            Location("c1", 3600),
                            Location("c2", 7200),
                            Location("c3", 10800),
                            Location("cX", 10920),
                            Location("depot", 14400)
                        ]),
                        timestamp=vehicle_routes.vehicle_routes[0].timestamp,
                        version=1
                    )
                ]
            ),
            retried_requests=[]  # No requests were retried since the update was successful
        ), result)

    def test_no_valid_insertion_point_for_undefined_location(self):
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("depot", 0)),
                locations=Locations([
                    Location("c1", 3600),
                    Location("c2", 7200),
                    Location("c3", 10800),
                    Location("depot", 14400)
                ])
            )
        ])
        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("unknown", 100, True), 1)
        ])
        groups = handle_dynamic_request(client_requests, vehicle_routes, self.map)
        self.assertEqual(None, groups)

    def test_multiple_insertions_do_not_overlap(self):
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("depot", 0)),
                locations=Locations([
                    Location("c3", 10800),
                    Location("depot", 14400)
                ]),
                version=1
            )
        ])
        self.map.routes.update({
            RouteKey("c3", "cX1"): RouteMetadata(2, 120),
            RouteKey("cX1", "depot"): RouteMetadata(2, 120),
            RouteKey("c3", "cX2"): RouteMetadata(3, 180),
            RouteKey("cX2", "depot"): RouteMetadata(2, 120),
            RouteKey("cX1", "cX2"): RouteMetadata(1, 60),
            RouteKey("cX2", "cX1"): RouteMetadata(1, 60),
            RouteKey("cX1", "c3"): RouteMetadata(2, 120),
            RouteKey("cX2", "c3"): RouteMetadata(3, 180),
            RouteKey("depot", "cX1"): RouteMetadata(2, 120),
            RouteKey("depot", "cX2"): RouteMetadata(3, 180),
        })

        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("cX1", 100, True), 1),
            DynamicClientRequest(ClientRequest("cX2", 110, True), 1)
        ])
        groups = handle_dynamic_request(client_requests, vehicle_routes, self.map)

        self.assertEqual(RouteUpdateGroup(updates=[VehicleRouteUpdate(id='v1',
                                                                      after_location=Location(id='c3',
                                                                                              leave_at=10800),
                                                                      updated_locations=[Location(id='cX1',
                                                                                                  leave_at=10920),
                                                                                         Location(id='cX2',
                                                                                                  leave_at=10980),
                                                                                         Location(id='depot',
                                                                                                  leave_at=14400)],
                                                                      expected_version=1)],
                                          related_requests=[DynamicClientRequest(ClientRequest(c_id='cX1',
                                                                                               r_time=100,
                                                                                               overflow=True), 1),
                                                            DynamicClientRequest(ClientRequest(c_id='cX2',
                                                                                               r_time=110,
                                                                                               overflow=True), 1)]),
                         groups)

    def test_insertion_prefers_lower_distance_trip(self):
        # Define bidirectional route map
        def make_map():
            # c3 -> cX -> depot is lowest distance route
            routes = {
                RouteKey("c3", "cX"): RouteMetadata(distance=2, time=120),
                RouteKey("cX", "depot"): RouteMetadata(distance=2, time=120),
                RouteKey("c3", "depot"): RouteMetadata(distance=5, time=300),
                RouteKey("c4", "cX"): RouteMetadata(distance=10, time=600),
                RouteKey("cX", "c5"): RouteMetadata(distance=10, time=600),
                RouteKey("c4", "c5"): RouteMetadata(distance=15, time=1500),
                RouteKey("c5", "c6"): RouteMetadata(distance=10, time=600),
                RouteKey("c6", "depot"): RouteMetadata(distance=10, time=600),
            }
            # Add reverse directions
            reverse = {RouteKey(k.loc_to, k.loc_from): v for k, v in routes.items()}
            routes.update(reverse)
            return Map(routes=routes)

        map_data = make_map()
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("depot", 0)),
                locations=Locations([
                    Location("c3", 36000),
                    Location("depot", 40000),
                    Location("c4", 200000),
                    Location("c5", 250000),
                    Location("c6", 300000),
                    Location("depot", 350000)
                ])
            )
        ])

        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("cX", 100, True), 1)
        ])

        result = handle_dynamic_request(client_requests, vehicle_routes, map_data)

        self.assertEqual(RouteUpdateGroup(
            updates=[VehicleRouteUpdate(id='v1',
                                        after_location=Location(id='c3',
                                                                leave_at=36000),
                                        updated_locations=[Location(id='cX',
                                                                    leave_at=36120),
                                                           Location(id='depot',
                                                                    leave_at=40000),
                                                           Location(id='c4',
                                                                    leave_at=200000),
                                                           Location(id='c5',
                                                                    leave_at=250000),
                                                           Location(id='c6',
                                                                    leave_at=300000),
                                                           Location(id='depot',
                                                                    leave_at=350000)],
                                        expected_version=0)],
            related_requests=[DynamicClientRequest(ClientRequest(c_id='cX',
                                                                 r_time=100,
                                                                 overflow=True), 1)]), result)

    def test_skips_vehicle_with_at_most_one_future_stop(self):
        vehicle_routes = VehicleRoutes(vehicle_routes=[
            VehicleRoute(
                state=VehicleState("v1", 0, 0, Location("c1", 3600)),
                locations=Locations([Location("depot", 7200)]),
                version=1,
            )
        ])
        client_requests = DynamicClientRequests(client_requests=[
            DynamicClientRequest(ClientRequest("cX", 100, True), 1)
        ])
        self.assertIsNone(handle_dynamic_request(client_requests, vehicle_routes, self.map))


if __name__ == "__main__":
    unittest.main()
