"""VRP timed CPN net builder and configuration."""

from __future__ import annotations

import sys
from pathlib import Path

# Domain modules live at the repo root; keep imports resolvable when this file
# is loaded with only swmdcvrptw/ on sys.path.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Sequence

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import EvaluationContext, CPN, Marking, Place, Transition, Arc, Token

from common.datatype import (
    ClientRequest,
    DynamicClientRequest,
    DynamicClientRequests,
    Location,
    Locations,
    RouteKey,
    RouteMetadata,
    RouteUpdateGroup,
    VehicleRoute,
    VehicleRoutes,
    VehicleRouteUpdate,
    VehicleState,
)
from dynamic.routes_dynamic import apply_route_update, handle_dynamic_request
from setup import DYNAMIC_ALGORITHM_ENABLED, SERVICE_SECONDS, UNLOAD_SECONDS
from swmdcvrptw.sim_user import (
    P_HIGH_0,
    P_HIGH_1,
    P_HIGH_2,
    P_HIGH_3,
    P_LOW,
    P_NORMAL,
    client_cap_full,
    client_cap_overflow,
    find_client_state,
    find_route,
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
)
from swmdcvrptw import cpn_tokens


def _read_lines(path: str | Path) -> List[str]:
    with open(path, "r", encoding="utf-8") as f:
        lines = (line.strip() for line in f)
        return [line for line in lines if line]


def _load_values(path: str | Path, parser: Callable[[str], Any]) -> List[Any]:
    data: List[Any] = []
    for line in _read_lines(path):
        res = parser(line)
        if res:
            val, _ts = res
            data.append(val)
    return data


def _load_tokens(path: str | Path, parser: Callable[[str], Any]) -> List[Token]:
    data: List[Token] = []
    for line in _read_lines(path):
        res = parser(line)
        if res:
            val, ts = res
            data.append(Token(val, ts))
    return data


