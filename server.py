import csv
import hashlib
import os
import time
from typing import List, Dict

from datatype import VehicleRoute, ClientRequest, VehicleRoutes, ClientRequests, Map, \
    DynamicRequestResult, DynamicClientRequest, DynamicClientRequests, RouteUpdateGroup, ClientContract, \
    VehicleContracts, ClientContracts, CollectionWindows, VehicleContract, CollectionWindow, RouteStates, \
    ClientContractWindow
from pyCPN import PyCPN
from pyEncodeDecode import stringEncode, stringDecode
from routes_batch import create_batch_weekly_routes, ScheduledRoute
from routes_dynamic import handle_dynamic_request, apply_route_update
from setup import SERVICE_SECONDS, UNLOAD_SECONDS, VEHICLE_TRUNK_CAPACITY, USE_PRETRAINED_BATCH_MODEL, \
    MAX_UNLOADS_PET_TRIP, MAX_VEHICLE_TRIPS, MAX_BATCH_MODEL_COMPUTE_TIME_SEC, TRAIN_BATCH_MODEL_ON_STARTUP
from validation import validate_routes

port = 9999
conn = PyCPN()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def clients_param_file(period: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_clients_{period}.csv")


def vehicles_param_file(period: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_vehicles_{period}.csv")


def dynamic_request_client_requests_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_client_requests.csv")


def dynamic_request_map_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_map.csv")


def apply_route_update_route_group_update_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model",
                        f"param_apply_route_update_{current_time}_route_group_update.csv")


def dynamic_request_current_routes_param_file(current_time: int) -> str:
    return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_dynamic_request_{current_time}_current_routes.csv")


def result_batch_routes_file_name(day: int) -> str:
    return f"result_batch_routes_{day}.txt"


def result_dynamic_request_file_name(current_time: int) -> str:
    return f"result_dynamic_request_{current_time}.csv"


def result_update_routes_file_name(current_time: int) -> str:
    return f"result_update_routes_{current_time}.csv"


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


def read_dynamic_client_requests(filename: str) -> List[DynamicClientRequest]:
    with open(filename, newline='') as csvfile:
        return DynamicClientRequests.from_csv_fd(csvfile).client_requests


def read_vehicle_routes(filename: str) -> List[VehicleRoute]:
    with open(filename, newline='') as csvfile:
        return VehicleRoutes.from_csv_fd(csvfile).vehicle_routes


def read_route_update_group(filename: str) -> RouteUpdateGroup:
    with open(filename, newline='') as csvfile:
        return RouteUpdateGroup.from_csv_fd(csvfile)


def read_map_from_csv(filename: str) -> Map:
    with open(filename, newline='') as csvfile:
        return Map.from_csv_fd(csvfile)


def write_output_ms(result_file: str, tokens: List):
    with open(result_file, "w") as f:
        f.writelines(f"{r.as_cpn_ms()}\n" for r in tokens)


def handle_dynamic_client_request(
        period_number,
        vehicle_max_capacity,
        client_full_capacity,
        client_overflow_capacity,
        current_time,
        client_requests: List[DynamicClientRequest],
        city_map: Map,
        current_routes: List[VehicleRoute]) -> DynamicRequestResult:
    result = handle_dynamic_request(DynamicClientRequests(client_requests),
                                    VehicleRoutes(current_routes),
                                    city_map)

    if result is None:
        return DynamicRequestResult(
            ignored_client_requests=[DynamicClientRequest(r.client_request, r.attempt + 1) for r in client_requests],
            route_update_group=None
        )
    else:
        return DynamicRequestResult(
            ignored_client_requests=[],
            route_update_group=result
        )


def log_time():
    def decorator(func):
        def wrapper(*args, **kwargs):
            start_time = time.time()
            try:
                result = func(*args, **kwargs)
                return result
            finally:
                end_time = time.time()
                elapsed_time = end_time - start_time
                print(f"Function '{func.__name__}' executed in {elapsed_time:.2f} seconds")

        return wrapper

    return decorator


@log_time()
def create_vrp_batch_routes(file_name: str,
                            period_number: int,
                            client_contracts: List[ClientContract],
                            vehicle_contracts: List[VehicleContract],
                            collection_windows: List[CollectionWindow],
                            route_states: Dict[int, Map]) -> List[ScheduledRoute]:
    scheduled_routes = create_batch_weekly_routes(
        client_contracts=client_contracts,
        vehicle_contracts=vehicle_contracts,
        maps=route_states,
        service_client_sec=SERVICE_SECONDS,
        unload_sec=UNLOAD_SECONDS,
        time_grid_step_sec=3600,  # 1 hour
        max_unload_copies_per_period=MAX_UNLOADS_PET_TRIP,
        unload_fixed_penalty=0,
        min_load_ratio_at_unload=0.1,
        scheduling_windows=list(map(lambda window: (window.start_time, window.end_time,), collection_windows)),
        fixed_snapshot_time=None,
        max_periods_per_vehicle=MAX_VEHICLE_TRIPS,
        max_time_sec=MAX_BATCH_MODEL_COMPUTE_TIME_SEC
    )

    validate_routes(routes=scheduled_routes,
                    client_contracts=client_contracts,
                    vehicle_contracts=vehicle_contracts,
                    service_client_sec=SERVICE_SECONDS,
                    unload_op_sec=UNLOAD_SECONDS,
                    scheduling_windows=collection_windows)

    vehicle_routes = VehicleRoutes([sr.to_vehicle_route() for sr in scheduled_routes])
    csv_file_name = f"metric_vehicle_states_expected_{period_number}.csv"
    result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
    result_csv_file = os.path.join(SCRIPT_DIR, "simulate", "metric", csv_file_name)
    with open(result_csv_file, 'w', newline='') as csvfile:
        vehicle_routes.write_expected_vehicle_states(csvfile)

    write_output_ms(result_file, vehicle_routes.vehicle_routes)

    return scheduled_routes


def server(client_contracts: List[ClientContract],
           vehicle_contracts: List[VehicleContract],
           collection_windows: List[CollectionWindow],
           route_states: Dict[int, Map]):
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

                file_name = result_batch_routes_file_name(period_number)

                if not USE_PRETRAINED_BATCH_MODEL:
                    client_ids = set(read_client_ids(clients_param_file(period_number)))
                    client_contracts = list(filter(lambda cc: cc.client_id in client_ids, client_contracts))
                    vehicle_ids = set(read_vehicle_ids(vehicles_param_file(period_number)))
                    vehicle_contracts = list(filter(lambda vc: vc.vehicle_id in vehicle_ids, vehicle_contracts))

                    create_vrp_batch_routes(file_name=file_name,
                                            period_number=period_number,
                                            client_contracts=client_contracts,
                                            vehicle_contracts=vehicle_contracts,
                                            collection_windows=collection_windows,
                                            route_states=route_states)

                conn.send(stringEncode(f"{file_name}"))
                print("batch routes creation finished")

            elif command.startswith('dynamic_request'):
                args = command.split(";")

                if len(args) != 6:
                    conn.send(stringEncode(f"invalid command '{command}'"))

                period_number = int(args[1])
                vehicle_max_capacity = int(args[2])
                client_full_capacity = int(args[3])
                client_overflow_capacity = int(args[4])
                current_time = int(args[5])

                result = handle_dynamic_client_request(
                    period_number,
                    vehicle_max_capacity,
                    client_full_capacity,
                    client_overflow_capacity,
                    current_time,
                    read_dynamic_client_requests(dynamic_request_client_requests_param_file(current_time)),
                    read_map_from_csv(dynamic_request_map_param_file(current_time)),
                    read_vehicle_routes(dynamic_request_current_routes_param_file(current_time))
                )

                file_name = result_dynamic_request_file_name(current_time)
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
                write_output_ms(result_file, [result])

                conn.send(stringEncode(f"{file_name}"))
                print("dynamic request handling finished")

            elif command.startswith('apply_route_update'):
                args = command.split(";")
                if len(args) != 2:
                    conn.send(stringEncode(f"invalid command '{command}'"))

                current_time = args[1]

                vehicle_routes = read_vehicle_routes(dynamic_request_current_routes_param_file(current_time))
                route_update_group = read_route_update_group(
                    apply_route_update_route_group_update_param_file(current_time))
                # map = read_map_from_csv(dynamic_request_map_param_file(current_time))

                result = apply_route_update(VehicleRoutes(vehicle_routes), route_update_group)

                file_name = result_update_routes_file_name(current_time)
                result_file = os.path.join(SCRIPT_DIR, "simulate", "model", file_name)
                write_output_ms(result_file, [result])

                conn.send(stringEncode(f"{file_name}"))
                print("apply route update handling finished")
            else:
                conn.send(stringEncode(f"unknown command '{command}'"))


def init_collection_windows(out_path: str):
    H = 3600
    windows = []
    # Day 1: [0, 8h)
    windows.append((0, 8 * H))

    # Days 2..7:
    # 2nd window: [22h, 24h + 8h)
    # 3rd window: [24h + 22h, 24h + 24h + 8h)
    # ...
    start = 22 * H
    end = 24 * H + 8 * H
    for _ in range(6):  # windows 2..7
        windows.append((start, end))
        start += 24 * H
        end += 24 * H

    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["start_time", "end_time"])
        w.writerows(windows)


