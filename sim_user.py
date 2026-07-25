import os
from typing import List, Dict, Tuple, Optional, Any
from time import time

from datatype import *
from routes_batch import create_batch_weekly_routes, ScheduledRoute
from routes_dynamic import handle_dynamic_request, apply_route_update
from setup import SERVICE_SECONDS, UNLOAD_SECONDS, VEHICLE_TRUNK_CAPACITY, USE_PRETRAINED_BATCH_MODEL, \
    MAX_UNLOADS_PET_TRIP, MAX_VEHICLE_TRIPS, MAX_BATCH_MODEL_COMPUTE_TIME_SEC, TRAIN_BATCH_MODEL_ON_STARTUP, \
    DYNAMIC_ALGORITHM_ENABLED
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


def result_batch_routes_file_name(day: int) -> str:
    return f"result_batch_routes_{day}.txt"


def input_path_batch_routes(day: int) -> str:
    return f"{base_model_path}{result_batch_routes_file_name(day)}"


def read_batch_routes_from_file(path: str) -> List[VehicleRoute]:
    routes: List[VehicleRoute] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            routes.append(VehicleRoute.from_cpn_ms(line))
    return routes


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

dynamic_enabled = DYNAMIC_ALGORITHM_ENABLED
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
        f.write(header + "\n")
        for line in lines:
            f.write(line + "\n")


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


def write_metric_drive_routes_to_file(filename: str, metrics: List[Dict]):
    # METRIC_DRIVE_POINTS: v_id, s_loc, e_loc, s_time, e_time, drive_time, drive_distance
    lines = [
        f"{m['v_id']},{m['s_loc']},{m['e_loc']},{m['s_time']},{m['e_time']},"
        f"{m['drive_time']},{m['drive_distance']}"
        for m in metrics
    ]
    write_list_to_file(
        filename,
        "vehicle_id,start_loc,end_loc,start_time,end_time,drive_time,drive_distance",
        lines,
    )


def write_metric_vehicle_unloads_to_file(filename: str, metrics: List[Dict]):
    # METRIC_VEHICLE_UNLOAD: v_id, dist_trvl, u_time, cap
    lines = [
        f"{m['v_id']},{m['dist_trvl']},{m['u_time']},{m['cap']}"
        for m in metrics
    ]
    write_list_to_file(filename, "vehicle_id,dist_traveled,unload_time,capacity", lines)


def write_metric_client_states_to_file(filename: str, metrics: List[Dict]):
    # metric_client_state = {c_id:STRING, s_time:TIME, cap:INT, full:BOOL, overflow:BOOL}
    lines = [
        f"{m['c_id']},{m['s_time']},{m['cap']},{m['full']},{m['overflow']}"
        for m in metrics
    ]
    write_list_to_file(filename, "client_id,start_time,capacity,full,overflow", lines)


def write_metric_vehicle_states_to_file(filename: str, metrics: List[Dict]):
    # METRIC_VEHICLE_STATE: v_id, loc, event, e_time — CSV column is "time" (CPN IDE contract)
    lines = [
        f"{m['v_id']},{m['loc']},{m['event']},{m['e_time']}"
        for m in metrics
    ]
    write_list_to_file(filename, "vehicle_id,location,event,time", lines)


def write_metric_client_served_to_file(filename: str, metrics: List[Dict]):
    # METRIC_SERVED_CLIENT: v_id, c_id, cap, overflow, done, s_time — CSV uses cap + served_time
    lines = [
        f"{m['v_id']},{m['c_id']},{m['cap']},{m['overflow']},{m['done']},{m['s_time']}"
        for m in metrics
    ]
    write_list_to_file(filename, "vehicle_id,client_id,cap,overflow,done,served_time", lines)


def write_metric_client_requests_to_file(filename: str, metrics: List[Dict]):
    # metric_client_request = {c_id:STRING, r_time:TIME, overflow:BOOL}
    lines = [
        f"{m['c_id']},{m['r_time']},{m['overflow']}"
        for m in metrics
    ]
    write_list_to_file(filename, "client_id,request_time,overflow", lines)


def write_route_update_group_to_file(filename: str, rug: List):
    # This might be more complex, but let's assume rug is a list of something that can be stringified
    lines = [str(x) for x in rug]
    write_list_to_file(filename, "route_update_group", lines)


# ================================================================
# CLEANING AND PARSING HELPERS
# ================================================================

def clean_token(s):
    s = s.strip()
    # Handle multiset: 1`value or value
    if '`' in s:
        s = s.split('`', 1)[1].strip()
    # Handle quotes: "value" or 'value'
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        s = s[1:-1]
    return s

def parse_record_str(val_str):
    # record format: {id="v1",cap=20000,...} or {{id=...}}
    val_str = clean_token(val_str)
    while val_str.startswith('{') and val_str.endswith('}'):
        val_str = val_str[1:-1].strip()
    
    parts = []
    current = ""
    depth = 0
    # simple split by comma considering nested records/lists
    for char in val_str:
        if char == '{' or char == '[': depth += 1
        elif char == '}' or char == ']': depth -= 1
        if char == ',' and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    
    record = {}
    for p in parts:
        p = p.strip()
        if not p: continue
        if '=' in p:
            k, v = p.split('=', 1)
            k = k.strip()
            v = clean_token(v.strip())
            # try to convert to int if possible
            try:
                if not (v.startswith('[') or v.startswith('{')):
                    v = int(v)
            except ValueError:
                pass # keep as string
            record[k] = v
    return record

def parse_client_state_timed_ms(line: str):
    line = line.strip()
    if "@" not in line: return None
    val_str, ts_str = line.split("@", 1)
    return parse_record_str(val_str), int(ts_str)

def parse_client_line(line: str):
    line = line.strip()
    if "@" in line:
        val_str, ts_str = line.split("@", 1)
        return clean_token(val_str), int(ts_str)
    return clean_token(line), 0

def parse_vehicle_id_ms(line: str):
    return parse_client_line(line)

def parse_route_line(line: str):
    line = line.strip()
    if "@" in line:
        val_str, ts_str = line.split("@", 1)
        return parse_record_str(val_str), int(ts_str)
    return parse_record_str(line), 0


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
# CLIENT STATE LOOKUP + PARTITION PARSE
# ================================================================

def find_client_state(cid: str, states: List[Dict]) -> Dict:
    for cs in states:
        if cs["id"] == cid:
            return cs
    raise ValueError(f"Client state not found: {cid}")


def parse_partition_timed_ms(line: str):
    line = line.strip()
    if "@" in line:
        val_str, ts_str = line.split("@", 1)
        return int(clean_token(val_str)), int(clean_token(ts_str))
    return int(clean_token(line)), 0


def parse_dynamic_request_result_line(line: str):
    return parse_client_state_timed_ms(line)


def parse_route_update_result_line(line: str):
    return parse_client_state_timed_ms(line)


# ================================================================
# CONSTANTS AND METRICS
# ================================================================

batch_routes = []