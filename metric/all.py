
import client
import client_service
import unload
import route
import route_diagram
import vehicle
import os

if __name__ == '__main__':
    metric_folder = 'metric'
    # metric_folder = 'ocel'
    client.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, f'metric_client_states_1.csv'))
    client_service.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, f'metric_client_served_1.csv'))
    unload.compute(os.path.join(os.path.pardir, 'simulate', metric_folder, f'metric_vehicle_unloads_1.csv'))
    route.compute(
        path_actual=os.path.join(os.path.pardir, 'simulate', metric_folder, f'metric_vehicle_states_1.csv'),
        path_expected=os.path.join(os.path.pardir, 'simulate', 'metric', f'metric_vehicle_states_expected_1.csv'))
    vehicle.compute(os.path.join(os.path.pardir, "simulate", metric_folder, f"metric_drive_routes_1.csv"))
    route_diagram.compute(actual_path=os.path.join(os.path.pardir, "simulate", metric_folder, f"metric_vehicle_states_1.csv"),
                        expected_path=os.path.join(os.path.pardir, "simulate", 'metric', f"metric_vehicle_states_expected_1.csv"))

