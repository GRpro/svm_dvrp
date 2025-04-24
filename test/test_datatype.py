import io

from datatype import VehicleRoutes

print("HELLO")


def test_vehicle_routes_serde():
    data = VehicleRoutes.from_csv_fd(io.StringIO("""vehicle_id,capacity,distance_travelled,current_location,locations
v1,10,1568,depot@135,[c1@200;c2@300;unload@400;depot@500]"""))

    for r in data.vehicle_routes:
        print(r.as_cpn_ms())

    assert data.vehicle_routes[0].as_cpn_ms() == \
    """1`({id="v1",cap=10,dist_trvl=1568,loc={id="depot",leave_at=135}},[{id="c1",leave_at=200},{id="c2",leave_at=300},{id="unload",leave_at=400},{id="depot",leave_at=500}])@0"""


if __name__ == '__main__':
    test_vehicle_routes_serde()