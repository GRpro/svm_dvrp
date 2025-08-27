import io
import unittest

from datatype import VehicleRoutes, DynamicRequestResult, ClientRequest, RouteUpdateGroup, VehicleRouteUpdate, Location, \
    DynamicClientRequest


class TestSerde(unittest.TestCase):
    def test_vehicle_routes_serde(self):
        data = VehicleRoutes.from_csv_fd(io.StringIO(
            "vehicle_id,capacity,distance_travelled,current_location,locations\n"
            "v1,10,1568,depot@135,[c1@200;c2@300;unload@400;depot@500]"
        ))

        self.assertEqual(
            '1`({id="v1",cap=10,dist_trvl=1568,loc={id="depot",leave_at=135}},'
            '[{id="c1",leave_at=200},{id="c2",leave_at=300},{id="unload",leave_at=400},'
            '{id="depot",leave_at=500}])@0',
            data.vehicle_routes[0].as_cpn_ms()
        )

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
            '{v_id="v1",after_loc={id="c1",leave_at=100},new_locs=[{id="c2",leave_at=200},{id="depot",leave_at=300}],expected_version=1},'
            '{v_id="v2",after_loc={id="c3",leave_at=100},new_locs=[{id="c4",leave_at=400},{id="depot",leave_at=500}],expected_version=2}'
            '],'
            'related_requests=[({c_id="c3",r_time=100,overflow=true},1),({c_id="c4",r_time=100,overflow=false},2)]}]'
            '}',
            data.as_cpn_ms()
        )

if __name__ == "__main__":
    unittest.main()