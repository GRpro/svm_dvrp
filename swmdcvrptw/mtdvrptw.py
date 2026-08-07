"""VRP timed CPN net builder and configuration."""

from __future__ import annotations

import sys
from pathlib import Path

# Domain modules live at the repo root; keep imports resolvable when this file
# is loaded with only swmdcvrptw/ on sys.path.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Sequence

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import EvaluationContext, CPN, Marking, Place, Transition, Arc, Token

from common.datatype import (
    ClientRequest,
    DynamicClientRequest,
    DynamicClientRequests,
    Location,
    Locations,
    Map,
    RouteKey,
    RouteMetadata,
    RouteUpdateGroup,
    VehicleRoute,
    VehicleRoutes,
    VehicleRouteUpdate,
    VehicleState,
)
from swmdcvrptw.algorithms import (
    BatchAlgorithm,
    DefaultDynamicAlgorithm,
    DynamicAlgorithm,
    PretrainedBatchAlgorithm,
    default_batch_algorithm,
)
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
    parse_client_line,
    parse_client_state_timed_ms,
    parse_partition_timed_ms,
    parse_route_line,
    parse_vehicle_id_ms,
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
    batch_algorithm: BatchAlgorithm = field(default_factory=default_batch_algorithm)
    dynamic_algorithm: DynamicAlgorithm = field(default_factory=DefaultDynamicAlgorithm)
    vehicle_cap_max: int = vehicle_cap_max
    client_cap_full: int = client_cap_full
    client_cap_overflow: int = client_cap_overflow
    sensor_measure_period: int = sensor_measure_period
    dynamic_enabled: bool = False
    # Max OCC Handle attempts (attempt <= N may Handle; attempt > N → Skip).
    dynamic_max_attempts: int = 3
    # Run horizon (sim seconds) for HorizonEnd / CompleteHorizon; default one week.
    horizon_seconds: int = 604800
    # Accept/Measure admit window [enable_at, disable_at) from StartRun (sim seconds).
    # None disable_at resolves to horizon_seconds in __post_init__.
    dynamic_enable_at: int = 0
    dynamic_disable_at: int | None = None
    # Transition delay (sim seconds) on DynamicRequestHandle.
    dynamic_handle_delay: int = 120
    service_seconds: int = 180
    unload_seconds: int = 360
    p_high_0: int = P_HIGH_0
    p_high_1: int = P_HIGH_1
    p_high_2: int = P_HIGH_2
    p_high_3: int = P_HIGH_3
    p_normal: int = P_NORMAL
    p_low: int = P_LOW

    def __post_init__(self) -> None:
        disable = (
            self.horizon_seconds
            if self.dynamic_disable_at is None
            else self.dynamic_disable_at
        )
        object.__setattr__(self, "dynamic_disable_at", disable)
        enable = self.dynamic_enable_at
        horizon = self.horizon_seconds
        # horizon==0: allow empty window (enable==disable==0) for CompleHorizon smoke.
        if horizon == 0:
            if enable != 0 or disable != 0:
                raise ValueError(
                    "when horizon_seconds==0, require dynamic_enable_at=="
                    "dynamic_disable_at==0"
                )
            return
        if enable < 0:
            raise ValueError(f"dynamic_enable_at must be >= 0, got {enable}")
        if not (enable < disable):
            raise ValueError(
                f"require dynamic_enable_at < dynamic_disable_at, "
                f"got {enable} < {disable}"
            )
        if disable > horizon:
            raise ValueError(
                f"dynamic_disable_at ({disable}) must be <= horizon_seconds ({horizon})"
            )

    def bind_to_env(self, env: dict) -> None:
        """Inject knobs under the names CPN string expressions already use."""
        env["vehicle_cap_max"] = self.vehicle_cap_max
        env["client_cap_full"] = self.client_cap_full
        env["client_cap_overflow"] = self.client_cap_overflow
        env["sensor_measure_period"] = self.sensor_measure_period
        env["dynamic_enabled"] = self.dynamic_enabled
        env["dynamic_max_attempts"] = self.dynamic_max_attempts
        env["horizon_seconds"] = self.horizon_seconds
        env["dynamic_enable_at"] = self.dynamic_enable_at
        env["dynamic_disable_at"] = self.dynamic_disable_at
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
        batch_algorithm: BatchAlgorithm | None = None,
        dynamic_algorithm: DynamicAlgorithm | None = None,
        vehicle_cap_max: int = vehicle_cap_max,
        client_cap_full: int = client_cap_full,
        client_cap_overflow: int = client_cap_overflow,
        sensor_measure_period: int = sensor_measure_period,
        dynamic_enabled: bool = False,
        dynamic_max_attempts: int = 3,
        horizon_seconds: int = 604800,
        dynamic_enable_at: int = 0,
        dynamic_disable_at: int | None = None,
        dynamic_handle_delay: int = 120,
        service_seconds: int = 180,
        unload_seconds: int = 360,
        p_high_0: int = P_HIGH_0,
        p_high_1: int = P_HIGH_1,
        p_high_2: int = P_HIGH_2,
        p_high_3: int = P_HIGH_3,
        p_normal: int = P_NORMAL,
        p_low: int = P_LOW,
    ) -> "NetConfig":
        """File-backed loaders from ``swmdcvrptw.sim_user`` paths, with overridable knobs."""
        import swmdcvrptw.sim_user as sim_user

        if batch_algorithm is None:
            if batch_routes_path is not None:
                routes_path = str(batch_routes_path)
            else:
                routes_path = sim_user.input_path_batch_routes()
            batch_algorithm = PretrainedBatchAlgorithm.from_path(routes_path)
        if dynamic_algorithm is None:
            dynamic_algorithm = DefaultDynamicAlgorithm()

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
            batch_algorithm=batch_algorithm,
            dynamic_algorithm=dynamic_algorithm,
            vehicle_cap_max=vehicle_cap_max,
            client_cap_full=client_cap_full,
            client_cap_overflow=client_cap_overflow,
            sensor_measure_period=sensor_measure_period,
            dynamic_enabled=dynamic_enabled,
            dynamic_max_attempts=dynamic_max_attempts,
            horizon_seconds=horizon_seconds,
            dynamic_enable_at=dynamic_enable_at,
            dynamic_disable_at=dynamic_disable_at,
            dynamic_handle_delay=dynamic_handle_delay,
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
    colset DYNAMIC_CLIENT_REQUEST = product CLIENT_REQUEST * INT timed;
    colset DYNAMIC_CLIENT_REQUESTS = list DYNAMIC_CLIENT_REQUEST;
    colset APPLY_REJECT = record c_id: CLIENT * r_time: TIME * overflow: BOOL * attempt: INT * reason: STRING timed;
    colset VEHICLE_ROUTE_UPDATE = record v_id: VEHICLE_ID * after_loc: LOCATION * updated_locs: LOCATIONS * expected_version: INT;
    colset VEHICLE_ROUTE_UPDATES = list VEHICLE_ROUTE_UPDATE;
    colset ROUTE_UPDATE_GROUP = record route_updates: VEHICLE_ROUTE_UPDATES * related_requests: DYNAMIC_CLIENT_REQUESTS timed;
    colset ROUTE_UPDATE_GROUPS = list ROUTE_UPDATE_GROUP;
    colset DYNAMIC_REQUEST_RESULT = record ignored_requests: DYNAMIC_CLIENT_REQUESTS * route_updates: ROUTE_UPDATE_GROUPS;
    colset ROUTE_UPDATE_RESULT = product VEHICLE_ROUTES * DYNAMIC_CLIENT_REQUESTS;
    colset PARTITION = time timed;
    colset METRIC_CLIENT_REQUEST = record c_id: CLIENT * r_time: TIME * overflow: BOOL;
    colset METRIC_CLIENT_REQUESTS = list METRIC_CLIENT_REQUEST;
    """
    parser = ColorSetParser()

    colorsets = parser.parse_definitions(cs_definitions)

    context = EvaluationContext(user_code=user_code)
    context.env["Token"] = Token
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
    # Remaining batch vehicle ids for the finish join (WriteInput → FinishVehicleRoute → RoutesFinished).
    place_objs['main.BatchVehicleIds'] = Place('main.BatchVehicleIds', colorsets['VEHICLE_IDS'])
    cpn.add_place(place_objs['main.BatchVehicleIds'])
    place_objs['main.BatchTrainEnabled'] = Place('main.BatchTrainEnabled', colorsets['E'])
    cpn.add_place(place_objs['main.BatchTrainEnabled'])
    place_objs['main.DynamicRequestEnabled'] = Place('main.DynamicRequestEnabled', colorsets['TOKEN'])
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
    # Metric collectors: one list token each (CurrentRoutes pattern).
    place_objs['metrics.ClientRequestSensor'] = Place(
        'metrics.ClientRequestSensor', colorsets['METRIC_CLIENT_REQUESTS']
    )
    cpn.add_place(place_objs['metrics.ClientRequestSensor'])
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
    place_objs['dynamic_algorithm.ApplyRejects'] = Place(
        'dynamic_algorithm.ApplyRejects', colorsets['APPLY_REJECT']
    )
    cpn.add_place(place_objs['dynamic_algorithm.ApplyRejects'])
    place_objs['init_route_states.Partitions'] = Place('init_route_states.Partitions', colorsets['PARTITION'])
    cpn.add_place(place_objs['init_route_states.Partitions'])
    place_objs['init_route_states.Init'] = Place('init_route_states.Init', colorsets['E'])
    cpn.add_place(place_objs['init_route_states.Init'])
    place_objs['init_clients.Init'] = Place('init_clients.Init', colorsets['E'])
    cpn.add_place(place_objs['init_clients.Init'])
    place_objs['init_vehicles.Init'] = Place('init_vehicles.Init', colorsets['E'])
    cpn.add_place(place_objs['init_vehicles.Init'])
    # One-shot week-start token (not a multi-period counter).
    place_objs['scheduler.RunStart'] = Place('scheduler.RunStart', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.RunStart'])
    # Bridges StartRun → DynamicPeriod (Petri nets cannot arc transition→transition).
    place_objs['scheduler.DynamicKick'] = Place('scheduler.DynamicKick', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.DynamicKick'])
    place_objs['scheduler.DisableToken'] = Place('scheduler.DisableToken', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.DisableToken'])
    place_objs['scheduler.HorizonEndToken'] = Place('scheduler.HorizonEndToken', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.HorizonEndToken'])
    place_objs['scheduler.HorizonCompleted'] = Place('scheduler.HorizonCompleted', colorsets['TOKEN'])
    cpn.add_place(place_objs['scheduler.HorizonCompleted'])
    trans_objs['main.AddVehicle'] = Transition(name='main.AddVehicle', guard=None, variables=['v_id', 'v_ids'],
                                               action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.AddVehicle'])
    trans_objs['main.AddClient'] = Transition(name='main.AddClient', guard=None, variables=['c_sts', 'cs', 'c'],
                                              action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.AddClient'])
    def action_set_state(inp, out):
        c_st = inp.c_st
        c_sts = inp.c_sts
        new_client_states, _updated_state = update_client_states(c_st, c_sts)
        out.cs_new = new_client_states

    trans_objs['main.SetState'] = Transition(name='main.SetState', guard=None,
                                             variables=['c_st', 'c_sts'],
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
                                                   variables=['r', 'c_sts', 'vrs'],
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
        v_ids = inp.v_ids
        out.v_ids1 = [v_id for v_id in v_ids if v_id != v["id"]]

    trans_objs['execute_route.FinishVehicleRoute'] = Transition(name='execute_route.FinishVehicleRoute',
                                                                guard=None,
                                                                variables=['v', 'v_ids'],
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
        guard='len(v_ids) == 0',
        variables=['v_ids'],
        action=None,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.RoutesFinished'])
    def action_park(inp, out):
        r = inp.r
        vrs = inp.vrs
        vehicle, clients, _ver = vehicle_route_product_parts(r)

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
                                                  variables=['r', 'vrs'],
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
        new_r = vehicle_route_product_token(new_vehicle, remaining_clients, ver)
        new_vrs = current_routes_upsert(vrs, new_r)

        out.vrs1 = new_vrs
        out.r1 = new_r
        out.t = drive_delay

    trans_objs['execute_route.Drive'] = Transition(
        name='execute_route.Drive',
        guard=(
            'len(r["_$2"]) > 0 and any('
            'rt["from"] == r["_$1"]["loc"]["id"] and rt["to"] == r["_$2"][0]["id"] '
            'for rt in rts)'
        ),
        variables=['r', 'vrs', 'rts'],
        action=action_drive,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.Drive'])
    def action_unload(inp, out):
        r = inp.r
        vehicle, clients, ver = vehicle_route_product_parts(r)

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
                                                    variables=['r', 'vrs'],
                                                    action=action_unload,
                                                    priority=P_NORMAL,
                                                    transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Unload'])
    trans_objs['execute_route.DropServedClient'] = Transition(
        name='execute_route.DropServedClient',
        guard=None,
        variables=['served_client'],
        action=None,
        priority=P_LOW,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.DropServedClient'])
    def action_wait_at_unload(inp, out):
        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtUnload'] = Transition(
        name='execute_route.WaitAtUnload', guard=None, variables=['r'],
        action=action_wait_at_unload,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.WaitAtUnload'])
    def action_wait_at_client(inp, out):
        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtClient'] = Transition(name='execute_route.WaitAtClient', guard=None,
                                                          variables=['r'],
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
        
        result = config.dynamic_algorithm.handle(
            dynamic_client_requests, vehicle_routes, city_map
        )
        
        if result is None:
            # Planner cannot insert: terminal on IgnoredUnableToHandle (attempt informational).
            res_obj = {
                "ignored_requests": [dcr_to_token(DynamicClientRequest(cr, attempt))],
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

    # attempt > dynamic_max_attempts is owned by Skip; without this both compete at priority 0.
    trans_objs['dynamic_algorithm.DynamicRequestHandle'] = Transition(
        name='dynamic_algorithm.DynamicRequestHandle',
        guard='len(vrs) > 0 and dcr["_$2"] <= dynamic_max_attempts',
        variables=['dcr', 'vrs', 'rts'],
        action=action_dynamic_algorithm_dynamic_request_handle,
        transition_delay=config.dynamic_handle_delay,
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
        result = config.dynamic_algorithm.apply(vehicle_routes, rug_obj)
        
        # Result is RouteUpdateResult record: (VEHICLE_ROUTES * DYNAMIC_CLIENT_REQUESTS)
        out.vrs1 = vehicle_routes_to_tokens(result.vehicle_routes.vehicle_routes)
        out.dcrs = [dcr_to_token(cr) for cr in result.retried_requests]
        reason = result.fail_reason or ""
        out.rejects = [
            {
                "c_id": cr.client_request.c_id,
                "r_time": cr.client_request.r_time,
                "overflow": cr.client_request.overflow,
                "attempt": cr.attempt,
                "reason": reason,
            }
            for cr in result.retried_requests
        ]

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
    trans_objs['dynamic_algorithm.Skip'] = Transition(
        name='dynamic_algorithm.Skip',
        guard='dcr["_$2"] > dynamic_max_attempts',
        variables=['dcr', 'vrs'],
        action=None,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['dynamic_algorithm.Skip'])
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
            vr for vr in config.batch_algorithm.load_routes()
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
        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtDepot'] = Transition(name='execute_route.WaitAtDepot', guard=None,
                                                         variables=['r'],
                                                         action=action_wait_at_depot,
                                                         priority=P_NORMAL,
                                                         transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtDepot'])
    # One-shot: kick off the single scheduled run (no period counter).
    # Fans out to BatchTrainEnabled (WriteInput fuse), DynamicKick→DynamicPeriod,
    # and HorizonEndToken (CompleteHorizon).
    trans_objs['scheduler.StartRun'] = Transition(name='scheduler.StartRun', guard=None,
                                                   variables=['tok'],
                                                   action=None,
                                                   priority=P_LOW,
                                                   transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.StartRun'])
    trans_objs['scheduler.DynamicPeriod'] = Transition(
        name='scheduler.DynamicPeriod',
        guard=None,
        variables=['tok'],
        action=None,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['scheduler.DynamicPeriod'])
    # P_HIGH_0 beats Accept/Measure (P_HIGH_1) so Disable wins at disable_at (half-open).
    trans_objs['scheduler.Disable'] = Transition(
        name='scheduler.Disable',
        guard=None,
        variables=['tok', 'i'],
        action=None,
        priority=P_HIGH_0,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['scheduler.Disable'])
    trans_objs['scheduler.CompleteHorizon'] = Transition(
        name='scheduler.CompleteHorizon',
        guard=None,
        variables=['tok'],
        action=None,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['scheduler.CompleteHorizon'])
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
    cpn.add_arc(Arc(source=trans_objs['main.SetState'], target=place_objs['main.ClientStates'], expression='[cs_new]'))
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
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Serving'], expression='r1@+t'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.ClientStates'], expression='[c_sts]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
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
    cpn.add_arc(Arc(source=place_objs['main.BatchVehicleIds'], target=trans_objs['execute_route.FinishVehicleRoute'],
                    expression='v_ids'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.FinishVehicleRoute'], target=place_objs['main.FreeVehicle'],
                    expression='v["id"]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.FinishVehicleRoute'], target=place_objs['main.BatchVehicleIds'],
                    expression='[v_ids1]'))
    cpn.add_arc(Arc(source=place_objs['main.BatchVehicleIds'], target=trans_objs['execute_route.RoutesFinished'],
                    expression='v_ids'))
    cpn.add_arc(
        Arc(
            source=trans_objs['execute_route.RoutesFinished'],
            target=place_objs['execute_route.FinishedRoutes'],
            expression='[1]',
        )
    )
    cpn.add_arc(Arc(source=place_objs['execute_route.Unloading'], target=trans_objs['execute_route.WaitAtUnload'],
                    expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtUnload'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Park'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Park'], expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.FinishedRoute'],
                    expression='free_vehicle_states'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.Depot'], expression='vrs2'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['main.CurrentRoutes'], expression='[vrs1]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Waiting'], target=trans_objs['execute_route.Drive'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['execute_route.Drive'], expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Drive'], expression='vrs'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['execute_route.Driving'], expression='r1@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.Map'], expression='rts'))
    # Fix Drive to deposit empty list tokens correctly when vrs1 is [].
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.CurrentRoutes'], expression='[vrs1]'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Unload'], expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Unload'], expression='vrs'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Unload'], target=place_objs['execute_route.Unloading'],
            expression='r1@+t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Unload'], target=place_objs['main.CurrentRoutes'],
                    expression='[vrs1]'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric_SC'], target=trans_objs['execute_route.DropServedClient'],
                    expression='served_client'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Depot'], target=trans_objs['execute_route.WaitAtDepot'], expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtDepot'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Serving'], target=trans_objs['execute_route.WaitAtClient'],
                    expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtClient'], target=place_objs['execute_route.Waiting'],
                    expression='r@+t'))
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
        Arc(
            source=trans_objs['dynamic_algorithm.ApplyRouteUpdate'],
            target=place_objs['dynamic_algorithm.ApplyRejects'],
            expression='rejects',
        )
    )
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
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableClients'],
                    expression='[cs]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableVehicles'],
                    expression='[v_ids]'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.BatchVehicleIds'],
                    expression='v_ids'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.PendingVehicleRoute'],
                    expression='r0'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.RunStart'], target=trans_objs['scheduler.StartRun'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.StartRun'], target=place_objs['scheduler.HorizonEndToken'],
                    expression='tok@+horizon_seconds'))
    # One-shot WriteInput fuse (consumed, never returned).
    cpn.add_arc(
        Arc(source=trans_objs['scheduler.StartRun'], target=place_objs['main.BatchTrainEnabled'], expression='tok'))
    cpn.add_arc(
        Arc(source=trans_objs['scheduler.StartRun'], target=place_objs['scheduler.DynamicKick'], expression='tok'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.DynamicKick'], target=trans_objs['scheduler.DynamicPeriod'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.DynamicPeriod'], target=place_objs['main.DynamicRequestEnabled'],
                    expression='tok@+dynamic_enable_at'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.DynamicPeriod'], target=place_objs['scheduler.DisableToken'],
                    expression='tok@+dynamic_disable_at'))
    cpn.add_arc(
        Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['scheduler.Disable'], expression='i'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.DisableToken'], target=trans_objs['scheduler.Disable'], expression='tok'))
    cpn.add_arc(Arc(source=place_objs['scheduler.HorizonEndToken'], target=trans_objs['scheduler.CompleteHorizon'],
                    expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.CompleteHorizon'], target=place_objs['scheduler.HorizonCompleted'],
                    expression='tok'))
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
    marking.set_tokens('metrics.ClientRequestSensor', [[]])
    marking.set_tokens('metrics.HandledDynamicRequests', [[]])
    # marking.set_tokens('main.Route', [''])
    # marking.set_tokens('main.BatchVehicleIds', [[]])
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
    marking.set_tokens('scheduler.RunStart', [1])

    return cpn, marking, context
