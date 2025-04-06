import csv
from dataclasses import dataclass
from typing import List, Dict, Optional

from pyCPN import PyCPN
from pyEncodeDecode import stringEncode, stringDecode
import json
import os

port = 9999
conn = PyCPN()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

def clients_param_file(day: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_clients_{day}.csv")

def vehicles_param_file(day: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_vehicles_{day}.csv")

def dynamic_request_map_param_file(current_time: int, client_id: str) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_{client_id}_map.csv")

def dynamic_request_free_vehicles_param_file(current_time: int, client_id: str) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_{client_id}_free_vehicles.csv")

def dynamic_request_free_current_routes_param_file(current_time: int, client_id: str) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_{client_id}_current_routes.csv")

def dynamic_request_free_pending_routes_param_file(current_time: int, client_id: str) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_{client_id}_pending_route_updates.csv")

@dataclass
class VehicleRoutePlan:
    vehicle_id: str
    cap: int
    dist_trvl: int
    loc: str
    points: List[str]
    start_time: int

    def as_cpn_ms(self):
        return f'1`({{id="{self.vehicle_id}",cap={self.cap},dist_trvl={self.dist_trvl},loc="{self.loc}"}},{json.dumps(self.points, separators=(",", ":"))})@{self.start_time}'

# @dataclass
# class ClientId:
# 	client_id: str
#
# @dataclass
# class VehicleId:
# 	vehicle_id: str




def result_batch_routes_file_name(day: int) -> str:
    return f"result_batch_routes_day_{day}.txt"

def result_dynamic_request_file_name(current_time: int, client: str) -> str:
    return f"result_dynamic_request_day_{current_time}_{client}.csv"

def read_vehicle_ids(filename: str) -> List[str]:
    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["vehicle_id"] for row in reader]

def read_client_ids(filename: str) -> List[str]:
    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["client_id"] for row in reader]



def write_output_ms(result_file: str, tokens):
    with open(result_file, "w") as f:
        f.writelines(f"{r.as_cpn_ms()}\n" for r in tokens)


def create_batch_daily_routes(day: int,
                              current_time: int,
                              start_time: int,
                              end_time: int,
                              client_ids: List[str],
                              vehicle_ids: List[str]) -> str:
    file_name = result_batch_routes_file_name(day)
    result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)

    def distribute_clients(vehicle_ids, clients, start_time: int):
        """Distribute clients among vehicles in a round-robin fashion."""
        return [VehicleRoutePlan(
            vehicle_id=vid,
            cap=50,
            dist_trvl=0,
            loc="depot",
            points=[clients[i] for i in range(len(clients)) if i % len(vehicle_ids) == idx],
            start_time=start_time
        )
            for idx, vid in enumerate(vehicle_ids)]

    routes = distribute_clients(vehicle_ids, client_ids, start_time)
    write_output_ms(result_file, routes)
    return file_name



@dataclass
class VehicleState:
    vehicle_id: str
    capacity: int
    distance_travelled: int
    last_location: str

    def as_cpn(self):
        return (
            f'{{id="{self.vehicle_id}",cap={self.capacity},'
            f'dist_trvl={self.distance_travelled},loc="{self.last_location}"}}'
        )

@dataclass
class VehicleRoute:
    state: VehicleState
    locations: List[str]

    def as_cpn(self):
        locs_str = "[" + ",".join(f'"{loc}"' for loc in self.locations) + "]"
        return f'({self.state.as_cpn()},{locs_str})'



def parse_clients_list(raw: str) -> List[str]:
    # Remove brackets and split by comma
    stripped = raw.strip()[1:-1]  # removes '[' and ']'
    return [c.strip() for c in stripped.split(";") if c.strip()]

def read_vehicle_routes(filename: str) -> List[VehicleRoute]:
    vehicle_routes: List[VehicleRoute] = []

    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            state = VehicleState(
                vehicle_id=row["vehicle_id"],
                capacity=int(row["capacity"]),
                distance_travelled=int(row["distance_travelled"]),
                last_location=row["location"]
            )
            locations = parse_clients_list(row["clients"])
            vehicle_routes.append(VehicleRoute(state=state, locations=locations))

    return vehicle_routes


@dataclass
class VehicleRouteUpdate:
    vehicle_id: str
    locations: List[str]

    def as_cpn(self):
        locs_str = "[" + ",".join(f'"{loc}"' for loc in self.locations) + "]"
        return f'{{id="{self.vehicle_id}",clients={locs_str}}}'

def read_vehicle_route_updates(filename: str) -> List[VehicleRouteUpdate]:
    updates: List[VehicleRouteUpdate] = []

    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            update = VehicleRouteUpdate(
                vehicle_id=row["vehicle_id"],
                locations=parse_clients_list(row["clients"])
            )
            updates.append(update)

    return updates