@dataclass(frozen=True)
class NetConfig:
    """Scalar knobs + loaders that ``build_net`` binds into the CPN."""

    load_clients: Callable[[], Sequence[Any]]
    load_vehicles: Callable[[], Sequence[Any]]
    load_client_state_partitions: Callable[[], Sequence[Token]]
    load_client_states: Callable[[int], Sequence[Any]]
    load_route_partitions: Callable[[], Sequence[Token]]
    load_route_states: Callable[[int], Sequence[Any]]
    load_batch_routes: Callable[[], Sequence[VehicleRoute]]
    vehicle_cap_max: int = vehicle_cap_max
    client_cap_full: int = client_cap_full
    client_cap_overflow: int = client_cap_overflow
    sensor_measure_period: int = sensor_measure_period
    dynamic_enabled: bool = DYNAMIC_ALGORITHM_ENABLED
    # When True, IgnoredUnableToHandle tokens are re-queued to InProgress so
    # attempt counters can climb to Skip. E2e "single ignore" leaves this False.
    dynamic_retry_enabled: bool = False
    # Week length (sim seconds) for PeriodEnd / Disable; default is one week.
    period_seconds: int = 604800
    service_seconds: int = SERVICE_SECONDS
    unload_seconds: int = UNLOAD_SECONDS
    p_high_0: int = P_HIGH_0
    p_high_1: int = P_HIGH_1
    p_high_2: int = P_HIGH_2
    p_high_3: int = P_HIGH_3
    p_normal: int = P_NORMAL
    p_low: int = P_LOW

    def bind_to_env(self, env: dict) -> None:
        """Inject knobs under the names CPN string expressions already use."""
        env["vehicle_cap_max"] = self.vehicle_cap_max
        env["client_cap_full"] = self.client_cap_full
        env["client_cap_overflow"] = self.client_cap_overflow
        env["sensor_measure_period"] = self.sensor_measure_period
        env["dynamic_enabled"] = self.dynamic_enabled
        env["dynamic_retry_enabled"] = self.dynamic_retry_enabled
        env["period_seconds"] = self.period_seconds
        env["SERVICE_SECONDS"] = self.service_seconds
        env["UNLOAD_SECONDS"] = self.unload_seconds
        env["P_HIGH_0"] = self.p_high_0
        env["P_HIGH_1"] = self.p_high_1
        env["P_HIGH_2"] = self.p_high_2
        env["P_HIGH_3"] = self.p_high_3
        env["P_NORMAL"] = self.p_normal
        env["P_LOW"] = self.p_low

    @classmethod
    def from_defaults(
        cls,
        *,
        batch_routes_path: str | Path | None = None,
        vehicle_cap_max: int = vehicle_cap_max,
        client_cap_full: int = client_cap_full,
        client_cap_overflow: int = client_cap_overflow,
        sensor_measure_period: int = sensor_measure_period,
        dynamic_enabled: bool = DYNAMIC_ALGORITHM_ENABLED,
        dynamic_retry_enabled: bool = False,
        period_seconds: int = 604800,
        service_seconds: int = SERVICE_SECONDS,
        unload_seconds: int = UNLOAD_SECONDS,
        p_high_0: int = P_HIGH_0,
        p_high_1: int = P_HIGH_1,
        p_high_2: int = P_HIGH_2,
        p_high_3: int = P_HIGH_3,
        p_normal: int = P_NORMAL,
        p_low: int = P_LOW,
    ) -> "NetConfig":
        """File-backed loaders from ``swmdcvrptw.sim_user`` paths, with overridable knobs."""
        import swmdcvrptw.sim_user as sim_user

        if batch_routes_path is not None:
            routes_path = str(batch_routes_path)
        else:
            routes_path = sim_user.input_path_batch_routes()

        return cls(
            load_clients=lambda: _load_values(
                sim_user.input_path_clients, parse_client_line
            ),
            load_vehicles=lambda: _load_values(
                sim_user.input_path_vehicles, parse_vehicle_id_ms
            ),
            load_client_state_partitions=lambda: _load_tokens(
                sim_user.input_path_client_state_partitions, parse_partition_timed_ms
            ),
            load_client_states=lambda partition: _load_values(
                sim_user.input_path_client_states(partition),
                parse_client_state_timed_ms,
            ),
            load_route_partitions=lambda: _load_tokens(
                sim_user.input_path_map_partitions, parse_partition_timed_ms
            ),
            load_route_states=lambda partition: _load_values(
                sim_user.input_path_map(partition), parse_route_line
            ),
            load_batch_routes=lambda: read_batch_routes_from_file(routes_path),
            vehicle_cap_max=vehicle_cap_max,
            client_cap_full=client_cap_full,
            client_cap_overflow=client_cap_overflow,
            sensor_measure_period=sensor_measure_period,
            dynamic_enabled=dynamic_enabled,
            dynamic_retry_enabled=dynamic_retry_enabled,
            period_seconds=period_seconds,
            service_seconds=service_seconds,
            unload_seconds=unload_seconds,
            p_high_0=p_high_0,
            p_high_1=p_high_1,
            p_high_2=p_high_2,
            p_high_3=p_high_3,
            p_normal=p_normal,
            p_low=p_low,
        )

