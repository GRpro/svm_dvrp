import os
from typing import List, Dict, Tuple, Optional, Any
from time import time

from datatype import VehicleRoute, ClientRequest, VehicleRoutes, ClientRequests, Map, \
    DynamicRequestResult, DynamicClientRequest, DynamicClientRequests, RouteUpdateGroup, ClientContract, \
    VehicleContracts, ClientContracts, CollectionWindows, VehicleContract, CollectionWindow, RouteStates, \
    ClientContractWindow
from routes_batch import create_batch_weekly_routes, ScheduledRoute
from routes_dynamic import handle_dynamic_request, apply_route_update
from setup import SERVICE_SECONDS, UNLOAD_SECONDS, VEHICLE_TRUNK_CAPACITY, USE_PRETRAINED_BATCH_MODEL, \
    MAX_UNLOADS_PET_TRIP, MAX_VEHICLE_TRIPS, MAX_BATCH_MODEL_COMPUTE_TIME_SEC, TRAIN_BATCH_MODEL_ON_STARTUP
from validation import validate_routes


# ================================================================
# PATH CONFIGURATION
# ================================================================

base_path = "/Users/grygorii/PycharmProjects/svm_dvrp/simulate/"
base_model_path = base_path + "model/"
base_metric_path = base_path + "metric/"

input_path_clients = base_path + "clients.txt"
input_path_vehicles = base_path + "vehicles.txt"
input_path_map_partitions = base_path + "route_states_partitions.txt"


def input_path_map(partition: int) -> str:
    return f"{base_path}route_states_{partition}.txt"


input_path_client_state_partitions = base_path + "client_states_partitions.txt"


def input_path_client_states(partition: int) -> str:
    return f"{base_path}client_states_{partition}.txt"


# ================================================================
# OUTPUT PATHS
# ================================================================

def output_path_stats_model_routes_completed(day: int) -> str:
    return f"{base_model_path}stats_model_routes_completed_day_{day}.csv"


def output_path_stats_drive_vehicle_routes(day: int) -> str:
    return f"{base_model_path}stats_drive_vehicle_routes_day_{day}.csv"


def output_path_batch_model_param_clients(day: int) -> str:
    return f"{base_model_path}param_batch_clients_{day}.csv"


def output_path_batch_model_param_vehicles(day: int) -> str:
    return f"{base_model_path}param_batch_vehicles_{day}.csv"


def output_path_dynamic_request_param_client_requests(t: int) -> str:
    return f"{base_model_path}param_dynamic_request_{t}_client_requests.csv"


def output_path_dynamic_request_param_map(t: int) -> str:
    return f"{base_model_path}param_dynamic_request_{t}_map.csv"


def output_path_dynamic_request_param_free_vehicles(t: int) -> str:
    return f"{base_model_path}param_dynamic_request_{t}_free_vehicles.csv"


def output_path_dynamic_request_param_current_routes(t: int) -> str:
    return f"{base_model_path}param_dynamic_request_{t}_current_routes.csv"


def output_path_metric_drive_routes(period: int) -> str:
    return f"{base_metric_path}metric_drive_routes_{period}.csv"


def output_path_metric_vehicle_unloads(period: int) -> str:
    return f"{base_metric_path}metric_vehicle_unloads_{period}.csv"


def output_path_metric_client_requests(period: int) -> str:
    return f"{base_metric_path}metric_client_requests_{period}.csv"


def output_path_metric_client_requests_sensor(period: int) -> str:
    return f"{base_metric_path}metric_client_requests_sensor_{period}.csv"


def output_path_metric_client_served(period: int) -> str:
    return f"{base_metric_path}metric_client_served_{period}.csv"


def output_path_metric_client_states(period: int) -> str:
    return f"{base_metric_path}metric_client_states_{period}.csv"


def output_path_metric_vehicle_states(period: int) -> str:
    return f"{base_metric_path}metric_vehicle_states_{period}.csv"


def output_path_apply_route_update_route_group_update_param_file(t: int) -> str:
    return f"{base_model_path}param_apply_route_update_{t}_route_group_update.csv"


# ================================================================
# CONSTANTS
# ================================================================

dynamic_enabled = True
vehicle_cap_max = 20000
client_cap_overflow = 5000
client_cap_full = 4000
sensor_measure_period = 3600

P_HIGH_0 = 100
P_HIGH_1 = 200
P_HIGH_2 = 300
P_HIGH_3 = 400
P_NORMAL = 1000
P_LOW = 10000


# ================================================================
# HELPERS
# ================================================================

def client_already_scheduled(c_id: str, vehicle_routes: List[Tuple[Dict, List, int]]) -> bool:
    # Check if ANY route already contains this client.
    for (_, clients, _) in vehicle_routes:
        if any(x["id"] == c_id for x in clients):
            return True
    return False


