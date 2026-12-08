import io
import unittest

from common.datatype import VehicleRoutes, DynamicRequestResult, ClientRequest, RouteUpdateGroup, VehicleRouteUpdate, Location, \
    DynamicClientRequest, RouteUpdateResult, VehicleRoute, VehicleState, Locations


class TestSerde(unittest.TestCase):

    def test_vehicle_routes_serde(self):
        data = VehicleRoutes.from_csv_fd(io.StringIO(
            "vehicle_id,capacity,distance_travelled,current_location,locations,version\n"
            "v1,10,1568,depot@135,[c1@200;c2@300;unload@400;depot@500],1"
        ))

        self.assertEqual(
            '1`({id="v1",cap=10,dist_trvl=1568,loc={id="depot",leave_at=135}},'
            '[{id="c1",leave_at=200},{id="c2",leave_at=300},{id="unload",leave_at=400},'
            '{id="depot",leave_at=500}],1)@0',
            data.vehicle_routes[0].as_cpn_ms()
        )

    def test_vehicle_route_from_cpn_ms_round_trip(self):
        original = (
            '1`({id="v1",cap=10,dist_trvl=1568,loc={id="depot",leave_at=135}},'
            '[{id="c1",leave_at=200},{id="c2",leave_at=300},{id="unload",leave_at=400},'
            '{id="depot",leave_at=500}],1)@0'
        )
        route = VehicleRoute.from_cpn_ms(original)
        self.assertEqual("v1", route.state.vehicle_id)
        self.assertEqual(4, len(route.locations.locations))
        self.assertEqual(1, route.version)
        self.assertEqual(original, route.as_cpn_ms())

    def test_vehicle_route_from_cpn_ms_invalid_line(self):
        with self.assertRaises(ValueError):
            VehicleRoute.from_cpn_ms("")
        with self.assertRaises(ValueError):
            VehicleRoute.from_cpn_ms("not-a-route")

    def test_dynamic_request_result_serialize(self):
        data = DynamicRequestResult(
            ignored_client_requests=[DynamicClientRequest(ClientRequest("c1", 100, True),1), DynamicClientRequest(ClientRequest("c2", 200, True),2)],
            route_update_group=None
        )
        self.assertEqual(
            '1`{ignored_requests=[({c_id="c1",r_time=100,overflow=true},1),({c_id="c2",r_time=200,overflow=true},2)],route_updates=[]}',
            data.as_cpn_ms()
        )

        data = DynamicRequestResult(
            ignored_client_requests=[],
            route_update_group=RouteUpdateGroup(
                updates=[VehicleRouteUpdate(
                    id="v1",
                    after_location=Location(id="c1", leave_at=100),
                    updated_locations=[
                        Location(id="c2", leave_at=200),
                        Location(id="depot", leave_at=300),
                    ],
                    expected_version=1
                ), VehicleRouteUpdate(
                    id="v2",
                    after_location=Location(id="c3", leave_at=100),
                    updated_locations=[
                        Location(id="c4", leave_at=400),
                        Location(id="depot", leave_at=500),
                    ],
                    expected_version=2
                )],
                related_requests=[
                    DynamicClientRequest(
                        client_request=ClientRequest("c3", 100, True),
                        attempt=1
                    ),
                    DynamicClientRequest(
                        client_request=ClientRequest("c4", 100, False),
                        attempt=2
                    ),
                ]
            )
        )

        self.assertEqual(
            '1`{'
            'ignored_requests=[],'
            'route_updates=[{route_updates=['
            '{v_id="v1",after_loc={id="c1",leave_at=100},updated_locs=[{id="c2",leave_at=200},{id="depot",leave_at=300}],expected_version=1},'
            '{v_id="v2",after_loc={id="c3",leave_at=100},updated_locs=[{id="c4",leave_at=400},{id="depot",leave_at=500}],expected_version=2}'
            '],'
            'related_requests=[({c_id="c3",r_time=100,overflow=true},1),({c_id="c4",r_time=100,overflow=false},2)]}]'
            '}',
            data.as_cpn_ms()
        )

    def test_route_update_group_serde(self):
        data = RouteUpdateGroup.from_csv_fd(io.StringIO(
            "vehicle_id,after_location,updated_locations,expected_version,"
            "related_client_id,related_request_time,related_overflow,related_attempt\n"
            "v1,c1@100,[c2@200;depot@300],1,c3,100,true,1\n"
            "v2,c3@100,[c4@400;depot@500],2,c4,100,false,2\n"
        ))

        self.assertEqual(RouteUpdateGroup(
            updates=[
                VehicleRouteUpdate(
                    id="v1",
                    after_location=Location(id="c1", leave_at=100),
                    updated_locations=[
                        Location(id="c2", leave_at=200),
                        Location(id="depot", leave_at=300),
                    ],
                    expected_version=1
                ),
                VehicleRouteUpdate(
                    id="v2",
                    after_location=Location(id="c3", leave_at=100),
                    updated_locations=[
                        Location(id="c4", leave_at=400),
                        Location(id="depot", leave_at=500),
                    ],
                    expected_version=2
                )
            ],
            related_requests=[
                DynamicClientRequest(
                    client_request=ClientRequest("c3", 100, True),
                    attempt=1
                ),
                DynamicClientRequest(
                    client_request=ClientRequest("c4", 100, False),
                    attempt=2
                ),
            ]
        ), data)

        self.assertEqual(2, len(data.updates))
        self.assertEqual(2, len(data.related_requests))

        self.assertEqual(
            '{route_updates=['
            '{v_id="v1",after_loc={id="c1",leave_at=100},updated_locs=[{id="c2",leave_at=200},{id="depot",leave_at=300}],expected_version=1},'
            '{v_id="v2",after_loc={id="c3",leave_at=100},updated_locs=[{id="c4",leave_at=400},{id="depot",leave_at=500}],expected_version=2}'
            '],'
            'related_requests=[({c_id="c3",r_time=100,overflow=true},1),({c_id="c4",r_time=100,overflow=false},2)]}'
            ,
            data.as_cpn()
        )

    def test_route_update_result_serialize(self):
        data = RouteUpdateResult(
            vehicle_routes=VehicleRoutes(
                vehicle_routes=[
                    VehicleRoute(
                        state=VehicleState("v1", 100, 100, Location("c1", 3600)),
                        locations=Locations([
                            Location("c2", 7200),
                            Location("depot", 10800)
                        ]),
                        timestamp=100,
                        version=2
                    )
                ]
            ),
            retried_requests=[DynamicClientRequest(ClientRequest("cX", 0, True),2)]
        )

        self.assertEqual(
            '1`([({id="v1",cap=100,dist_trvl=100,loc={id="c1",leave_at=3600}},[{id="c2",leave_at=7200},{id="depot",leave_at=10800}],2)],[({c_id="cX",r_time=0,overflow=true},2)])',
            data.as_cpn_ms()
        )

if __name__ == "__main__":
    unittest.main()