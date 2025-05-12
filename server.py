import csv
import math
from dataclasses import dataclass
from typing import List, Dict, Optional

from datatype import VehicleRoute, VehicleState, Location, ClientRequest, VehicleRoutes, Locations, VehicleRouteUpdate, \
    ClientRequests, VehicleRouteUpdates, Map, RouteKey, DynamicRequestResult

from pyCPN import PyCPN
from pyEncodeDecode import stringEncode, stringDecode
import os

port = 9999
conn = PyCPN()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

def clients_param_file(day: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_clients_{day}.csv")

def vehicles_param_file(day: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_vehicles_{day}.csv")

def dynamic_request_client_requests_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_client_requests.csv")

def dynamic_request_map_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_map.csv")

def dynamic_request_free_vehicles_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_free_vehicles.csv")

def dynamic_request_free_current_routes_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_current_routes.csv")

def dynamic_request_free_pending_routes_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_pending_route_updates.csv")

def result_batch_routes_file_name(day: int) -> str:
    return f"result_batch_routes_day_{day}.txt"

def result_dynamic_request_file_name(current_time: int) -> str:
    return f"result_dynamic_request_day_{current_time}.csv"

def read_vehicle_ids(filename: str) -> List[str]:
    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["vehicle_id"] for row in reader]

def read_client_ids(filename: str) -> List[str]:
    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["client_id"] for row in reader]

def read_client_requests(filename: str) -> List[ClientRequest]:
    with open(filename, newline='') as csvfile:
        return ClientRequests.from_csv_fd(csvfile).client_requests

def read_vehicle_routes(filename: str) -> List[VehicleRoute]:
    with open(filename, newline='') as csvfile:
        return VehicleRoutes.from_csv_fd(csvfile).vehicle_routes

def read_vehicle_route_updates(filename: str) -> List[VehicleRouteUpdate]:
    with open(filename, newline='') as csvfile:
        return VehicleRouteUpdates.from_csv_fd(csvfile).vehicle_route_updates

def read_map_from_csv(filename: str) -> Map:
    with open(filename, newline='') as csvfile:
        return Map.from_csv_fd(csvfile)

def write_output_ms(result_file: str, tokens: List):
    with open(result_file, "w") as f:
        f.writelines(f"{r.as_cpn_ms()}\n" for r in tokens)


from collections import defaultdict