def init_client_contracts(out_path: str, client_ids: List[str]) -> List[ClientContract]:
    DAY = 24 * 60 * 60
    WEEK = 7 * DAY

    def _stable_day_seed(client_id: str) -> int:
        """Stable 0..6 day seed from client_id (independent of Python hash randomization)."""
        h = hashlib.sha1(client_id.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big") % 7

    def _distributed_days(start_day: int, k_days: int) -> List[int]:
        """
        Pick k distinct days in 0..6 starting at start_day, spaced about evenly.
        Uses step ≈ round(7/k).
        """
        step = max(1, round(7 / k_days))
        chosen = []
        seen = set()
        i = 0
        while len(chosen) < k_days and i < 20:  # hard cap to be safe
            d = (start_day + i * step) % 7
            if d not in seen:
                chosen.append(d)
                seen.add(d)
            i += 1
        # If rounding caused duplicates and we didn’t fill, sweep forward by +1 until filled.
        j = 0
        while len(chosen) < k_days:
            d = (start_day + j) % 7
            if d not in seen:
                chosen.append(d)
                seen.add(d)
            j += 1
        return sorted(chosen)

    def make_weekly_contracts_two_per_day_four_days(
            clients: List[str],
            capacity_per_collection: int,
            week_start_epoch: int = 0,
    ) -> List[ClientContract]:
        """
        For each client:
          - choose 4 distinct days in the week (deterministically from client_id),
          - add a full-day window [00:00, 24:00) for each chosen day,
          - set num_collections=2 in each window.
        """
        out: List[ClientContract] = []
        for cid in clients:
            start_day = _stable_day_seed(cid)
            days = _distributed_days(start_day, k_days=4)
            windows = [
                ClientContractWindow(
                    start_time=week_start_epoch + d * DAY,
                    end_time=week_start_epoch + (d + 1) * DAY,
                    num_collections=2,
                )
                for d in days
            ]
            out.append(ClientContract(
                client_id=cid,
                collection_windows=windows,
                capacity_per_collection=capacity_per_collection,
            ))
        return out

    client_contracts = ClientContracts(make_weekly_contracts_two_per_day_four_days(client_ids, 4000))
    with open(out_path, "w", newline="") as f:
        client_contracts.to_csv_fd(f)

    return client_contracts.contracts


def get_client_ids(locations_file: str) -> List[str]:
    with open(locations_file, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["name"] for row in reader if row["name"] != "depot" and row["name"] != "unload"]


if __name__ == "__main__":

    client_ids = get_client_ids(os.path.join(SCRIPT_DIR, "locations.csv"))

    with open(os.path.join(SCRIPT_DIR, "simulate", "inputs", "vehicle_contracts.csv"), newline='') as csvfile:
        vehicle_contracts = VehicleContracts.from_csv_fd(csvfile, VEHICLE_TRUNK_CAPACITY)

    init_client_contracts(os.path.join(SCRIPT_DIR, "simulate", "inputs", "client_contracts.csv"), client_ids)
    with open(os.path.join(SCRIPT_DIR, "simulate", "inputs", "client_contracts.csv"), newline='') as csvfile:
        client_contracts = ClientContracts.from_csv_fd(csvfile)

    init_collection_windows(os.path.join(SCRIPT_DIR, "simulate", "inputs", "collection_windows.csv"))
    with open(os.path.join(SCRIPT_DIR, "simulate", "inputs", "collection_windows.csv"), newline='') as csvfile:
        collection_windows = CollectionWindows.from_csv_fd(csvfile)

    with open(os.path.join(SCRIPT_DIR, "route_states.csv"), newline='') as csvfile:
        route_states = RouteStates.from_csv_fd(csvfile)

    if TRAIN_BATCH_MODEL_ON_STARTUP:
        # pretrain routes on start
        period_number = 1
        file_name = result_batch_routes_file_name(period_number)
        scheduled_routes = create_vrp_batch_routes(file_name=file_name,
                                                   period_number=period_number,
                                                   client_contracts=client_contracts.contracts,
                                                   vehicle_contracts=vehicle_contracts.vehicle_contracts,
                                                   collection_windows=collection_windows.collection_windows,
                                                   route_states=route_states.route_states)

    server(client_contracts.contracts, vehicle_contracts.vehicle_contracts, collection_windows.collection_windows,
           route_states.route_states)
