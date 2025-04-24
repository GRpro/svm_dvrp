import csv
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


def create_batch_daily_routes(day: int,
                              current_time: int,
                              start_time: int,
                              end_time: int,
                              client_ids: List[str],
                              vehicle_ids: List[str]) -> VehicleRoutes:

    vehicle_routes = []
    for idx, vid in enumerate(vehicle_ids):
        locations = [Location(client_ids[i], 0) for i in range(len(client_ids)) if i % len(vehicle_ids) == idx]
        locations.append(Location("unload", 0))
        locations.append(Location("depot", 0))

        vehicle_route = VehicleRoute(
                VehicleState(
                    vehicle_id=vid,
                    capacity=50,
                    distance_travelled=0,
                    current_location=Location("depot", 0)),
                    Locations(locations),
                    start_time)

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

                if len(args) != 5:
                    conn.send(stringEncode(f"invalid command '{command}'"))

                day_number = int(args[1])
                current_time = int(args[2])
                start_time = int(args[3])
                end_time = int(args[4])

                vehicle_routes = create_batch_daily_routes(day_number,
                                                      current_time,
                                                      start_time,
                                                      end_time,
                                                      read_client_ids(clients_param_file(day_number)),
                                                      read_vehicle_ids(vehicles_param_file(day_number)))

                file_name = result_batch_routes_file_name(day_number)
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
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