def read_map_data(csv_file_path: str) -> Dict[str, Dict[str, int]]:
    """
    Reads route_states.csv and builds a nested dictionary:
    {from_loc: {to_loc: duration_s}, ...}

    Only the last entry (latest time_s) between two locations is kept.
    """
    map_data = defaultdict(dict)
    latest_time = {}

    with open(csv_file_path, mode='r', newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            from_loc = row['from']
            to_loc = row['to']
            duration_s = int(row['duration_s'])
            time_s = int(row['time_s'])

            # Only update if it's the latest time snapshot
            key = (from_loc, to_loc)
            if key not in latest_time or time_s >= latest_time[key]:
                map_data[from_loc][to_loc] = duration_s
                latest_time[key] = time_s

    return map_data

def create_batch_weekly_routes(day: int,
                              vehicle_max_capacity: int,
                              client_full_capacity: int,
                              client_overflow_capacity: int,
                              current_time: int,
                              start_time: int,
                              end_time: int,
                              client_ids: List[str],
                              vehicle_ids: List[str]) -> VehicleRoutes:
    map_data = read_map_data("route_states.csv")

    daily_window_start = 23 * 3600  # 23:00
    daily_window_end = 6 * 3600     # 06:00 next day
    day_seconds = 86400
    total_seconds = 604800

    service_time = 120
    unload_time = 360
    vehicle_capacity = vehicle_max_capacity

    vehicle_routes = []

    # Assume each client needs ~daily service
    visits_per_week = math.ceil(4000 / 300)
    visits_per_day = math.ceil(visits_per_week / 7)

    for day in range(0, total_seconds, day_seconds):
        for idx, vid in enumerate(vehicle_ids):
            time = day + daily_window_start
            locs = [Location("depot", time)]
            cap_left = vehicle_capacity

            for cid in client_ids:
                # Schedule multiple visits if needed
                for visit in range(visits_per_day):
                    dist = map_data.get("depot", {}).get(cid, 0)
                    time += dist + service_time
                    cap_left -= 300

                    locs.append(Location(cid, time))

                    if cap_left <= 0:
                        # Schedule unload
                        unload_dist = map_data.get(cid, {}).get("unload", 0)
                        time += unload_dist + unload_time
                        locs.append(Location("unload", time))
                        cap_left = vehicle_capacity

            # Finish at unload + depot
            if locs[-1].id != "unload":
                time += map_data.get(locs[-1].id, {}).get("unload", 0) + unload_time
                locs.append(Location("unload", time))
            time += map_data.get("unload", {}).get("depot", 0)
            locs.append(Location("depot", time))

            vr = VehicleRoute(
                state=VehicleState(vid, vehicle_capacity, 0, Location("depot", 0)),
                locations=Locations(locs),
                timestamp=day + daily_window_start
            )
            vehicle_routes.append(vr)

    return VehicleRoutes(vehicle_routes)

def create_batch_weekly_routes_simple(day: int,
                                      vehicle_max_capacity: int,
                                      client_full_capacity: int,
                                      client_overflow_capacity: int,
                                      current_time: int,
                                      start_time: int,
                                      end_time: int,
                                      client_ids: List[str],
                                      vehicle_ids: List[str]) -> VehicleRoutes:
    vehicle_routes = []

    for idx, vid in enumerate(vehicle_ids):
        time = start_time + 2000
        locations = []

        # Assign clients to this vehicle round-robin style
        assigned_clients = [client_ids[i] for i in range(len(client_ids)) if i % len(vehicle_ids) == idx]

        # Build location sequence with +100s increments
        for cid in assigned_clients:
            locations.append(Location(cid, time))
            time += 2000

        # Add unload and depot stops
        locations.append(Location("unload", time))
        time += 2000
        locations.append(Location("depot", time))

        vehicle_route = VehicleRoute(
            VehicleState(
                vehicle_id=vid,
                capacity=vehicle_max_capacity,
                distance_travelled=0,
                current_location=Location("depot", start_time)
            ),
            Locations(locations),
            start_time
        )

        vehicle_routes.append(vehicle_route)

    return VehicleRoutes(vehicle_routes)




def estimate_arrival_time(route: VehicleRoute, client: str, city_map: Map) -> Optional[int]:
    """
    Estimates when the client will be served along the given route.
    Returns the estimated time in seconds or None if client not found.
    """
    current_loc = route.state.current_location
    total_time = 0

    for loc in route.locations.locations:
        key = RouteKey(loc_from=current_loc.id, loc_to=loc.id)
        metadata = city_map.routes.get(key)
        if metadata:
            total_time += metadata.time
        else:
            total_time += 99999  # Large value if unknown

        if loc == client:
            return total_time

        current_loc = loc

    return None  # Client not found


def handle_dynamic_client_request(current_time: int,
                                  client_requests: List[ClientRequest],
                                  city_map: Map,
                                  pending_route_updates: List[VehicleRouteUpdate],
                                  current_routes: List[VehicleRoute],
                                  free_vehicles: List[str]) -> DynamicRequestResult:
    # TODO
    client = client_requests[0].c_id

    MAX_VEHICLE_CAPACITY = 50
    MAX_CLIENT_LOAD = 15
    DEPOT = "depot"
    UNLOAD = "unload"

    # Step 1: Apply route updates to current_routes
    updated_routes: List[VehicleRoute] = []
    for route in current_routes:
        update = next((r for r in pending_route_updates if r.vehicle_id == route.state.vehicle_id), None)
        if update:
            updated_routes.append(VehicleRoute(state=route.state, locations=update.locations))
        else:
            updated_routes.append(route)

    # Step 2: Check if any current route already plans to serve this client soon
    for route in updated_routes:
        eta = estimate_arrival_time(route, client, city_map)
        if eta is not None and eta <= 3600:
            # Already planned within 1 hour
            return DynamicRequestResult(
                ignored_client_requests=client_requests,
                new_routes=[],
                route_updates=pending_route_updates,
                free_vehicles=free_vehicles
            )

    # Step 3: Try to update a nearby active vehicle's route
    closest_vehicle: Optional[VehicleRoute] = None
    closest_distance = float('inf')

    for route in updated_routes:
        last_loc = route.locations[-1].id if route.locations else route.state.current_location
        route_key = RouteKey(loc_from=last_loc, loc_to=client)
        if route_key in city_map.routes:
            dist = city_map.routes[route_key].distance
            if dist < closest_distance and route.state.capacity + MAX_CLIENT_LOAD <= MAX_VEHICLE_CAPACITY:
                closest_distance = dist
                closest_vehicle = route

    if closest_vehicle:
        updated_updates = []
        updated = False
        for update in pending_route_updates:
            if update.vehicle_id == closest_vehicle.state.vehicle_id:
                update.locations.locations.append(Location(client, 0))
                updated = True
            updated_updates.append(update)
        if not updated:
            updated_updates.append(VehicleRouteUpdate(
                vehicle_id=closest_vehicle.state.vehicle_id,
                locations=closest_vehicle.locations + [client]
            ))

        return DynamicRequestResult(
            ignored_client_requests=[],
            new_routes=[],
            route_updates=updated_updates,
            free_vehicles=free_vehicles
        )

    # Step 4: Use a free vehicle if available
    if free_vehicles:
        vehicle_id = free_vehicles[0]
        new_state = VehicleState(vehicle_id=vehicle_id, capacity=MAX_CLIENT_LOAD, distance_travelled=0, current_location=Location(client, 0))
        new_route = VehicleRoute(state=new_state, locations=Locations([Location(DEPOT, 0), Location(client, 0), Location(DEPOT, 0)]))
        return DynamicRequestResult(
            ignored_client_requests=[],
            new_routes=[new_route],
            route_updates=[],
            free_vehicles=free_vehicles[1:]
        )

    # Step 5: No way to serve this client now
    return DynamicRequestResult(
        ignored_client_requests=client_requests,
        new_routes=[],
        route_updates=pending_route_updates,
        free_vehicles=free_vehicles
    )


def server():
    while True:
        print("waiting ...")
        conn.accept(port)
        print("connection established")
        while True:
            command = stringDecode(conn.receive())
            print(f"Received command: {command}")

            if command == 'quit':
                conn.disconnect()
                break
            elif command.startswith('batch_routes'):
                args = command.split(";")

                if len(args) != 8:
                    conn.send(stringEncode(f"invalid command '{command}'"))

                period_number = int(args[1])
                vehicle_max_capacity = int(args[2])
                client_full_capacity = int(args[3])
                client_overflow_capacity = int(args[4])
                current_time = int(args[5])
                start_time = int(args[6])
                end_time = int(args[7])

                vehicle_routes = create_batch_weekly_routes_simple(period_number,
                                                                   vehicle_max_capacity,
                                                                   client_full_capacity,
                                                                   client_overflow_capacity,
                                                      current_time,
                                                      start_time,
                                                      end_time,
                                                      read_client_ids(clients_param_file(period_number)),
                                                      read_vehicle_ids(vehicles_param_file(period_number)))

                file_name = result_batch_routes_file_name(period_number)
                csv_file_name = f"metric_vehicle_states_expected_{period_number}.csv"
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
                result_csv_file = os.path.join(SCRIPT_DIR, "simulate", "metric", csv_file_name)
                with open(result_csv_file, 'w', newline='') as csvfile:
                    vehicle_routes.write_expected_vehicle_states(csvfile)

                write_output_ms(result_file, vehicle_routes.vehicle_routes)

                conn.send(stringEncode(f"{file_name}"))
                print("batch routes creation finished")

            elif command.startswith('dynamic_request'):
                args = command.split(";")

                current_time = int(args[1])

                result = handle_dynamic_client_request(current_time,
                                              read_client_requests(dynamic_request_client_requests_param_file(current_time)),
                                              read_map_from_csv(dynamic_request_map_param_file(current_time)),
                                              read_vehicle_route_updates(dynamic_request_free_pending_routes_param_file(current_time)),
                                              read_vehicle_routes(dynamic_request_free_vehicles_param_file(current_time)),
                                              read_vehicle_ids(dynamic_request_free_vehicles_param_file(current_time))
                                              )

                file_name = result_dynamic_request_file_name(current_time)
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
                write_output_ms(result_file, [result])

                conn.send(stringEncode(f"{file_name}"))
                print("dynamic request handling finished")

            else:
                conn.send(stringEncode(f"unknown command '{command}'"))

if __name__ == "__main__":
   server()