def find_route(routes: List[Dict], from_loc: str, to_loc: str) -> Dict:
    # Return route dict or an empty default route.
    for r in routes:
        if r["from"] == from_loc and r["to"] == to_loc:
            return r
    return {"from": "", "to": "", "e_time": 0, "e_dist": 0}


def update_client_states(fill_update: Dict, states: List[Dict]) -> Tuple[List[Dict], Dict]:
    # Update or insert client state.
    updated_states = []
    updated_client = None

    for cs in states:
        if cs["id"] == fill_update["id"]:
            new_cap = cs["cap"] + fill_update["cap"]
            updated_client = {"id": cs["id"], "cap": new_cap}
            updated_states.append(updated_client)
        else:
            updated_states.append(cs)

    if updated_client is None:
        updated_states.append(fill_update)
        updated_client = fill_update

    return updated_states, updated_client


def location_to_string(l: Dict) -> str:
    return f"{l['id']}@{l['leave_at']}"


def update_route_map(route: Dict, routes: List[Dict]) -> List[Dict]:
    # Replace or append a route
    new = []
    replaced = False
    for r in routes:
        if r["from"] == route["from"] and r["to"] == route["to"]:
            new.append(route)
            replaced = True
        else:
            new.append(r)
    if not replaced:
        new.append(route)
    return new


# ================================================================
# FILE WRITERS
# ================================================================

def write_list_to_file(filename: str, header: str, lines: List[str]):
    with open(filename, "w", encoding="utf-8") as f:
        f.write(header + "\\n")
        for line in lines:
            f.write(line + "\\n")


def write_clients_to_file(filename: str, clients: List[str]):
    write_list_to_file(filename, "client_id", clients)


def write_vehicles_to_file(filename: str, vehicles: List[str]):
    write_list_to_file(filename, "vehicle_id", vehicles)


def write_client_requests_to_file(filename: str, requests: List[Dict]):
    lines = [
        f"{cr['c_id']},{cr['r_time']},{cr['overflow']}"
        for cr in requests
    ]
    write_list_to_file(filename, "client_id,request_time,overflow", lines)


def write_dynamic_client_requests_to_file(filename: str, requests: List[Tuple[Dict, int]]):
    lines = [
        f"{cr[0]['c_id']},{cr[0]['r_time']},{cr[0]['overflow']},{cr[1]}"
        for cr in requests
    ]
    write_list_to_file(filename, "client_id,request_time,overflow,attempt", lines)


def write_map_to_file(filename: str, routes: List[Dict]):
    lines = [
        f"{rt['from']},{rt['to']},{rt['e_time']},{rt['e_dist']}"
        for rt in routes
    ]
    write_list_to_file(filename, "from,to,e_time,e_dist", lines)


# ================================================================
# CURRENT ROUTES HELPERS
# ================================================================

def current_routes_upsert(routes: List, route):
    vehicle_id = route[0]["id"]
    return [route] + [r for r in routes if r[0]["id"] != vehicle_id]


def current_routes_remove(routes: List, v_id: str):
    return [r for r in routes if r[0]["id"] != v_id]


def current_routes_find(routes: List, v_id: str):
    for r in routes:
        if r[0]["id"] == v_id:
            return r
    raise ValueError("Route not found")


# ================================================================
# METRIC FILE WRITERS (DRIVE POINTS, UNLOADS, CLIENTS, VEHICLES)
# ================================================================

def write_vehicle_routes_to_file(filename: str, vrs: List):
    lines = []
    for (vs, locs, version) in vrs:
        loc_string = ";".join(location_to_string(l) for l in locs)
        line = f"{vs['id']},{vs['cap']},{vs['dist_trvl']}," \
               f"{location_to_string(vs['loc'])},[{loc_string}],{version}"
        lines.append(line)
    header = "vehicle_id,capacity,distance_travelled,current_location,locations,version"
    write_list_to_file(filename, header, lines)


# ================================================================
# DELAY + CLIENT STATE LOOKUP
# ================================================================

def delay_at_location(route, current_time: int):
    leave_at = route[0]["loc"]["leave_at"]
    return max(leave_at, current_time)


def find_client_state(cid: str, states: List[Dict]) -> Dict:
    for cs in states:
        if cs["id"] == cid:
            return cs
    raise ValueError(f"Client state not found: {cid}")


def input_path_client_states(partition: int) -> str:
    # TODO
    pass


def parse_client_state_timed_ms(line: str):
    # TODO
    pass


def parse_partition_timed_ms(line: str):
    # TODO
    pass


def parse_vehicle_route_line(line: str):
    # TODO: replace with real parser that outputs one VEHICLE_ROUTE token
    # Common approach: CSV/JSON; or your "ms" encoding.
    # For now we keep raw string token (won't simulate correctly until parsed).
    return line


def parse_client_line(line: str):
    # TODO
    pass


def parse_vehicle_id_ms(line: str):
    # TODO
    pass


current_period = 1