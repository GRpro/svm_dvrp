"""VRP timed CPN — Streamlit entrypoint and net builder."""

from __future__ import annotations

import sys
from pathlib import Path

# Streamlit puts this file's directory on sys.path, not the repo root.
# Domain modules (datatype, sim_user, …) live one level up.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from typing import Dict
import os
import csv

from cpnpy.simulation.simu import simulate_until_deadlock
from cpnpy.visualization.streamlit import CPNStreamlitVisualizer, SimulationRuntime

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import EvaluationContext, CPN, Marking, Place, Transition, Arc, Token

from datatype import (
    ClientContracts,
    ClientRequest,
    CollectionWindows,
    DynamicClientRequest,
    DynamicClientRequests,
    Location,
    Locations,
    Map,
    RouteKey,
    RouteMetadata,
    RouteStates,
    RouteUpdateGroup,
    VehicleContracts,
    VehicleRoute,
    VehicleRoutes,
    VehicleRouteUpdate,
    VehicleState,
    get_client_ids,
    init_client_contracts,
    init_collection_windows,
)
from routes_batch import create_batch_weekly_routes
from routes_dynamic import apply_route_update, handle_dynamic_request
from setup import (
    MAX_BATCH_MODEL_COMPUTE_TIME_SEC,
    MAX_UNLOADS_PET_TRIP,
    MAX_VEHICLE_TRIPS,
    SERVICE_SECONDS,
    UNLOAD_SECONDS,
    USE_PRETRAINED_BATCH_MODEL,
    VEHICLE_TRUNK_CAPACITY,
)
from sim_user import (
    P_HIGH_0,
    P_HIGH_1,
    P_HIGH_2,
    P_HIGH_3,
    P_LOW,
    P_NORMAL,
    client_cap_full,
    client_cap_overflow,
    dynamic_enabled,
    find_client_state,
    find_route,
    input_path_batch_routes,
    input_path_client_states,
    input_path_clients,
    input_path_map,
    input_path_vehicles,
    output_path_batch_model_param_clients,
    output_path_batch_model_param_vehicles,
    output_path_metric_client_served,
    output_path_metric_client_states,
    output_path_metric_drive_routes,
    output_path_metric_vehicle_states,
    output_path_metric_vehicle_unloads,
    parse_client_line,
    parse_client_state_timed_ms,
    parse_partition_timed_ms,
    parse_route_line,
    parse_vehicle_id_ms,
    read_batch_routes_from_file,
    sensor_measure_period,
    update_client_states,
    update_route_map,
    vehicle_cap_max,
    write_clients_to_file,
    write_metric_client_served_to_file,
    write_metric_client_states_to_file,
    write_metric_drive_routes_to_file,
    write_metric_vehicle_states_to_file,
    write_metric_vehicle_unloads_to_file,
    write_vehicles_to_file,
)
from swmdcvrptw import cpn_tokens


