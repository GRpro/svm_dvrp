
import client
import client_service
import unload
import route
import route_diagram
import vehicle
import os

if __name__ == '__main__':
    # metric_folder = 'metric'
    metric_folder = 'ocel'
    client.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, 'metric_client_states.csv'))
    client_service.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, 'metric_client_served.csv'))
    unload.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, 'metric_vehicle_unloads.csv'))
    route.compute(
        path_actual=os.path.join(os.path.pardir, 'simulate', metric_folder, 'metric_vehicle_states.csv'),
        path_expected=os.path.join(os.path.pardir, 'simulate', 'metric', 'metric_vehicle_states_expected.csv'))
    vehicle.compute(os.path.join(os.path.pardir, "simulate", metric_folder, "metric_drive_routes.csv"))
    route_diagram.compute(actual_path=os.path.join(os.path.pardir, "simulate", metric_folder, "metric_vehicle_states.csv"),
                        expected_path=os.path.join(os.path.pardir, "simulate", 'metric', "metric_vehicle_states_expected.csv"))