# colset DYNAMIC_REQUEST_RESULT = record ignored_clients: CLIENTS * free_vehicles: VEHICLE_IDS * route_updates: VEHICLE_ROUTE_UPDATES * new_routes: VEHICLE_ROUTES;
@dataclass
class DynamicRequestResult:
    ignored_clients: List[str]
    new_routes: List[VehicleRoute]
    route_updates: List[VehicleRouteUpdate]
    free_vehicles: List[str]

    def as_cpn_ms(self) -> str:
        ignored_str = "[" + ",".join(f'"{c}"' for c in self.ignored_clients) + "]"
        free_str = "[" + ",".join(f'"{v}"' for v in self.free_vehicles) + "]"
        updates_str = "[" + ",".join(u.as_cpn() for u in self.route_updates) + "]"
        new_routes_str = "[" + ",".join(r.as_cpn() for r in self.new_routes) + "]"

        return (
            '1`{'
            f'ignored_clients={ignored_str},'
            f'free_vehicles={free_str},'
            f'route_updates={updates_str},'
            f'new_routes={new_routes_str}'
            '}'
        )


@dataclass(frozen=True)
class RouteKey:
    loc_from: str
    loc_to: str

@dataclass
class RouteMetadata:
    distance: int
    time: int

@dataclass
class Map:
    routes: Dict[RouteKey, RouteMetadata]


def read_map_from_csv(filename: str) -> Map:
    routes: Dict[RouteKey, RouteMetadata] = {}

    with open(filename, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            key = RouteKey(loc_from=row["from"], loc_to=row["to"])
            metadata = RouteMetadata(
                time=int(row["e_time"]),
                distance=int(row["e_dist"])
            )
            routes[key] = metadata

    return Map(routes=routes)


def estimate_arrival_time(route: VehicleRoute, client: str, city_map: Map) -> Optional[int]:
    """
    Estimates when the client will be served along the given route.
    Returns the estimated time in seconds or None if client not found.
    """
    current_loc = route.state.last_location
    total_time = 0

    for loc in route.locations:
        key = RouteKey(loc_from=current_loc, loc_to=loc)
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
                                  client: str,
                                  city_map: Map,
                                  pending_route_updates: List[VehicleRouteUpdate],
                                  current_routes: List[VehicleRoute],
                                  free_vehicles: List[str]) -> DynamicRequestResult:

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
                ignored_clients=[client],
                new_routes=[],
                route_updates=pending_route_updates,
                free_vehicles=free_vehicles
            )

    # Step 3: Try to update a nearby active vehicle's route
    closest_vehicle: Optional[VehicleRoute] = None
    closest_distance = float('inf')

    for route in updated_routes:
        last_loc = route.locations[-1] if route.locations else route.state.last_location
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
                update.locations.append(client)
                updated = True
            updated_updates.append(update)
        if not updated:
            updated_updates.append(VehicleRouteUpdate(
                vehicle_id=closest_vehicle.state.vehicle_id,
                locations=closest_vehicle.locations + [client]
            ))

        return DynamicRequestResult(
            ignored_clients=[],
            new_routes=[],
            route_updates=updated_updates,
            free_vehicles=free_vehicles
        )

    # Step 4: Use a free vehicle if available
    if free_vehicles:
        vehicle_id = free_vehicles[0]
        new_state = VehicleState(vehicle_id=vehicle_id, capacity=MAX_CLIENT_LOAD, distance_travelled=0, last_location=client)
        new_route = VehicleRoute(state=new_state, locations=[DEPOT, client])
        return DynamicRequestResult(
            ignored_clients=[],
            new_routes=[new_route],
            route_updates=[],
            free_vehicles=free_vehicles[1:]
        )

    # Step 5: No way to serve this client now
    return DynamicRequestResult(
        ignored_clients=[client],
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

                file_name = create_batch_daily_routes(day_number,
                                                      current_time,
                                                      start_time,
                                                      end_time,
                                                      read_client_ids(clients_param_file(day_number)),
                                                      read_vehicle_ids(vehicles_param_file(day_number)))
                conn.send(stringEncode(f"{file_name}"))
                print("batch routes finished")

            elif command.startswith('dynamic_request'):
                args = command.split(";")

                current_time = int(args[1])
                client = args[2]

                result = handle_dynamic_client_request(current_time,
                                              client,
                                              read_map_from_csv(dynamic_request_map_param_file(current_time, client)),
                                              read_vehicle_route_updates(dynamic_request_free_pending_routes_param_file(current_time, client)),
                                              read_vehicle_routes(dynamic_request_free_vehicles_param_file(current_time, client)),
                                              read_vehicle_ids(dynamic_request_free_vehicles_param_file(current_time, client))
                                              )

                file_name = result_dynamic_request_file_name(current_time, client)
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
                write_output_ms(result_file, [result])

                conn.send(stringEncode(f"{file_name}"))
                print("dynamic request finished")

            else:
                conn.send(stringEncode(f"unknown command '{command}'"))

if __name__ == "__main__":
   server()