def build_net(user_code):
    # Bind adapter helpers as locals so nested actions close over them
    # (cpnpy rebinds action __globals__ to EvaluationContext.env).
    vehicle_route_product_token = cpn_tokens.vehicle_route_product_token
    vehicle_route_product_parts = cpn_tokens.vehicle_route_product_parts
    dynamic_client_request_product_token = cpn_tokens.dynamic_client_request_product_token
    dynamic_client_request_product_parts = cpn_tokens.dynamic_client_request_product_parts
    tokens_to_vehicle_routes = cpn_tokens.tokens_to_vehicle_routes
    vehicle_routes_to_tokens = cpn_tokens.vehicle_routes_to_tokens
    vehicle_routes_to_timed_tokens = cpn_tokens.vehicle_routes_to_timed_tokens
    dcr_to_token = cpn_tokens.dcr_to_token
    current_routes_remove = cpn_tokens.current_routes_remove
    current_routes_find = cpn_tokens.current_routes_find
    current_routes_upsert = cpn_tokens.current_routes_upsert
    delay_at_location = cpn_tokens.delay_at_location

    cs_definitions = """
    colset UNIT = unit;
    colset BOOL = bool;
    colset INT = int;
    colset INTINF = intinf;
    colset TIME = time;
    colset REAL = real;
    colset STRING = string;
    colset E = int;
    colset TOKEN = INT timed;
    colset CLIENT = STRING timed;
    colset VEHICLE_CAPACITY = intinf;
    colset LOCATION = record id:STRING * leave_at: TIME;
    colset LOCATIONS = list LOCATION;
    colset VEHICLE_ID = STRING timed;
    colset VEHICLE_IDS = list VEHICLE_ID timed;
    colset VEHICLE_STATE = record id:VEHICLE_ID * cap:VEHICLE_CAPACITY * dist_trvl:INT * loc:LOCATION timed;
    colset VEHICLE_STATES = list VEHICLE_STATE timed;
    colset CLIENTS = list CLIENT timed;
    colset CLIENT_CAPACITY = intinf;
    colset CLIENT_STATE = record id:STRING * cap:CLIENT_CAPACITY timed;
    colset CLIENT_STATES = list CLIENT_STATE;
    colset VEHICLE_ROUTE = product VEHICLE_STATE * LOCATIONS * INT timed;
    colset VEHICLE_ROUTES = list VEHICLE_ROUTE;
    colset VEHICLE_TRVL = product VEHICLE_STATE * LOCATION timed;
    colset VEHICLE_TRVLS = list VEHICLE_TRVL;
    colset DYN_ROUTE_CREATE = record free_vehicles: VEHICLE_IDS * vrs: VEHICLE_ROUTES * is_ignored: BOOL timed;
    colset VEHICLE_DRIVE = record served_c:CLIENT_STATES * free_vehicle:VEHICLE_STATES * unload_vehicle:VEHICLE_STATES * c_req:CLIENTS * vrs:VEHICLE_ROUTES * c_sts: CLIENT_STATES timed;
    colset AVAILABLE_VEHICLE = product VEHICLE_STATE * VEHICLE_ROUTES timed;
    colset ROUTE = record from:STRING * to:STRING * e_time:TIME * e_dist:INT timed;
    colset CLIENT_REQUEST = record c_id: CLIENT * r_time: TIME * overflow: BOOL;
    colset CLIENT_REQUESTS = list CLIENT_REQUEST;
    colset ROUTES = list ROUTE;
    colset SERVED_CLIENT = record v_id: VEHICLE_ID * c_id: CLIENT * cap: INTINF * overflow: BOOL * done: BOOL;
    colset SERVED_CLIENTS = list SERVED_CLIENT;
    colset DRIVE_STATE = record served_c:SERVED_CLIENTS * free_vehicle:VEHICLE_STATES * unload_vehicle:VEHICLE_STATES * c_req:CLIENT_REQUESTS * vrs:VEHICLE_ROUTES * s_loc: STRING * e_loc: STRING * s_time:TIME * e_time:TIME * dist: INT * c_sts: CLIENT_STATES;
    colset MODEL_META_BATCH = record day: INT * v_ids: VEHICLE_IDS;
    colset DYNAMIC_CLIENT_REQUEST = product CLIENT_REQUEST * INT timed;
    colset DYNAMIC_CLIENT_REQUESTS = list DYNAMIC_CLIENT_REQUEST;
    colset VEHICLE_ROUTE_UPDATE = record v_id: VEHICLE_ID * after_loc: LOCATION * updated_locs: LOCATIONS * expected_version: INT;
    colset VEHICLE_ROUTE_UPDATES = list VEHICLE_ROUTE_UPDATE;
    colset ROUTE_UPDATE_GROUP = record route_updates: VEHICLE_ROUTE_UPDATES * related_requests: DYNAMIC_CLIENT_REQUESTS timed;
    colset ROUTE_UPDATE_GROUPS = list ROUTE_UPDATE_GROUP;
    colset DYNAMIC_REQUEST_RESULT = record ignored_requests: DYNAMIC_CLIENT_REQUESTS * route_updates: ROUTE_UPDATE_GROUPS;
    colset ROUTE_UPDATE_RESULT = product VEHICLE_ROUTES * DYNAMIC_CLIENT_REQUESTS;
    colset PARTITION = time timed;
    colset METRIC_DRIVE_POINTS = record v_id: VEHICLE_ID * s_loc: STRING * e_loc: STRING * s_time: TIME * e_time: TIME * drive_time: TIME * drive_distance: INT;
    colset METRIC_DRIVE_ROUTE = list METRIC_DRIVE_POINTS;
    colset METRIC_VEHICLE_UNLOAD = record v_id: VEHICLE_ID * dist_trvl: INT * u_time: TIME * cap: VEHICLE_CAPACITY;
    colset METRIC_VEHICLE_UNLOADS = list METRIC_VEHICLE_UNLOAD;
    colset METRIC_CLIENT_REQUEST = record c_id: CLIENT * r_time: TIME * overflow: BOOL;
    colset METRIC_CLIENT_REQUESTS = list METRIC_CLIENT_REQUEST;
    colset METRIC_SERVED_CLIENT = record v_id: VEHICLE_ID * c_id: CLIENT * cap: CLIENT_CAPACITY * overflow: BOOL * done: BOOL * s_time: TIME;
    colset METRIC_SERVED_CLIENTS = list METRIC_SERVED_CLIENT;
    colset METRIC_CLIENT_STATE = record c_id: CLIENT * s_time: TIME * cap: INTINF * full: BOOL * overflow: BOOL;
    colset METRIC_CLIENT_STATES = list METRIC_CLIENT_STATE;
    colset METRIC_VEHICLE_STATE = record v_id: VEHICLE_ID * loc: STRING * event: STRING * e_time: TIME;
    colset METRIC_VEHICLE_STATES = list METRIC_VEHICLE_STATE;
    """
    parser = ColorSetParser()

    colorsets = parser.parse_definitions(cs_definitions)

    # Path Configuration (ensure absolute paths)
    PROJECT_ROOT = Path(__file__).resolve().parents[1]

    # Load and initialize data structures
    loc_file = os.path.join(PROJECT_ROOT, "locations.csv")
    client_ids = get_client_ids(loc_file)

    v_contracts_file = os.path.join(PROJECT_ROOT, "simulate", "inputs", "vehicle_contracts.csv")
    with open(v_contracts_file, newline='') as csvfile:
        vc_obj = VehicleContracts.from_csv_fd(csvfile, VEHICLE_TRUNK_CAPACITY)
        loaded_vehicle_contracts = vc_obj.vehicle_contracts

    c_contracts_file = os.path.join(PROJECT_ROOT, "simulate", "inputs", "client_contracts.csv")
    init_client_contracts(c_contracts_file, client_ids)
    with open(c_contracts_file, newline='') as csvfile:
        cc_obj = ClientContracts.from_csv_fd(csvfile)
        loaded_client_contracts = cc_obj.contracts

    c_windows_file = os.path.join(PROJECT_ROOT, "simulate", "inputs", "collection_windows.csv")
    init_collection_windows(c_windows_file)
    with open(c_windows_file, newline='') as csvfile:
        cw_obj = CollectionWindows.from_csv_fd(csvfile)
        loaded_collection_windows = cw_obj.collection_windows

    r_states_file = os.path.join(PROJECT_ROOT, "route_states.csv")
    with open(r_states_file, newline='') as csvfile:
        rs_obj = RouteStates.from_csv_fd(csvfile)
        loaded_route_states = rs_obj.route_states

    # Reference data on the user module; sim-run metrics live on list-token places.
    user_code.loaded_client_contracts = loaded_client_contracts
    user_code.loaded_vehicle_contracts = loaded_vehicle_contracts
    user_code.loaded_collection_windows = loaded_collection_windows
    user_code.loaded_route_states = loaded_route_states

    context = EvaluationContext(user_code=user_code)
    context.env["Token"] = Token
    global_marking = context.install_global_marking()

    cpn = CPN()
    marking = Marking()

    # load_definitions_from_xml(cpn)

    place_objs: Dict[str, Place] = {}
    trans_objs: Dict[str, Transition] = {}

    place_objs['main.FreeVehicle'] = Place('main.FreeVehicle', colorsets['VEHICLE_ID'])
    cpn.add_place(place_objs['main.FreeVehicle'])
    place_objs['main.ClientRequest'] = Place('main.ClientRequest', colorsets['CLIENT_REQUEST'])
    cpn.add_place(place_objs['main.ClientRequest'])
    place_objs['main.AvailableVehicles'] = Place('main.AvailableVehicles', colorsets['VEHICLE_IDS'])
    cpn.add_place(place_objs['main.AvailableVehicles'])
    place_objs['main.AvailableClients'] = Place('main.AvailableClients', colorsets['CLIENTS'])
    cpn.add_place(place_objs['main.AvailableClients'])
    place_objs['main.ClientStates'] = Place('main.ClientStates', colorsets['CLIENT_STATES'])
    cpn.add_place(place_objs['main.ClientStates'])
    place_objs['main.RegisteredClients'] = Place('main.RegisteredClients', colorsets['CLIENT'])
    cpn.add_place(place_objs['main.RegisteredClients'])
    place_objs['main.RegisteredVehicles'] = Place('main.RegisteredVehicles', colorsets['VEHICLE_ID'])
    cpn.add_place(place_objs['main.RegisteredVehicles'])
    place_objs['main.ClientStateUpdate'] = Place('main.ClientStateUpdate', colorsets['CLIENT_STATE'])
    cpn.add_place(place_objs['main.ClientStateUpdate'])
    place_objs['main.Map'] = Place('main.Map', colorsets['ROUTES'])
    cpn.add_place(place_objs['main.Map'])
    place_objs['main.Route'] = Place('main.Route', colorsets['ROUTE'])
    cpn.add_place(place_objs['main.Route'])
    place_objs['main.ModelMeta'] = Place('main.ModelMeta', colorsets['MODEL_META_BATCH'])
    cpn.add_place(place_objs['main.ModelMeta'])
    place_objs['main.BatchTrainEnabled'] = Place('main.BatchTrainEnabled', colorsets['E'])
    cpn.add_place(place_objs['main.BatchTrainEnabled'])
    place_objs['main.DynamicRequestEnabled'] = Place('main.DynamicRequestEnabled', colorsets['E'])
    cpn.add_place(place_objs['main.DynamicRequestEnabled'])
    place_objs['main.SensorScheduler'] = Place('main.SensorScheduler', colorsets['CLIENT'])
    cpn.add_place(place_objs['main.SensorScheduler'])
    place_objs['main.CurrentRoutes'] = Place('main.CurrentRoutes', colorsets['VEHICLE_ROUTES'])
    cpn.add_place(place_objs['main.CurrentRoutes'])
    # Untimed VEHICLE_ROUTES holder while Apply is pending (wall-clock stays on timed VEHICLE_ROUTE).
    place_objs['dynamic_algorithm.PendingCurrentRoutes'] = Place(
        'dynamic_algorithm.PendingCurrentRoutes', colorsets['VEHICLE_ROUTES']
    )
    cpn.add_place(place_objs['dynamic_algorithm.PendingCurrentRoutes'])
    place_objs['main.PendingVehicleRoute'] = Place('main.PendingVehicleRoute', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['main.PendingVehicleRoute'])
    # Period metric collectors: one list token each (CurrentRoutes pattern).
    place_objs['metrics.DriveRoute'] = Place('metrics.DriveRoute', colorsets['METRIC_DRIVE_ROUTE'])
    cpn.add_place(place_objs['metrics.DriveRoute'])
    place_objs['metrics.VehicleUnloads'] = Place(
        'metrics.VehicleUnloads', colorsets['METRIC_VEHICLE_UNLOADS']
    )
    cpn.add_place(place_objs['metrics.VehicleUnloads'])
    place_objs['metrics.ClientStates'] = Place('metrics.ClientStates', colorsets['METRIC_CLIENT_STATES'])
    cpn.add_place(place_objs['metrics.ClientStates'])
    place_objs['metrics.VehicleStates'] = Place(
        'metrics.VehicleStates', colorsets['METRIC_VEHICLE_STATES']
    )
    cpn.add_place(place_objs['metrics.VehicleStates'])
    place_objs['metrics.ClientServed'] = Place('metrics.ClientServed', colorsets['METRIC_SERVED_CLIENTS'])
    cpn.add_place(place_objs['metrics.ClientServed'])
    place_objs['metrics.ClientRequestSensor'] = Place(
        'metrics.ClientRequestSensor', colorsets['METRIC_CLIENT_REQUESTS']
    )
    cpn.add_place(place_objs['metrics.ClientRequestSensor'])
    place_objs['metrics.ClientRequest'] = Place(
        'metrics.ClientRequest', colorsets['METRIC_CLIENT_REQUESTS']
    )
    cpn.add_place(place_objs['metrics.ClientRequest'])
    place_objs['metrics.HandledDynamicRequests'] = Place(
        'metrics.HandledDynamicRequests', colorsets['METRIC_CLIENT_REQUESTS']
    )
    cpn.add_place(place_objs['metrics.HandledDynamicRequests'])
    place_objs['init_client_states.Init'] = Place('init_client_states.Init', colorsets['E'])
    cpn.add_place(place_objs['init_client_states.Init'])
    place_objs['init_client_states.Partitions'] = Place('init_client_states.Partitions', colorsets['PARTITION'])
    cpn.add_place(place_objs['init_client_states.Partitions'])
    place_objs['execute_route.FinishedRoute'] = Place('execute_route.FinishedRoute', colorsets['VEHICLE_STATE'])
    cpn.add_place(place_objs['execute_route.FinishedRoute'])
    place_objs['execute_route.Driving'] = Place('execute_route.Driving', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Driving'])
    place_objs['execute_route.Unloading'] = Place('execute_route.Unloading', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Unloading'])
    place_objs['execute_route.Serving'] = Place('execute_route.Serving', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Serving'])
    place_objs['execute_route.FinishedRoutes'] = Place('execute_route.FinishedRoutes', colorsets['TOKEN'])
    cpn.add_place(place_objs['execute_route.FinishedRoutes'])
    place_objs['execute_route.ServedClient'] = Place('execute_route.ServedClient', colorsets['CLIENT'])
    cpn.add_place(place_objs['execute_route.ServedClient'])
    place_objs['execute_route.Depot'] = Place('execute_route.Depot', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Depot'])
    place_objs['execute_route.Waiting'] = Place('execute_route.Waiting', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Waiting'])
    place_objs['execute_route.Metric_VR'] = Place('execute_route.Metric_VR', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Metric_VR'])
    place_objs['execute_route.Metric_SC'] = Place('execute_route.Metric_SC', colorsets['SERVED_CLIENT'])
    cpn.add_place(place_objs['execute_route.Metric_SC'])
    place_objs['dynamic_algorithm.RouteUpdateGroup'] = Place('dynamic_algorithm.RouteUpdateGroup',
                                                             colorsets['ROUTE_UPDATE_GROUP'])
    cpn.add_place(place_objs['dynamic_algorithm.RouteUpdateGroup'])
    place_objs['dynamic_algorithm.InProgress'] = Place('dynamic_algorithm.InProgress',
                                                       colorsets['DYNAMIC_CLIENT_REQUEST'])
    cpn.add_place(place_objs['dynamic_algorithm.InProgress'])
    place_objs['dynamic_algorithm.IgnoredUnableToHandle'] = Place('dynamic_algorithm.IgnoredUnableToHandle',
                                                                  colorsets['DYNAMIC_CLIENT_REQUEST'])
    cpn.add_place(place_objs['dynamic_algorithm.IgnoredUnableToHandle'])
    place_objs['dynamic_algorithm.IgnoredAttemptsExceeded'] = Place('dynamic_algorithm.IgnoredAttemptsExceeded',
                                                                    colorsets['DYNAMIC_CLIENT_REQUEST'])
    cpn.add_place(place_objs['dynamic_algorithm.IgnoredAttemptsExceeded'])
    place_objs['init_route_states.Partitions'] = Place('init_route_states.Partitions', colorsets['PARTITION'])
    cpn.add_place(place_objs['init_route_states.Partitions'])
    place_objs['init_route_states.Init'] = Place('init_route_states.Init', colorsets['E'])
    cpn.add_place(place_objs['init_route_states.Init'])
    place_objs['init_clients.Init'] = Place('init_clients.Init', colorsets['E'])
    cpn.add_place(place_objs['init_clients.Init'])
    place_objs['init_vehicles.Init'] = Place('init_vehicles.Init', colorsets['E'])
    cpn.add_place(place_objs['init_vehicles.Init'])
    place_objs['scheduler.PeriodBegin'] = Place('scheduler.PeriodBegin', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.PeriodBegin'])
    place_objs['scheduler.ThisPeriod'] = Place('scheduler.ThisPeriod', colorsets['E'])
    cpn.add_place(place_objs['scheduler.ThisPeriod'])
    place_objs['scheduler.DynamicRequestPermit'] = Place('scheduler.DynamicRequestPermit', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.DynamicRequestPermit'])
    place_objs['scheduler.Period'] = Place('scheduler.Period', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.Period'])
    place_objs['scheduler.BatchTrainPermit'] = Place('scheduler.BatchTrainPermit', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.BatchTrainPermit'])
    place_objs['scheduler.DisableToken'] = Place('scheduler.DisableToken', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.DisableToken'])
    place_objs['scheduler.PeriodEndToken'] = Place('scheduler.PeriodEndToken', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.PeriodEndToken'])
    place_objs['scheduler.PeriodCompleted'] = Place('scheduler.PeriodCompleted', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.PeriodCompleted'])
    trans_objs['main.AddVehicle'] = Transition(name='main.AddVehicle', guard=None, variables=['v_id', 'v_ids'],
                                               action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.AddVehicle'])
    trans_objs['main.AddClient'] = Transition(name='main.AddClient', guard=None, variables=['c_sts', 'cs', 'c'],
                                              action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.AddClient'])
    def action_set_state(inp, out):
        c_st = inp.c_st
        c_sts = inp.c_sts
        new_client_states, updated_state = update_client_states(c_st, c_sts)
        is_full = updated_state["cap"] >= client_cap_full
        is_overflow = updated_state["cap"] >= client_cap_overflow

        metric = {
            "c_id": updated_state["id"],
            "s_time": global_marking.time,
            "cap": updated_state["cap"],
            "full": is_full,
            "overflow": is_overflow,
        }
        out.m_cstate = list(inp.m_cstate) + [metric]
        out.cs_new = new_client_states

    trans_objs['main.SetState'] = Transition(name='main.SetState', guard=None,
                                             variables=['c_st', 'c_sts', 'm_cstate'],
                                             action=action_set_state,
                                             priority=P_HIGH_2,
                                             transition_delay=0)
    cpn.add_transition(trans_objs['main.SetState'])
    def action_merge_requests(inp, out):
        cr = inp.cr
        cr1 = inp.cr1
        min_r_time = cr["r_time"] if cr["r_time"] < cr1["r_time"] else cr1["r_time"]
        merged_overflow = bool(cr["overflow"]) or bool(cr1["overflow"])

        out.cr2 = {
            "c_id": cr["c_id"],
            "r_time": min_r_time,
            "overflow": merged_overflow,
        }

    trans_objs['main.MergeRequests'] = Transition(name='main.MergeRequests', guard='cr["c_id"] == cr1["c_id"]',
                                                  variables=['cr', 'cr1'],
                                                  action=action_merge_requests,
                                                  priority=P_HIGH_1,
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['main.MergeRequests'])
    trans_objs['main.UpdateRoute'] = Transition(name='main.UpdateRoute', guard=None, variables=['rt', 'rts'],
                                                action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.UpdateRoute'])
    def action_metric(inp, out):
        cr = inp.cr
        metric = {
            "c_id": cr["c_id"],
            "r_time": cr["r_time"],
            "overflow": cr["overflow"],
        }
        out.m_sensor = list(inp.m_sensor) + [metric]

    trans_objs['main.Metric'] = Transition(name='main.Metric',
                                           guard=(
                                               'all(not (m["c_id"] == cr["c_id"] and m["r_time"] >= cr["r_time"]) '
                                               'for m in m_sensor)'
                                           ),
                                           variables=['cr', 'm_sensor'],
                                           action=action_metric,
                                           priority=P_HIGH_1,
                                           transition_delay=0)
    cpn.add_transition(trans_objs['main.Metric'])
    def action_measure(inp, out):
        out.c_st = find_client_state(inp.c, inp.c_sts)

    trans_objs['main.Measure'] = Transition(name='main.Measure', guard='dynamic_enabled', variables=['c_sts', 'c'],
                                             action=action_measure,
                                             priority=P_HIGH_1,
                                             transition_delay=0)
    cpn.add_transition(trans_objs['main.Measure'])
    def action_load(inp, out):
        filename = input_path_client_states(inp.client_state_partition)
        data = []
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_client_state_timed_ms(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.c0 = data

    trans_objs['init_client_states.Load'] = Transition(name='init_client_states.Load', guard=None,
                                                       variables=['client_state_partition'],
                                                       action=action_load,
                                                       priority=P_HIGH_0,
                                                       transition_delay=0)
    cpn.add_transition(trans_objs['init_client_states.Load'])
    def action_load_partitions(inp, out):
        data = []
        with open(input_path_client_state_partitions, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_partition_timed_ms(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.csp0 = data

    trans_objs['init_client_states.LoadPartitions'] = Transition(name='init_client_states.LoadPartitions', guard=None,
                                                                 variables=['i'],
                                                                 action=action_load_partitions,
                                                                 priority=P_HIGH_0,
                                                                 transition_delay=0)
    cpn.add_transition(trans_objs['init_client_states.LoadPartitions'])
    def action_start_route(inp, out):
        out.r1 = inp.r
        out.vrs1 = current_routes_upsert(inp.vrs, inp.r)
        out.t = global_marking.time

    trans_objs['execute_route.StartRoute'] = Transition(name='execute_route.StartRoute',
                                                        guard='v_id == r["_$1"]["id"]',
                                                        variables=['v_id', 'r', 'vrs', 'rts'],
                                                        action=action_start_route,
                                                        priority=P_HIGH_2,
                                                        transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.StartRoute'])
    def action_serve(inp, out):
        r = inp.r
        c_sts = inp.c_sts
        vehicle, clients, ver = vehicle_route_product_parts(r)

        # metric: finished_drive
        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "finished_drive",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]

        # current client/location id
        c = vehicle["loc"]["id"]

        # find client state in list
        client_state = find_client_state(c, c_sts)
        client_cap = client_state["cap"]
        overflow = client_state["cap"] >= client_cap_overflow

        unload_loc = {"id": "unload", "leave_at": 0}

        if client_cap > vehicle["cap"]:
            # vehicle empties on this client
            zeroed_vehicle = {
                "id": vehicle["id"],
                "cap": 0,
                "dist_trvl": vehicle["dist_trvl"],
                "loc": vehicle["loc"],
            }
            c_st_update = {
                "id": client_state["id"],
                "cap": -vehicle["cap"],
            }

            # ensure "unload" is first in next locations if not already
            if (not clients) or (clients[0]["id"] != "unload"):
                next_locs = [unload_loc] + clients
            else:
                next_locs = clients

            served_client = {
                "v_id": vehicle["id"],
                "c_id": client_state["id"],
                "cap": vehicle["cap"],
                "overflow": overflow,
                "done": False,
            }

            r1 = vehicle_route_product_token(zeroed_vehicle, next_locs, ver)

        else:
            # vehicle capacity reduced by full client amount
            reduced_vehicle = {
                "id": vehicle["id"],
                "cap": vehicle["cap"] - client_cap,
                "dist_trvl": vehicle["dist_trvl"],
                "loc": vehicle["loc"],
            }
            c_st_update = {
                "id": client_state["id"],
                "cap": -client_cap,
            }

            # if no more clients and still has remaining capacity => go unload
            if (not clients) and (reduced_vehicle["cap"] < vehicle_cap_max):
                next_locs = [unload_loc]
            else:
                next_locs = clients

            served_client = {
                "v_id": vehicle["id"],
                "c_id": client_state["id"],
                "cap": client_cap,
                "overflow": overflow,
                "done": True,
            }

            r1 = vehicle_route_product_token(reduced_vehicle, next_locs, ver)

        # output variables
        out.served_client = served_client
        out.r1 = r1
        out.vrs1 = current_routes_upsert(inp.vrs, r1)
        out.c_st = c_st_update
        out.t = SERVICE_SECONDS

    trans_objs['execute_route.Serve'] = Transition(name='execute_route.Serve',
                                                   guard='r["_$1"]["loc"]["id"] not in ("depot", "unload")',
                                                   variables=['r', 'c_sts', 'vrs', 'm_vstate'],
                                                   action=action_serve,
                                                   priority=P_NORMAL,
                                                   transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Serve'])
    trans_objs['execute_route.CancelPendingClient'] = Transition(name='execute_route.CancelPendingClient',
                                                                  guard='c == cr["c_id"]',
                                                                  variables=['c', 'cr'],
                                                                  action=None,
                                                                  priority=P_HIGH_3,
                                                                  transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.CancelPendingClient'])
    def action_finish_vehicle_route(inp, out):
        v = inp.v
        mm_batch = inp.mm_batch
        out.mm_batch1 = {
            "day": mm_batch["day"],
            "v_ids": [v_id for v_id in mm_batch["v_ids"] if v_id != v["id"]]
        }

    trans_objs['execute_route.FinishVehicleRoute'] = Transition(name='execute_route.FinishVehicleRoute',
                                                                guard=None,
                                                                variables=['v', 'mm_batch'],
                                                                action=action_finish_vehicle_route,
                                                                priority=P_LOW,
                                                                transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.FinishVehicleRoute'])
    def action_routes_finished(inp, out):
        out.t = global_marking.time

    trans_objs['execute_route.RoutesFinished'] = Transition(name='execute_route.RoutesFinished',
                                                            guard='len(mm_batch["v_ids"]) == 0',
                                                            variables=['mm_batch'], action=action_routes_finished, transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.RoutesFinished'])
    def action_park(inp, out):
        r = inp.r
        vrs = inp.vrs
        vehicle, clients, _ver = vehicle_route_product_parts(r)

        # metric: finished_drive
        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "finished_drive",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]

        if (len(clients) == 0) and (vehicle["cap"] == vehicle_cap_max):
            new_vrs = current_routes_remove(vrs, vehicle["id"])
            out.vrs1 = new_vrs
            out.vrs2 = []
            out.free_vehicle_states = [vehicle]
        else:
            out.vrs1 = vrs
            out.vrs2 = [r]
            out.free_vehicle_states = []

    trans_objs['execute_route.Park'] = Transition(name='execute_route.Park',
                                                  guard='r["_$1"]["loc"]["id"] == "depot"',
                                                  variables=['r', 'vrs', 'm_vstate'],
                                                  action=action_park,
                                                  priority=P_NORMAL,
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Park'])
    def action_drive(inp, out):
        r = inp.r
        vrs = inp.vrs
        rts = inp.rts
        vehicle, _clients_ignored, _ver_ignored = vehicle_route_product_parts(r)

        cur_vr = current_routes_find(vrs, vehicle["id"])
        _vs_ignored, clients, ver = vehicle_route_product_parts(cur_vr)

        # metric: finished_wait
        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "finished_wait",
            "e_time": global_marking.time,
        }
        m_vstate = list(inp.m_vstate) + [new_metric]

        curLoc = vehicle["loc"]
        nextLoc = clients[0]
        remaining_clients = clients[1:]

        route = find_route(rts, curLoc["id"], nextLoc["id"])

        new_vehicle = {
            "id": vehicle["id"],
            "cap": vehicle["cap"],
            "dist_trvl": vehicle["dist_trvl"] + route["e_dist"],
            "loc": nextLoc,
        }

        drive_delay = route["e_time"]
        arrival_time = global_marking.time + drive_delay
        new_r = vehicle_route_product_token(new_vehicle, remaining_clients, ver)
        new_vrs = current_routes_upsert(vrs, new_r)

        new_metric_drive = {
            "v_id": vehicle["id"],
            "s_loc": curLoc["id"],
            "e_loc": nextLoc["id"],
            "s_time": global_marking.time,
            "e_time": arrival_time,
            "drive_time": route["e_time"],
            "drive_distance": route["e_dist"],
        }
        out.m_vstate = m_vstate
        out.m_drive = list(inp.m_drive) + [new_metric_drive]
        out.vrs1 = new_vrs
        out.r1 = new_r
        out.t = drive_delay

    trans_objs['execute_route.Drive'] = Transition(name='execute_route.Drive', guard=None,
                                                   variables=['r', 'vrs', 'rts', 'm_vstate', 'm_drive'],
                                                   action=action_drive,
                                                   priority=P_NORMAL,
                                                   transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Drive'])
    def action_unload(inp, out):
        r = inp.r
        vehicle, clients, ver = vehicle_route_product_parts(r)

        # metric: finished_drive
        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "finished_drive",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]

        new_r = vehicle_route_product_token(
            {
                "id": vehicle["id"],
                "cap": vehicle_cap_max,
                "dist_trvl": vehicle["dist_trvl"],
                "loc": vehicle["loc"],
            },
            clients,
            ver,
        )

        out.r1 = new_r
        out.vrs1 = current_routes_upsert(inp.vrs, new_r)
        out.t = UNLOAD_SECONDS

    trans_objs['execute_route.Unload'] = Transition(name='execute_route.Unload',
                                                    guard='r["_$1"]["loc"]["id"] == "unload"',
                                                    variables=['r', 'vrs', 'm_vstate'],
                                                    action=action_unload,
                                                    priority=P_NORMAL,
                                                    transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Unload'])
    def action_save_vehicle_unload(inp, out):
        r = inp.r
        vehicle, _clients_ignored, _ver_ignored = vehicle_route_product_parts(r)

        metric = {
            "v_id": vehicle["id"],
            "dist_trvl": vehicle["dist_trvl"],
            "u_time": global_marking.time,
            "cap": vehicle_cap_max - vehicle["cap"],
        }
        out.m_unload = list(inp.m_unload) + [metric]

    trans_objs['execute_route.SaveVehicleUnload'] = Transition(name='execute_route.SaveVehicleUnload', guard=None,
                                                              variables=['r', 'm_unload'],
                                                              action=action_save_vehicle_unload,
                                                              priority=P_LOW,
                                                              transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.SaveVehicleUnload'])

    def action_save_client_served(inp, out):
        served_client = inp.served_client
        metric = {
            "v_id": served_client["v_id"],
            "c_id": served_client["c_id"],
            "cap": served_client["cap"],
            "overflow": served_client["overflow"],
            "done": served_client["done"],
            "s_time": global_marking.time,
        }
        out.m_served = list(inp.m_served) + [metric]

    trans_objs['execute_route.SaveClientServed'] = Transition(name='execute_route.SaveClientServed', guard=None,
                                                              variables=['served_client', 'm_served'],
                                                              action=action_save_client_served,
                                                              priority=P_LOW,
                                                              transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.SaveClientServed'])
    def action_wait_at_unload(inp, out):
        # metric: unload
        vehicle, _, _ = vehicle_route_product_parts(inp.r)
        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "unload",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]
        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtUnload'] = Transition(
        name='execute_route.WaitAtUnload', guard=None, variables=['r', 'm_vstate'],
        action=action_wait_at_unload,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.WaitAtUnload'])
    def action_wait_at_client(inp, out):
        vehicle, _, _ = vehicle_route_product_parts(inp.r)

        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "serve",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]

        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtClient'] = Transition(name='execute_route.WaitAtClient', guard=None,
                                                          variables=['r', 'm_vstate'],
                                                          action=action_wait_at_client,
                                                          priority=P_NORMAL,
                                                          transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtClient'])
    def action_dynamic_algorithm_dynamic_request_handle(inp, out):
        # Solver call directly
        vrs_objs = tokens_to_vehicle_routes(inp.vrs)
        vehicle_routes = VehicleRoutes(vrs_objs)
        
        cr_rec, attempt = dynamic_client_request_product_parts(inp.dcr)
        cr = ClientRequest(c_id=cr_rec["c_id"], r_time=cr_rec["r_time"], overflow=cr_rec["overflow"])
        dynamic_client_requests = DynamicClientRequests([DynamicClientRequest(cr, attempt)])
        
        map_routes = {}
        for r in inp.rts:
            key = RouteKey(loc_from=r["from"], loc_to=r["to"])
            meta = RouteMetadata(time=r["e_time"], distance=r["e_dist"])
            map_routes[key] = meta
        city_map = Map(map_routes)
        
        result = handle_dynamic_request(dynamic_client_requests, vehicle_routes, city_map)
        
        if result is None:
            res_obj = {
                "ignored_requests": [dcr_to_token(DynamicClientRequest(cr, attempt + 1))],
                "route_updates": []
            }
        else:
            # RouteUpdateGroup as token
            rug_token = {
                "route_updates": [
                    {"v_id": u.id, "after_loc": {"id": u.after_location.id, "leave_at": u.after_location.leave_at},
                     "updated_locs": [{"id": l.id, "leave_at": l.leave_at} for l in u.updated_locations],
                     "expected_version": u.expected_version}
                    for u in result.updates
                ],
                "related_requests": [dcr_to_token(cr) for cr in result.related_requests]
            }
            res_obj = {
                "ignored_requests": [],
                "route_updates": [rug_token]
            }
        out.dyn_req_res = res_obj

    trans_objs['dynamic_algorithm.DynamicRequestHandle'] = Transition(name='dynamic_algorithm.DynamicRequestHandle',
                                                                      guard="len(vrs) > 0", #'[List.length vrs > 0]',
                                                                      variables=['dcr', 'vrs', 'rts'],
                                                                      action=action_dynamic_algorithm_dynamic_request_handle,
                                                                      transition_delay=120)
    cpn.add_transition(trans_objs['dynamic_algorithm.DynamicRequestHandle'])
    def action_dynamic_algorithm_apply_route_update(inp, out):
        vrs_objs = tokens_to_vehicle_routes(inp.vrs)
        vehicle_routes = VehicleRoutes(vrs_objs)
        
        # Convert inp.rug token back to RouteUpdateGroup object if necessary, 
        # but apply_route_update might handle it if we pass it correctly or if it's already compatible.
        # Actually, let's convert it to be safe.
        updates = []
        for u in inp.rug["route_updates"]:
            updates.append(VehicleRouteUpdate(
                id=u["v_id"],
                after_location=Location(u["after_loc"]["id"], u["after_loc"]["leave_at"]),
                updated_locations=[Location(l["id"], l["leave_at"]) for l in u["updated_locs"]],
                expected_version=u["expected_version"]
            ))
        related_requests = []
        for r in inp.rug["related_requests"]:
            cr_rec, attempt = dynamic_client_request_product_parts(r)
            cr = ClientRequest(c_id=cr_rec["c_id"], r_time=cr_rec["r_time"], overflow=cr_rec["overflow"])
            related_requests.append(DynamicClientRequest(cr, attempt))
            
        rug_obj = RouteUpdateGroup(updates=updates, related_requests=related_requests)
        
        # solver call
        result = apply_route_update(vehicle_routes, rug_obj)
        
        # Result is RouteUpdateResult record: (VEHICLE_ROUTES * DYNAMIC_CLIENT_REQUESTS)
        out.vrs1 = vehicle_routes_to_tokens(result.vehicle_routes.vehicle_routes)
        out.dcrs = [dcr_to_token(cr) for cr in result.retried_requests]

    trans_objs['dynamic_algorithm.ApplyRouteUpdate'] = Transition(name='dynamic_algorithm.ApplyRouteUpdate', guard=None,
                                                                  variables=['vrs', 'rug'],
                                                                  action=action_dynamic_algorithm_apply_route_update,
                                                                  transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.ApplyRouteUpdate'])
    def action_accept(inp, out):
        out.m_handled = list(inp.m_handled) + [inp.cr]

    trans_objs['dynamic_algorithm.Accept'] = Transition(name='dynamic_algorithm.Accept',
                                                        guard=(
                                                            'dynamic_enabled and all('
                                                            'not (m["c_id"] == cr["c_id"] and m["r_time"] >= cr["r_time"]) '
                                                            'for m in m_handled)'
                                                        ),
                                                        variables=['cr', 'i', 'm_handled'],
                                                        action=action_accept,
                                                        priority=P_HIGH_1,
                                                        transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.Accept'])
    trans_objs['dynamic_algorithm.Skip'] = Transition(name='dynamic_algorithm.Skip', guard='dcr["_$2"] > 3',
                                                      variables=['dcr', 'vrs'], action=None, transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.Skip'])
    def action_init_route_states_load(inp, out):
        filename = input_path_map(inp.route_partition)
        data = []
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_route_line(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.r0 = data

    trans_objs['init_route_states.Load'] = Transition(name='init_route_states.Load', guard=None,
                                                      variables=['route_partition'],
                                                      action=action_init_route_states_load,
                                                      priority=P_HIGH_0,
                                                      transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.Load'])
    def action_init_route_states_load_partitions(inp, out):
        filename = input_path_map_partitions
        data = []
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_partition_timed_ms(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.rp0 = data

    trans_objs['init_route_states.LoadPartitions'] = Transition(name='init_route_states.LoadPartitions', guard=None,
                                                                variables=['i'],
                                                                action=action_init_route_states_load_partitions,
                                                                priority=P_HIGH_0,
                                                                transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.LoadPartitions'])
    def action_init_clients_load(inp, out):
        filename = input_path_clients
        data = []
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_client_line(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.cl0 = data

    trans_objs['init_clients.Load'] = Transition(name='init_clients.Load', guard=None, variables=['i'],
                                                 action=action_init_clients_load,
                                                 priority=P_HIGH_0,
                                                 transition_delay=0)
    cpn.add_transition(trans_objs['init_clients.Load'])
    def action_init_vehicles_load(inp, out):
        filename = input_path_vehicles
        data = []
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                res = parse_vehicle_id_ms(line)
                if res:
                    val, ts = res
                    data.append(val)
        out.vid0 = data

    trans_objs['init_vehicles.Load'] = Transition(name='init_vehicles.Load', guard=None, variables=['i'],
                                                  action=action_init_vehicles_load,
                                                  priority=P_HIGH_0,
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['init_vehicles.Load'])
    def action_write_input(inp, out):
        period = inp.tp
        write_clients_to_file(output_path_batch_model_param_clients(period), inp.cs)
        write_vehicles_to_file(output_path_batch_model_param_vehicles(period), inp.v_ids)

        if USE_PRETRAINED_BATCH_MODEL:
            routes_path = input_path_batch_routes(period)
            vehicle_ids_set = set(inp.v_ids)
            vr_objs = [
                vr for vr in read_batch_routes_from_file(routes_path)
                if vr.state.vehicle_id in vehicle_ids_set
            ]
        else:
            client_ids_set = set(inp.cs)
            vehicle_ids_set = set(inp.v_ids)

            filtered_client_contracts = [
                cc for cc in loaded_client_contracts if cc.client_id in client_ids_set
            ]
            filtered_vehicle_contracts = [
                vc for vc in loaded_vehicle_contracts if vc.vehicle_id in vehicle_ids_set
            ]

            scheduled_routes = create_batch_weekly_routes(
                client_contracts=filtered_client_contracts,
                vehicle_contracts=filtered_vehicle_contracts,
                maps=loaded_route_states,
                service_client_sec=SERVICE_SECONDS,
                unload_sec=UNLOAD_SECONDS,
                time_grid_step_sec=3600,
                max_unload_copies_per_period=MAX_UNLOADS_PET_TRIP,
                unload_fixed_penalty=0,
                min_load_ratio_at_unload=0.1,
                scheduling_windows=[(w.start_time, w.end_time) for w in loaded_collection_windows],
                fixed_snapshot_time=None,
                max_periods_per_vehicle=MAX_VEHICLE_TRIPS,
                max_time_sec=MAX_BATCH_MODEL_COMPUTE_TIME_SEC
            )
            vr_objs = [sr.to_vehicle_route() for sr in scheduled_routes]

        out.r0 = vehicle_routes_to_timed_tokens(vr_objs)

    trans_objs['batch_algorithm.WriteInput'] = Transition(name='batch_algorithm.WriteInput',
                                                          guard='len(cs) > 0 and len(v_ids) > 0',
                                                          variables=['cs', 'v_ids', 'i', 'tp'],
                                                          action=action_write_input,
                                                          priority=P_LOW,  # Lower priority than init
                                                          transition_delay=0)
    cpn.add_transition(trans_objs['batch_algorithm.WriteInput'])
    def wait_delay_at_location(route):
        now = global_marking.time
        return max(0, delay_at_location(route, now) - now)

    def action_wait_at_depot(inp, out):
        vehicle, _, _ = vehicle_route_product_parts(inp.r)

        new_metric = {
            "v_id": vehicle["id"],
            "loc": vehicle["loc"]["id"],
            "event": "depot",
            "e_time": global_marking.time,
        }
        out.m_vstate = list(inp.m_vstate) + [new_metric]

        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtDepot'] = Transition(name='execute_route.WaitAtDepot', guard=None,
                                                         variables=['r', 'm_vstate'],
                                                         action=action_wait_at_depot,
                                                         priority=P_NORMAL,
                                                         transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtDepot'])
    trans_objs['scheduler.ScheduleNext'] = Transition(name='scheduler.ScheduleNext', guard=None,
                                                      variables=['tok', 'tp'],
                                                      action=None,
                                                      priority=P_LOW,
                                                      transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.ScheduleNext'])
    trans_objs['scheduler.Enable'] = Transition(name='scheduler.Enable', guard=None, variables=['tok'], action=None,
                                                transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.Enable'])
    trans_objs['scheduler.AddToken1'] = Transition(name='scheduler.AddToken1', guard=None, variables=['tok'],
                                                   action=None, transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.AddToken1'])
    trans_objs['scheduler.AddToken2'] = Transition(name='scheduler.AddToken2', guard=None, variables=['tok'],
                                                   action=None, transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.AddToken2'])
    trans_objs['scheduler.Disable'] = Transition(name='scheduler.Disable', guard=None, variables=['tok', 'i'],
                                                 action=None, transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.Disable'])
    def action_scheduler_write_metrics(inp, out):
        # PeriodEndToken carries the period that just finished (do not use
        # ThisPeriod — ScheduleNext may already have advanced it).
        period = inp.tok

        write_metric_drive_routes_to_file(
            output_path_metric_drive_routes(period),
            inp.m_drive,
        )
        write_metric_vehicle_unloads_to_file(
            output_path_metric_vehicle_unloads(period),
            inp.m_unload,
        )
        write_metric_client_states_to_file(
            output_path_metric_client_states(period),
            inp.m_cstate,
        )
        write_metric_vehicle_states_to_file(
            output_path_metric_vehicle_states(period),
            inp.m_vstate,
        )
        write_metric_client_served_to_file(
            output_path_metric_client_served(period),
            inp.m_served,
        )
        # Redeposit empty list tokens (sensor/request cleared for next period).
        out.m_drive = []
        out.m_unload = []
        out.m_cstate = []
        out.m_vstate = []
        out.m_served = []
        out.m_sensor = []
        out.m_req = []

    # Above ScheduleNext (P_LOW): at week end both can be enabled; Streamlit picks
    # enabled[0] among best priority, so equal priority lets ScheduleNext run first,
    # advance ThisPeriod, and abort pretrained period-2 load before metrics flush.
    trans_objs['scheduler.WriteMetrics'] = Transition(
        name='scheduler.WriteMetrics',
        guard=None,
        variables=[
            'tok', 'm_drive', 'm_unload', 'm_cstate', 'm_vstate',
            'm_served', 'm_sensor', 'm_req',
        ],
        action=action_scheduler_write_metrics,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['scheduler.WriteMetrics'])
    cpn.add_arc(
        Arc(source=place_objs['main.AvailableVehicles'], target=trans_objs['main.AddVehicle'], expression='v_ids'))
    cpn.add_arc(
        Arc(source=place_objs['main.RegisteredVehicles'], target=trans_objs['main.AddVehicle'], expression='v_id'))
    cpn.add_arc(Arc(source=trans_objs['main.AddVehicle'], target=place_objs['main.AvailableVehicles'],
                    expression='[[v_id] + v_ids]'))
    cpn.add_arc(Arc(source=trans_objs['main.AddVehicle'], target=place_objs['main.FreeVehicle'], expression='v_id'))
    cpn.add_arc(Arc(source=place_objs['main.RegisteredClients'], target=trans_objs['main.AddClient'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.AddClient'], expression='c_sts'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableClients'], target=trans_objs['main.AddClient'], expression='cs'))
    cpn.add_arc(Arc(source=trans_objs['main.AddClient'], target=place_objs['main.ClientStates'],
                    expression='[[{"id": c, "cap": 0}] + c_sts]'))
    cpn.add_arc(
        Arc(source=trans_objs['main.AddClient'], target=place_objs['main.AvailableClients'], expression='[[c] + cs]'))
    cpn.add_arc(Arc(source=trans_objs['main.AddClient'], target=place_objs['main.SensorScheduler'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.SetState'], expression='c_sts'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStateUpdate'], target=trans_objs['main.SetState'], expression='c_st'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientStates'], target=trans_objs['main.SetState'], expression='m_cstate'))
    cpn.add_arc(Arc(source=trans_objs['main.SetState'], target=place_objs['main.ClientStates'], expression='[cs_new]'))
    cpn.add_arc(Arc(source=trans_objs['main.SetState'], target=place_objs['metrics.ClientStates'], expression='[m_cstate]'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.MergeRequests'], expression='cr1'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.MergeRequests'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['main.MergeRequests'], target=place_objs['main.ClientRequest'], expression='cr2'))
    cpn.add_arc(Arc(source=place_objs['main.Route'], target=trans_objs['main.UpdateRoute'], expression='rt'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['main.UpdateRoute'], expression='rts'))
    cpn.add_arc(Arc(source=trans_objs['main.UpdateRoute'], target=place_objs['main.Map'],
                    expression='[update_route_map(rt, rts)]'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.Metric'], expression='cr'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientRequestSensor'], target=trans_objs['main.Metric'],
                    expression='m_sensor'))
    cpn.add_arc(Arc(source=trans_objs['main.Metric'], target=place_objs['main.ClientRequest'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['main.Metric'], target=place_objs['metrics.ClientRequestSensor'],
                    expression='[m_sensor]'))
    cpn.add_arc(Arc(source=place_objs['main.SensorScheduler'], target=trans_objs['main.Measure'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.Measure'], expression='c_sts'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.SensorScheduler'],
                    expression='c@+sensor_measure_period'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.ClientStates'], expression='[c_sts]'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.ClientRequest'],
                    expression='[{"c_id": c_st["id"], "r_time": global_marking.time, "overflow": (c_st["cap"] >= client_cap_overflow)}] if c_st["cap"] >= client_cap_full else []'))
    cpn.add_arc(Arc(source=place_objs['init_client_states.Partitions'], target=trans_objs['init_client_states.Load'],
                    expression='client_state_partition'))
    cpn.add_arc(Arc(source=trans_objs['init_client_states.Load'], target=place_objs['main.ClientStateUpdate'],
                    expression='c0'))
    cpn.add_arc(
        Arc(source=place_objs['init_client_states.Init'], target=trans_objs['init_client_states.LoadPartitions'],
            expression='i'))
    cpn.add_arc(
        Arc(source=trans_objs['init_client_states.LoadPartitions'], target=place_objs['init_client_states.Partitions'],
            expression='csp0'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['execute_route.StartRoute'], expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.FreeVehicle'], target=trans_objs['execute_route.StartRoute'], expression='v_id'))
    cpn.add_arc(Arc(source=place_objs['main.PendingVehicleRoute'], target=trans_objs['execute_route.StartRoute'],
                    expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.StartRoute'], expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['main.Map'], expression='[rts]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['execute_route.Driving'],
                    expression='r1@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Serve'], expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.ClientStates'], target=trans_objs['execute_route.Serve'], expression='c_sts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Serve'], expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.Serve'],
                    expression='m_vstate'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Serving'], expression='r1@+t'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.ClientStates'], expression='[c_sts]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.ServedClient'],
                    expression='served_client["c_id"]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Metric_SC'],
                    expression='served_client'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.ClientStateUpdate'], expression='c_st'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.ServedClient'], target=trans_objs['execute_route.CancelPendingClient'],
            expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['execute_route.CancelPendingClient'],
                    expression='cr'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.FinishedRoute'], target=trans_objs['execute_route.FinishVehicleRoute'],
            expression='v'))
    cpn.add_arc(Arc(source=place_objs['main.ModelMeta'], target=trans_objs['execute_route.FinishVehicleRoute'],
                    expression='mm_batch'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.FinishVehicleRoute'], target=place_objs['main.FreeVehicle'],
                    expression='v["id"]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.FinishVehicleRoute'], target=place_objs['main.ModelMeta'],
                    expression='mm_batch1'))
    cpn.add_arc(Arc(source=place_objs['main.ModelMeta'], target=trans_objs['execute_route.RoutesFinished'],
                    expression='mm_batch'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.RoutesFinished'], target=place_objs['execute_route.FinishedRoutes'],
            expression='[mm_batch["day"]]@+global_marking.time'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Unloading'], target=trans_objs['execute_route.WaitAtUnload'],
                    expression='r'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.WaitAtUnload'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtUnload'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtUnload'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Park'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Park'], expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.Park'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.FinishedRoute'],
                    expression='free_vehicle_states'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.Depot'], expression='vrs2'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['main.CurrentRoutes'], expression='[vrs1]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Park'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Waiting'], target=trans_objs['execute_route.Drive'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['execute_route.Drive'], expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Drive'], expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.Drive'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=place_objs['metrics.DriveRoute'], target=trans_objs['execute_route.Drive'],
                    expression='m_drive'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['execute_route.Driving'], expression='r1@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.Map'], expression='rts'))
    # Fix Drive to deposit empty list tokens correctly when vrs1 is [].
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.CurrentRoutes'], expression='[vrs1]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Drive'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Drive'], target=place_objs['metrics.DriveRoute'],
                    expression='[m_drive]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Unload'], expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Unload'], expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.Unload'],
                    expression='m_vstate'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Unload'], target=place_objs['execute_route.Unloading'],
            expression='r1@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Unload'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Unload'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Unload'], target=place_objs['execute_route.Metric_VR'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric_VR'], target=trans_objs['execute_route.SaveVehicleUnload'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleUnloads'], target=trans_objs['execute_route.SaveVehicleUnload'],
                    expression='m_unload'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.SaveVehicleUnload'], target=place_objs['metrics.VehicleUnloads'],
                    expression='[m_unload]'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric_SC'], target=trans_objs['execute_route.SaveClientServed'],
                    expression='served_client'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientServed'], target=trans_objs['execute_route.SaveClientServed'],
                    expression='m_served'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.SaveClientServed'], target=place_objs['metrics.ClientServed'],
                    expression='[m_served]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Depot'], target=trans_objs['execute_route.WaitAtDepot'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.WaitAtDepot'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtDepot'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtDepot'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Serving'], target=trans_objs['execute_route.WaitAtClient'],
                    expression='r'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['execute_route.WaitAtClient'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtClient'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtClient'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.InProgress'],
                    target=trans_objs['dynamic_algorithm.DynamicRequestHandle'], expression='dcr'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'], target=place_objs['main.Map'],
                    expression='[rts]'))
    # Updates path: hold list on Pending until Apply. Ignore path: restore CurrentRoutes immediately.
    # Bare [] on list colorsets means zero tokens (cpnpy); use [[]] to deposit an empty list token.
    cpn.add_arc(
        Arc(
            source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            target=place_objs['dynamic_algorithm.PendingCurrentRoutes'],
            expression='[vrs] if dyn_req_res["route_updates"] else []',
        )
    )
    cpn.add_arc(
        Arc(
            source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            target=place_objs['main.CurrentRoutes'],
            expression='[vrs] if not dyn_req_res["route_updates"] else []',
        )
    )
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    target=place_objs['dynamic_algorithm.IgnoredUnableToHandle'],
                    expression='dyn_req_res["ignored_requests"]'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    target=place_objs['dynamic_algorithm.RouteUpdateGroup'], expression='dyn_req_res["route_updates"]'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.RouteUpdateGroup'],
                    target=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], expression='rug'))
    cpn.add_arc(
        Arc(
            source=place_objs['dynamic_algorithm.PendingCurrentRoutes'],
            target=trans_objs['dynamic_algorithm.ApplyRouteUpdate'],
            expression='vrs',
        )
    )
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], target=place_objs['dynamic_algorithm.InProgress'],
            expression='dcrs'))
    cpn.add_arc(
        Arc(source=place_objs['main.ClientRequest'], target=trans_objs['dynamic_algorithm.Accept'], expression='cr'))
    cpn.add_arc(Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['dynamic_algorithm.Accept'],
                    expression='i'))
    cpn.add_arc(Arc(source=place_objs['metrics.HandledDynamicRequests'], target=trans_objs['dynamic_algorithm.Accept'],
                    expression='m_handled'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['dynamic_algorithm.InProgress'],
                    expression='[{"_$1": cr, "_$2": 1}]'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.ClientRequest'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.DynamicRequestEnabled'],
                    expression='i'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['metrics.HandledDynamicRequests'],
                    expression='[m_handled]'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.InProgress'], target=trans_objs['dynamic_algorithm.Skip'],
                    expression='dcr'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['dynamic_algorithm.Skip'], expression='vrs'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Skip'], target=place_objs['dynamic_algorithm.IgnoredAttemptsExceeded'],
            expression='dcr'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Skip'], target=place_objs['main.CurrentRoutes'], expression='[vrs]'))
    cpn.add_arc(Arc(source=place_objs['init_route_states.Partitions'], target=trans_objs['init_route_states.Load'],
                    expression='route_partition'))
    cpn.add_arc(Arc(source=trans_objs['init_route_states.Load'], target=place_objs['main.Route'], expression='r0'))
    cpn.add_arc(Arc(source=place_objs['init_route_states.Init'], target=trans_objs['init_route_states.LoadPartitions'],
                    expression='i'))
    cpn.add_arc(
        Arc(source=trans_objs['init_route_states.LoadPartitions'], target=place_objs['init_route_states.Partitions'],
            expression='rp0'))
    cpn.add_arc(Arc(source=place_objs['init_clients.Init'], target=trans_objs['init_clients.Load'], expression='i'))
    cpn.add_arc(
        Arc(source=trans_objs['init_clients.Load'], target=place_objs['main.RegisteredClients'], expression='cl0'))
    cpn.add_arc(Arc(source=place_objs['init_vehicles.Init'], target=trans_objs['init_vehicles.Load'], expression='i'))
    cpn.add_arc(Arc(source=trans_objs['init_vehicles.Load'], target=place_objs['main.RegisteredVehicles'],
                    expression='vid0'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableClients'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='cs'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableVehicles'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='v_ids'))
    cpn.add_arc(Arc(source=place_objs['main.BatchTrainEnabled'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='i'))
    cpn.add_arc(Arc(source=place_objs['scheduler.ThisPeriod'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='tp'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableClients'],
                    expression='[cs]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableVehicles'],
                    expression='[v_ids]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['scheduler.ThisPeriod'],
                    expression='tp'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.ModelMeta'],
                    expression='{"day": tp, "v_ids": v_ids}'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.PendingVehicleRoute'],
                    expression='r0'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.Period'], target=trans_objs['scheduler.ScheduleNext'], expression='tok'))
    cpn.add_arc(Arc(source=place_objs['scheduler.ThisPeriod'], target=trans_objs['scheduler.ScheduleNext'],
                    expression='tp'))
    # cpn.add_arc(Arc(source=trans_objs['scheduler.ScheduleNext'], target=place_objs['scheduler.Period'],
    #                 expression='(tok+1)@+604800'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.ScheduleNext'], target=place_objs['scheduler.ThisPeriod'],
                    expression='tp+1'))
    cpn.add_arc(
        Arc(source=trans_objs['scheduler.ScheduleNext'], target=place_objs['scheduler.PeriodBegin'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.ScheduleNext'], target=place_objs['scheduler.PeriodEndToken'],
                    expression='tok@+604800'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.PeriodBegin'], target=trans_objs['scheduler.Enable'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.Enable'], target=place_objs['scheduler.BatchTrainPermit'],
                    expression='tok@+0'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.Enable'], target=place_objs['scheduler.DynamicRequestPermit'],
                    expression='tok@+0'))
    cpn.add_arc(Arc(source=place_objs['scheduler.BatchTrainPermit'], target=trans_objs['scheduler.AddToken1'],
                    expression='tok'))
    cpn.add_arc(
        Arc(source=trans_objs['scheduler.AddToken1'], target=place_objs['main.BatchTrainEnabled'], expression='tok'))
    cpn.add_arc(Arc(source=place_objs['scheduler.DynamicRequestPermit'], target=trans_objs['scheduler.AddToken2'],
                    expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.AddToken2'], target=place_objs['main.DynamicRequestEnabled'],
                    expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.AddToken2'], target=place_objs['scheduler.DisableToken'],
                    expression='tok@+604800'))
    cpn.add_arc(
        Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['scheduler.Disable'], expression='i'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.DisableToken'], target=trans_objs['scheduler.Disable'], expression='tok'))
    cpn.add_arc(Arc(source=place_objs['scheduler.PeriodEndToken'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='tok'))
    cpn.add_arc(Arc(source=place_objs['metrics.DriveRoute'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_drive'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleUnloads'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_unload'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientStates'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_cstate'))
    cpn.add_arc(Arc(source=place_objs['metrics.VehicleStates'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_vstate'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientServed'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_served'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientRequestSensor'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_sensor'))
    cpn.add_arc(Arc(source=place_objs['metrics.ClientRequest'], target=trans_objs['scheduler.WriteMetrics'],
                    expression='m_req'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['scheduler.PeriodCompleted'],
                    expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.DriveRoute'],
                    expression='[m_drive]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.VehicleUnloads'],
                    expression='[m_unload]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.ClientStates'],
                    expression='[m_cstate]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.VehicleStates'],
                    expression='[m_vstate]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.ClientServed'],
                    expression='[m_served]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.ClientRequestSensor'],
                    expression='[m_sensor]'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['metrics.ClientRequest'],
                    expression='[m_req]'))
    # marking.set_tokens('main.FreeVehicle', []) # ['empty', '']
    # marking.set_tokens('main.ClientRequest', []) # ['empty', '']
    marking.set_tokens('main.AvailableVehicles', [[]])
    marking.set_tokens('main.AvailableClients', [[]])
    marking.set_tokens('main.ClientStates', [[]])
    # marking.set_tokens('main.RegisteredClients', []) # ['empty']
    # marking.set_tokens('main.RegisteredVehicles', []) # ['empty']
    # marking.set_tokens('main.ClientStateUpdate', [''])
    marking.set_tokens('main.Map', [[]])
    marking.set_tokens('main.CurrentRoutes', [[]])
    marking.set_tokens('metrics.DriveRoute', [[]])
    marking.set_tokens('metrics.VehicleUnloads', [[]])
    marking.set_tokens('metrics.ClientStates', [[]])
    marking.set_tokens('metrics.VehicleStates', [[]])
    marking.set_tokens('metrics.ClientServed', [[]])
    marking.set_tokens('metrics.ClientRequestSensor', [[]])
    marking.set_tokens('metrics.ClientRequest', [[]])
    marking.set_tokens('metrics.HandledDynamicRequests', [[]])
    # marking.set_tokens('main.Route', [''])
    # marking.set_tokens('main.ModelMeta', ['', ''])
    # marking.set_tokens('main.BatchTrainEnabled', ['', ''])
    # marking.set_tokens('main.DynamicRequestEnabled', ['', ''])
    # marking.set_tokens('main.SensorScheduler', [''])
    # marking.set_tokens('main.CurrentRoutes', ['[]'])
    # marking.set_tokens('main.PendingVehicleRoute', ['', ''])
    marking.set_tokens('init_client_states.Init', [1])
    # marking.set_tokens('dynamic_algorithm.RouteUpdateGroup', [''])
    # marking.set_tokens('dynamic_algorithm.InProgress', [''])
    # marking.set_tokens('dynamic_algorithm.IgnoredUnableToHandle', [''])
    # marking.set_tokens('dynamic_algorithm.IgnoredAttemptsExceeded', [''])
    # marking.set_tokens('init_route_states.Partitions', ['empty']) # ['empty']
    marking.set_tokens('init_route_states.Init', [1])
    marking.set_tokens('init_clients.Init', [1])
    marking.set_tokens('init_vehicles.Init', [1])
    marking.set_tokens('scheduler.Period', [1])
    marking.set_tokens('scheduler.ThisPeriod', [0])

    return cpn, marking, context


# Session caches one SimulationRuntime (owns marking + context). Legacy triple keys
# (mtdvrptw_cpn / _marking / _context / _cpn_built) are ignored — never rehydrate them.
STREAMLIT_SESSION_RUNTIME = "mtdvrptw_runtime"


def get_or_build_runtime_for_streamlit(user_code, session_state) -> SimulationRuntime:
    """Build once per Streamlit session; return the cached SimulationRuntime.

    The runtime owns the live Marking and EvaluationContext. Period metrics live on
    list-token places in the marking, so Reset restores empty collectors via the
    initial marking deepcopy (no env-list clear).
    """
    cached = session_state.get(STREAMLIT_SESSION_RUNTIME)
    if isinstance(cached, SimulationRuntime):
        return cached
    cpn, marking, context = build_net(user_code)
    runtime = SimulationRuntime(cpn, marking, context)
    session_state[STREAMLIT_SESSION_RUNTIME] = runtime
    return runtime


def _configure_simulation_logging():
    import logging
    import sys
    from pathlib import Path

    log = logging.getLogger("cpn.sim")
    if log.handlers:
        return log

    log.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)

    log_path = Path(__file__).resolve().parents[1] / "simulate" / "cpn_sim.log"
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(handler.formatter)
    log.addHandler(file_handler)
    log.info("Simulation logging to stderr and %s", log_path)
    return log


class LoggingCPNStreamlitVisualizer(CPNStreamlitVisualizer):
    """Mirror transition results to stderr/log file; keep Streamlit status UI unchanged.

    Construct with ``runtime=`` so marking/context stay on SimulationRuntime.
    ``session_key`` caches that runtime in Streamlit session state (not a Marking).
    """

    def _log_sim_error(self, exc: BaseException, *, prefix: str) -> None:
        import traceback

        log = _configure_simulation_logging()
        self._record_sim_error(exc)
        trace = traceback.format_exc()
        log.error("%s: %s", prefix, exc)
        log.error(trace.rstrip())

    def fire(self, transition_name: str) -> dict:
        import streamlit as st

        log = _configure_simulation_logging()
        info = super().fire(transition_name)
        error = st.session_state.get(self._k("sim_error"))
        if error:
            log.error("Failed to fire %s: %s", transition_name, error)
            trace = st.session_state.get(self._k("sim_error_trace"))
            if trace:
                log.error(trace.rstrip())
        else:
            log.info("Fired %s at clock %s", transition_name, self.marking.global_clock)
        return info

    def render(self, height: int = 800):
        import streamlit as st

        super().render(height=height)
        guard_errors = self.context.guard_errors
        if not guard_errors:
            return
        log = _configure_simulation_logging()
        seen_key = self._k("logged_guard_errors")
        seen = st.session_state.setdefault(seen_key, set())
        for name, message in guard_errors.items():
            token = f"{name}:{message}"
            if token in seen:
                continue
            seen.add(token)
            log.error("Guard evaluation failed for %s: %s", name, message)


def execute(user_code):
    import streamlit as st
    import sys
    from streamlit.web import cli as stcli

    if "streamlit" not in sys.modules or not sys.modules["streamlit"].runtime.exists():
        sys.argv = ["streamlit", "run", sys.argv[0]]
        sys.exit(stcli.main())

    _configure_simulation_logging()

    st.set_page_config(layout="wide", page_title="CPN-py Visualizer")
    st.title("CPN-py Interactive Visualizer")

    runtime = get_or_build_runtime_for_streamlit(user_code, st.session_state)
    viz = LoggingCPNStreamlitVisualizer(
        runtime=runtime,
        session_key=STREAMLIT_SESSION_RUNTIME,
    )
    viz.register_monitor(
        "Drive enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="execute_route.Drive",
        default_enabled=False
    )
    viz.register_monitor(
        "WriteInput enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="batch_algorithm.WriteInput",
        default_enabled=True,
    )
    viz.render(height=800)


if __name__ == '__main__':
    import importlib
    import sys
    from pathlib import Path


    def load_user_module(project_src: str, entry_module: str):
        project_src = str(Path(project_src).resolve())
        sys.path.insert(0, project_src)
        try:
            return importlib.import_module(entry_module)
        finally:
            sys.path.pop(0)


    project_root = Path(__file__).resolve().parents[1]
    user_mod = load_user_module(
        project_src=str(project_root),
        entry_module="sim_user"
    )

    execute(user_mod)