def build_net(user_code, config: NetConfig):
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

    vehicle_cap_max = config.vehicle_cap_max
    client_cap_full = config.client_cap_full
    client_cap_overflow = config.client_cap_overflow
    sensor_measure_period = config.sensor_measure_period
    dynamic_enabled = config.dynamic_enabled
    SERVICE_SECONDS = config.service_seconds
    UNLOAD_SECONDS = config.unload_seconds
    P_HIGH_0 = config.p_high_0
    P_HIGH_1 = config.p_high_1
    P_HIGH_2 = config.p_high_2
    P_HIGH_3 = config.p_high_3
    P_NORMAL = config.p_normal
    P_LOW = config.p_low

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

    context = EvaluationContext(user_code=user_code)
    context.env["Token"] = Token
    # Actions look up names in EvaluationContext.env (cpnpy rebinds __globals__).
    # Solvers live in dynamic.routes_dynamic, not sim_user — inject them here.
    context.env["handle_dynamic_request"] = handle_dynamic_request
    context.env["apply_route_update"] = apply_route_update
    config.bind_to_env(context.env)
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
    place_objs['scheduler.DynamicRequestPermit'] = Place('scheduler.DynamicRequestPermit', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.DynamicRequestPermit'])
    # One-shot week-start token (not a multi-period counter).
    place_objs['scheduler.WeekStart'] = Place('scheduler.WeekStart', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.WeekStart'])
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

    # Require DynamicRequestEnabled so Measure stops after scheduler.Disable
    # (otherwise SensorScheduler tokens keep Measure firing forever).
    trans_objs['main.Measure'] = Transition(
        name='main.Measure',
        guard='dynamic_enabled',
        variables=['c_sts', 'c', 'i'],
        action=action_measure,
        priority=P_HIGH_1,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['main.Measure'])
    def action_load(inp, out):
        out.c0 = list(config.load_client_states(inp.client_state_partition))

    trans_objs['init_client_states.Load'] = Transition(name='init_client_states.Load', guard=None,
                                                       variables=['client_state_partition'],
                                                       action=action_load,
                                                       priority=P_HIGH_0,
                                                       transition_delay=0)
    cpn.add_transition(trans_objs['init_client_states.Load'])
    def action_load_partitions(inp, out):
        out.csp0 = list(config.load_client_state_partitions())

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
    # Deposit FinishedRoutes at the current clock (no @+ delay). Using
    # ``@+global_marking.time`` would treat absolute time as a relative delay
    # and stamp tokens at 2× clock, leaving a future sink that advances deadlock
    # past week end.
    trans_objs['execute_route.RoutesFinished'] = Transition(
        name='execute_route.RoutesFinished',
        guard='len(mm_batch["v_ids"]) == 0',
        variables=['mm_batch'],
        action=None,
        transition_delay=0,
    )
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

    # attempt > 3 is owned by Skip; without this both transitions compete at priority 0.
    trans_objs['dynamic_algorithm.DynamicRequestHandle'] = Transition(
        name='dynamic_algorithm.DynamicRequestHandle',
        guard='len(vrs) > 0 and dcr["_$2"] <= 3',
        variables=['dcr', 'vrs', 'rts'],
        action=action_dynamic_algorithm_dynamic_request_handle,
        transition_delay=120,
    )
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
    # Re-queue ignored requests so attempt can climb to Skip when enabled.
    trans_objs['dynamic_algorithm.RetryUnable'] = Transition(
        name='dynamic_algorithm.RetryUnable',
        guard='dynamic_retry_enabled',
        variables=['dcr'],
        action=None,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['dynamic_algorithm.RetryUnable'])
    def action_init_route_states_load(inp, out):
        out.r0 = list(config.load_route_states(inp.route_partition))

    trans_objs['init_route_states.Load'] = Transition(name='init_route_states.Load', guard=None,
                                                      variables=['route_partition'],
                                                      action=action_init_route_states_load,
                                                      priority=P_HIGH_0,
                                                      transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.Load'])
    def action_init_route_states_load_partitions(inp, out):
        out.rp0 = list(config.load_route_partitions())

    trans_objs['init_route_states.LoadPartitions'] = Transition(name='init_route_states.LoadPartitions', guard=None,
                                                                variables=['i'],
                                                                action=action_init_route_states_load_partitions,
                                                                priority=P_HIGH_0,
                                                                transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.LoadPartitions'])
    def action_init_clients_load(inp, out):
        out.cl0 = list(config.load_clients())

    trans_objs['init_clients.Load'] = Transition(name='init_clients.Load', guard=None, variables=['i'],
                                                 action=action_init_clients_load,
                                                 priority=P_HIGH_0,
                                                 transition_delay=0)
    cpn.add_transition(trans_objs['init_clients.Load'])
    def action_init_vehicles_load(inp, out):
        out.vid0 = list(config.load_vehicles())

    trans_objs['init_vehicles.Load'] = Transition(name='init_vehicles.Load', guard=None, variables=['i'],
                                                  action=action_init_vehicles_load,
                                                  priority=P_HIGH_0,
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['init_vehicles.Load'])
    def action_write_input(inp, out):
        vehicle_ids_set = set(inp.v_ids)
        vr_objs = [
            vr for vr in config.load_batch_routes()
            if vr.state.vehicle_id in vehicle_ids_set
        ]
        out.r0 = vehicle_routes_to_timed_tokens(vr_objs)

    trans_objs['batch_algorithm.WriteInput'] = Transition(name='batch_algorithm.WriteInput',
                                                          guard='len(cs) > 0 and len(v_ids) > 0',
                                                          variables=['cs', 'v_ids', 'i'],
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
    # One-shot: kick off the single scheduled week (no period counter).
    trans_objs['scheduler.StartWeek'] = Transition(name='scheduler.StartWeek', guard=None,
                                                   variables=['tok'],
                                                   action=None,
                                                   priority=P_LOW,
                                                   transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.StartWeek'])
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
        from pathlib import Path

        from metric.bundle import bundle_from_collectors, stash_last_metric_flush, write_metric_bundle

        bundle = bundle_from_collectors(
            m_drive=inp.m_drive,
            m_unload=inp.m_unload,
            m_cstate=inp.m_cstate,
            m_vstate=inp.m_vstate,
            m_served=inp.m_served,
        )
        write_metric_bundle(
            bundle,
            Path(output_path_metric_drive_routes()).parent,
            day=1,
        )
        # Action globals are rebound to EvaluationContext.env.
        stash_last_metric_flush(globals(), bundle)

        out.m_drive = []
        out.m_unload = []
        out.m_cstate = []
        out.m_vstate = []
        out.m_served = []
        out.m_sensor = []
        out.m_req = []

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
    cpn.add_arc(
        Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['main.Measure'], expression='i')
    )
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.SensorScheduler'],
                    expression='c@+sensor_measure_period'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.ClientStates'], expression='[c_sts]'))
    cpn.add_arc(
        Arc(source=trans_objs['main.Measure'], target=place_objs['main.DynamicRequestEnabled'], expression='i')
    )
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
        Arc(
            source=trans_objs['execute_route.RoutesFinished'],
            target=place_objs['execute_route.FinishedRoutes'],
            expression='[mm_batch["day"]]',
        )
    )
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
    cpn.add_arc(
        Arc(
            source=place_objs['dynamic_algorithm.IgnoredUnableToHandle'],
            target=trans_objs['dynamic_algorithm.RetryUnable'],
            expression='dcr',
        )
    )
    cpn.add_arc(
        Arc(
            source=trans_objs['dynamic_algorithm.RetryUnable'],
            target=place_objs['dynamic_algorithm.InProgress'],
            expression='dcr',
        )
    )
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
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableClients'],
                    expression='[cs]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableVehicles'],
                    expression='[v_ids]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.ModelMeta'],
                    expression='{"day": 1, "v_ids": v_ids}'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.PendingVehicleRoute'],
                    expression='r0'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.WeekStart'], target=trans_objs['scheduler.StartWeek'], expression='tok'))
    cpn.add_arc(
        Arc(source=trans_objs['scheduler.StartWeek'], target=place_objs['scheduler.PeriodBegin'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.StartWeek'], target=place_objs['scheduler.PeriodEndToken'],
                    expression='tok@+period_seconds'))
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
                    expression='tok@+period_seconds'))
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
    marking.set_tokens('scheduler.WeekStart', [1])

    return cpn, marking, context
