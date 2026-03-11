from typing import Dict

from cpnpy.simulation.simu import simulate_until_deadlock
from cpnpy.visualization import visualizer

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import EvaluationContext, CPN, Marking, Place, Transition, Arc


def load_definitions_from_xml(cpn):
    with open("../../../xml_to_json.json", "r") as f:
        import json

        data = json.load(f)

        # ---------------------------------------------------------
        # 3. Places
        # ---------------------------------------------------------
    place_objs: Dict[str, Place] = {}

    for p in data.get("places", []):
        name = p["name"]
        cs_name = p["colorSet"]
        cs = colorsets[cs_name]  # will raise if unknown – good sanity check

        place = Place(name, cs)
        cpn.add_place(place)

        print(f"place_objs['{name}'] = Place('{name}', colorsets['{cs_name}'])")
        print(f"cpn.add_place(place_objs['{name}'])")

        place_objs[name] = place

    # ---------------------------------------------------------
    # 4. Transitions
    # ---------------------------------------------------------
    trans_objs: Dict[str, Transition] = {}

    for t in data.get("transitions", []):
        t_name = t["name"]
        guard = (t.get("guard") or "").strip()
        if guard == "":
            guard = None  # nicer for cpnpy if no guard

        variables = set()

        # input arcs
        for a in t.get("inArcs", []):
            expr = (a.get("expression") or "").strip()
            variables.add(expr)

        delay = t.get("transitionDelay", 0)

        action = t.get("action") or None

        tr = Transition(
            t_name,
            guard=guard,
            variables=list(variables),
            action=action,
            transition_delay=delay,
        )
        cpn.add_transition(tr)

        print(f"trans_objs['{t_name}'] = {tr}")
        print(f"cpn.add_transition(trans_objs['{t_name}'])")

        trans_objs[t_name] = tr

    # ---------------------------------------------------------
    # 5. Arcs
    # ---------------------------------------------------------
    for t in data.get("transitions", []):
        t_name = t["name"]
        tr = trans_objs[t_name]

        # input arcs
        for a in t.get("inArcs", []):
            p_name = a["place"]
            expr = (a.get("expression") or "").strip()
            p = place_objs[p_name]
            arc = Arc(p, tr, expr)
            cpn.add_arc(arc)

            cur_variables = set(tr.variables)
            cur_variables.add(expr)
            tr.variables = list(cur_variables)
            # trans_objs[t_name] = tr

            print(
                f"cpn.add_arc(Arc(source=place_objs['{p_name}'], target=trans_objs['{t_name}'], expression='{expr}'))")

        # output arcs
        for a in t.get("outArcs", []):
            p_name = a["place"]
            expr = (a.get("expression") or "").strip()
            p = place_objs[p_name]
            arc = Arc(tr, p, expr)
            cpn.add_arc(arc)

            print(
                f"cpn.add_arc(Arc(source=trans_objs['{t_name}'], target=place_objs['{p_name}'], expression='{expr}'))")

    # ---------------------------------------------------------
    # 6. Initial marking
    # ---------------------------------------------------------
    init = data.get("initialMarking", {})
    for p_name, info in init.items():
        tokens = info.get("tokens", [])
        # We ignore timestamps here; if you want them, you can extend this
        # with a custom setter that attaches timestamps to each token.
        if tokens:
            marking.set_tokens(p_name, tokens)

            print(f"marking.set_tokens('{p_name}', {tokens})")

    return place_objs, trans_objs


def execute(user_code):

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
    colset VEHICLE_ROUTES = list VEHICLE_ROUTE timed;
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
    place_objs['main.PendingVehicleRoute'] = Place('main.PendingVehicleRoute', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['main.PendingVehicleRoute'])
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
    place_objs['execute_route.Metric'] = Place('execute_route.Metric', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Metric'])
    place_objs['execute_route.Metric'] = Place('execute_route.Metric', colorsets['SERVED_CLIENT'])
    cpn.add_place(place_objs['execute_route.Metric'])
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
    trans_objs['main.SetState'] = Transition(name='main.SetState', guard=None, variables=['c_st', 'c_sts'],
                                             action="""
                                            new_client_states, updated_state = update_client_states(c_st, c_sts)
                                            is_full = updated_state["cap"] >= client_cap_full
                                            is_overflow = updated_state["cap"] >= client_cap_overflow
                                            
                                            metric = {
                                                "c_id": updated_state["id"],
                                                "s_time": time(),
                                                "cap": updated_state["cap"],
                                                "full": is_full,
                                                "overflow": is_overflow,
                                            }
                                            
                                            # CPN ML: metric_client_state := !metric_client_state ^^ [metric]
                                            # Python: append to global list
                                            metric_client_state.append(metric)
                                            
                                            # Provide value for output variable used in arc inscription
                                            c_sts_new = new_client_states
                                            """,
                                             # 'input(c_st, c_sts)\noutput(c_sts_new)\naction\nlet\n  val (new_client_states, updated_state) = update_client_states(c_st, c_sts)\n  val is_full = #cap updated_state >= client_cap_full\n  val is_overflow = #cap updated_state >= client_cap_overflow\nin\n  let\n    val metric = {c_id = #id updated_state, s_time = time(), cap = #cap updated_state, full = is_full, overflow = is_overflow}\n    val _ = metric_client_state := !metric_client_state ^^ [metric]\n  in\n    new_client_states\n  end\nend',
                                             transition_delay=0)
    cpn.add_transition(trans_objs['main.SetState'])
    trans_objs['main.MergeRequests'] = Transition(name='main.MergeRequests', guard='cr.c_id == cr1.c_id',
                                                  variables=['cr', 'cr1'],
                                                  action="""
min_r_time = cr["r_time"] if cr["r_time"] < cr1["r_time"] else cr1["r_time"]
merged_overflow = bool(cr["overflow"]) or bool(cr1["overflow"])

cr2 = {
    "c_id": cr["c_id"],
    "r_time": min_r_time,
    "overflow": merged_overflow,
}
""",  # 'input(cr, cr1);\noutput(cr2);\naction\nlet\n  val min_r_time = if #r_time cr < #r_time cr1 then #r_time cr else #r_time cr1\n  val merged_overflow = #overflow cr orelse #overflow cr1\nin\n  {c_id = #c_id cr, r_time = min_r_time, overflow = merged_overflow}\nend',
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['main.MergeRequests'])
    trans_objs['main.UpdateRoute'] = Transition(name='main.UpdateRoute', guard=None, variables=['rt', 'rts'],
                                                action=None, transition_delay=0)
    cpn.add_transition(trans_objs['main.UpdateRoute'])
    trans_objs['main.Metric'] = Transition(name='main.Metric',
                                           guard="""
                                           all(
    not (m["c_id"] == cr["c_id"] and m["r_time"] >= cr["r_time"])
    for m in metric_client_request_sensor
)
""", #'List.all (fn m => not (#c_id m = #c_id cr andalso #r_time m >= #r_time cr)) (!metric_client_request_sensor)',
                                           variables=['cr'],
                                           action="""
metric = {
    "c_id": cr["c_id"],
    "r_time": cr["r_time"],
    "overflow": cr["overflow"],
}

metric_client_request_sensor.append(metric)
""", # 'input(cr)\naction\nlet\n  val metric = {c_id = #c_id cr, r_time = #r_time cr, overflow = #overflow cr}\nin\n  metric_client_request_sensor := (!metric_client_request_sensor)^^[metric];\n  ()\nend;',
                                           transition_delay=0)
    cpn.add_transition(trans_objs['main.Metric'])
    trans_objs['main.Measure'] = Transition(name='main.Measure', guard='[dynamic_enabled]', variables=['c_sts', 'c'],
                                            action="""
c_st = find_client_state(c, c_sts)
""", #'input(c_sts, c)\noutput(c_st)\naction find_client_state(c, c_sts)',
                                            transition_delay=0)
    cpn.add_transition(trans_objs['main.Measure'])
    trans_objs['init_client_states.Load'] = Transition(name='init_client_states.Load', guard=None,
                                                       variables=['client_state_partition'],
                                                       action="""
# Open file containing CLIENT_STATE timed tokens
filename = input_path_client_states(client_state_partition)

data = []
with open(filename, "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue

        # CPN: CLIENT_STATE'timed.input_ms input_stream
        # Python: parse one token from the line
        token = parse_client_state_timed_ms(line)

        # CPN used "token ++ ..." (list concatenation), so we extend
        # depending on whether parser returns a list or a single token.
        if isinstance(token, list):
            data.extend(token)
        else:
            data.append(token)

# CPN: c0 := data;
c0 = data
""", #"input(client_state_partition)\naction \nlet \nval arq_ent = TextIO.openIn(input_path_client_states(client_state_partition)); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = CLIENT_STATE'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\nc0 := data;\n()\nend;",
                                                       transition_delay=0)
    cpn.add_transition(trans_objs['init_client_states.Load'])
    trans_objs['init_client_states.LoadPartitions'] = Transition(name='init_client_states.LoadPartitions', guard=None,
                                                                 variables=['1`1', 'csp0'],
                                                                 action="""
data = []

with open(input_path_client_state_partitions, "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue

        # CPN: PARTITION'timed.input_ms input_stream
        token = parse_partition_timed_ms(line)

        # CPN used token ++ ...
        if isinstance(token, list):
            data.extend(token)
        else:
            data.append(token)

# CPN: csp0 := data;
csp0 = data
                                                                 """, #"action \nlet \nval arq_ent = TextIO.openIn(input_path_client_state_partitions); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = PARTITION'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\ncsp0 := data;\n()\nend;",
                                                                 transition_delay=0)
    cpn.add_transition(trans_objs['init_client_states.LoadPartitions'])
    trans_objs['execute_route.StartRoute'] = Transition(name='execute_route.StartRoute', guard='[v_id = (#id (#1 r))]',
                                                        variables=['v_id', 'r', 'vrs', 'rts'],
                                                        action="""
r1 = r
t = time()
""", # 'input(vrs, r);\noutput(r1, t);\naction\nlet\nin\n(r, time())\nend',
                                                        transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.StartRoute'])
    trans_objs['execute_route.Serve'] = Transition(name='execute_route.Serve', guard=None, variables=['r', 'c_sts'],
                                                   action="""
(vehicle, clients, ver) = r

# metric: finished_drive
new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "finished_drive",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

# current client/location id
c = vehicle["loc"]["id"]

# find client state in list
client_state = find_client_state(c, c_sts)  # you already have this helper in env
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

    r1 = (zeroed_vehicle, next_locs, ver)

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

    r1 = (reduced_vehicle, next_locs, ver)

# output variables
c_st = c_st_update

                                                   """, # 'input(r, c_sts)\noutput(served_client, r1, c_st)\naction\n  let\n    val (vehicle, clients, ver) = r\n    val new_metric = {\n      v_id = #id vehicle,\n      loc = #id (#loc vehicle),\n      event = "finished_drive",\n      e_time = time()\n    }\n    val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\n\n    val c = #id (#loc vehicle)\n\n    val (served_client, r1, c_st_update) =\n      let\n        fun find_client_state (id: STRING, c_sts: CLIENT_STATES) : CLIENT_STATE =\n          case List.find (fn cs => #id cs = id) c_sts of\n            SOME cs => cs\n          | NONE => raise Fail ("Client state not found: " ^ id)\n\n        val client_state = find_client_state (c, c_sts)\n        val client_cap = #cap client_state\n        val overflow = #cap client_state >= client_cap_overflow\n        val unload_loc = {id = "unload", leave_at = 0}\n      in\n        if client_cap > #cap vehicle then\n          let\n            val zeroed_vehicle = {\n              id = #id vehicle,\n              cap = 0,\n              dist_trvl = #dist_trvl vehicle,\n              loc = #loc vehicle\n            }\n            val c_st_update = {\n              id = #id client_state,\n              cap = ~(#cap vehicle)\n            }\n            val next_locs =\n              if List.null clients orelse #id (hd clients) <> "unload"\n              then unload_loc :: clients\n              else clients\n            val served_client = {\n              v_id = #id vehicle,\n              c_id = #id client_state,\n              cap = #cap vehicle,\n              overflow = overflow,\n              done = false\n            }\n          in\n            (served_client, (zeroed_vehicle, next_locs, ver), c_st_update)\n          end\n        else\n          let\n            val reduced_vehicle = {\n              id = #id vehicle,\n              cap = #cap vehicle - client_cap,\n              dist_trvl = #dist_trvl vehicle,\n              loc = #loc vehicle\n            }\n            val c_st_update = {\n              id = #id client_state,\n              cap = ~client_cap\n            }\n            val next_locs =\n              if List.null clients andalso #cap reduced_vehicle < vehicle_cap_max\n              then [unload_loc]\n              else clients\n            val served_client = {\n              v_id = #id vehicle,\n              c_id = #id client_state,\n              cap = client_cap,\n              overflow = overflow,\n              done = true\n            }\n          in\n            (served_client, (reduced_vehicle, next_locs, ver), c_st_update)\n          end\n      end\n  in\n    (served_client, r1, c_st_update)\n  end',
                                                   transition_delay=180)
    cpn.add_transition(trans_objs['execute_route.Serve'])
    trans_objs['execute_route.CancelPendingClient'] = Transition(name='execute_route.CancelPendingClient',
                                                                 guard="""c == cr["c_id"]""", # '[c = #c_id cr]'
                                                                 variables=['cr', 'c'],
                                                                 action=None, transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.CancelPendingClient'])
    trans_objs['execute_route.FinishVehicleRoute'] = Transition(name='execute_route.FinishVehicleRoute',
                                                                guard="""
                                                                len(mm_batch["v_ids"]) > 0
                                                                """, # '[size (#v_ids mm_batch) > 0]',
                                                                variables=['mm_batch', 'v'],
                                                                action="""
mm_batch1 = {
    "day": mm_batch["day"],
    "v_ids": [v_id for v_id in mm_batch["v_ids"] if v_id != v["id"]],
} 
""", # 'input(v, mm_batch);\noutput(mm_batch1);\naction\n{day = #day mm_batch, v_ids = List.filter (fn v_id => v_id <> (#id v)) (#v_ids mm_batch)}',
                                                                transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.FinishVehicleRoute'])
    trans_objs['execute_route.RoutesFinished'] = Transition(name='execute_route.RoutesFinished',
                                                            guard="""
                                                            len(mm_batch["v_ids"]) == 0""", # '[size (#v_ids mm_batch) = 0]',
                                                            variables=['mm_batch'], action=None, transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.RoutesFinished'])
    trans_objs['execute_route.WaitAtUnload'] = Transition(name='execute_route.WaitAtUnload', guard=None,
                                                          variables=['r'],
                                                          action="""
vehicle_state = r[0]

new_metric = {
    "v_id": vehicle_state["id"],
    "loc": vehicle_state["loc"]["id"],
    "event": "unload",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

t = delay_at_location(r, time())
                                                          """, # 'input(r)\noutput(t)\naction \nlet\n  val new_metric = {\n    v_id = #id (#1 r),\n    loc = #id (#loc (#1 r)),\n    event = "unload",\n    e_time = time()\n  }\n  val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\nin\n  delay_at_location(r, time())\nend',
                                                          transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtUnload'])
    trans_objs['execute_route.Park'] = Transition(name='execute_route.Park', guard='r[0]["loc"]["id"] == "depot"', # '[#id (#loc (#1 r)) = "depot"]',
                                                  variables=['r', 'vrs'],
                                                  action="""
(vehicle, clients, _ver) = r

# metric: finished_drive
new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "finished_drive",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

if (len(clients) == 0) and (vehicle["cap"] == vehicle_cap_max):
    new_vrs = current_routes_remove(vrs, vehicle["id"])
    vrs1 = new_vrs
    vrs2 = []
    free_vehicle_states = [vehicle]
else:
    vrs1 = vrs
    vrs2 = [r]
    free_vehicle_states = []
""", #'input(r, vrs);\noutput(vrs1, vrs2, free_vehicle_states);\naction\nlet\n  val (vehicle, clients, _) = r\n  val new_metric = {\n    v_id = #id vehicle,\n    loc = #id (#loc vehicle),\n    event = "finished_drive",\n    e_time = time()\n  }\n  val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\nin\n  if List.null clients andalso #cap vehicle = vehicle_cap_max then\n    let\n      val new_vrs = current_routes_remove(vrs, #id vehicle)\n    in\n      (new_vrs, [], [vehicle])\n    end\n  else\n    (vrs, [r], [])\nend',
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Park'])
    trans_objs['execute_route.Drive'] = Transition(name='execute_route.Drive', guard=None,
                                                   variables=['r', 'vrs', 'rts'],
                                                   action="""
(vehicle, _clients_ignored, _ver_ignored) = r

cur_vr = current_routes_find(vrs, vehicle["id"])
(_vs_ignored, clients, ver) = cur_vr

# metric: finished_wait
new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "finished_wait",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

curLoc = vehicle["loc"]
nextLoc = clients[0]
remaining_clients = clients[1:]

route = find_route(curLoc["id"], nextLoc["id"], rts)

new_vehicle = {
    "id": vehicle["id"],
    "cap": vehicle["cap"],
    "dist_trvl": vehicle["dist_trvl"] + route["e_dist"],
    "loc": nextLoc,
}

t = time() + route["e_time"]
new_r = (new_vehicle, remaining_clients, ver)
new_vrs = current_routes_upsert(vrs, new_r)

# metric: drive route segment
new_metric = {
    "v_id": vehicle["id"],
    "s_loc": curLoc["id"],
    "e_loc": nextLoc["id"],
    "s_time": time(),
    "e_time": t,
    "drive_time": route["e_time"],
    "drive_distance": route["e_dist"],
}
metric_drive_route.append(new_metric)

# outputs
vrs1 = new_vrs
r1 = new_r
                                                   """,
                                                          # 'input(vrs, r, rts)\noutput(vrs1, r1, t)\naction\n  let\n    \n    val (vehicle, _, _) = r\n    val cur_vr = current_routes_find(vrs, #id vehicle)\n    val (_, clients, ver) = cur_vr\n\n    val new_metric = {\n    v_id = #id vehicle,\n    loc = #id (#loc vehicle),\n    event = "finished_wait",\n    e_time = time()\n    }\n    val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric];\n\n    val curLoc = #loc vehicle\n    val c = hd clients\n    val remaining_clients = tl clients\n    val nextLoc = c        \n    val route = find_route(#id curLoc, #id nextLoc, rts)\n\n    val new_vehicle = {\n      id = #id vehicle,\n      cap = #cap vehicle,\n      dist_trvl = #dist_trvl vehicle + #e_dist route,\n      loc = nextLoc\n    }\n\n    val t = time() + #e_time route\n    val new_r = (new_vehicle, remaining_clients, ver)\n    val new_vrs = current_routes_upsert(vrs, new_r)\n\n    val new_metric = {\n      v_id = #id vehicle,\n      s_loc = #id curLoc,\n      e_loc = #id nextLoc,\n      s_time = time(),\n      e_time = t,\n      drive_time = #e_time route,\n      drive_distance = #e_dist route\n    }\n    val _ = metric_drive_route := (!metric_drive_route)^^[new_metric];\n  in\n    (new_vrs, new_r, t)\n  end',
                                                   transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Drive'])
    trans_objs['execute_route.Unload'] = Transition(name='execute_route.Unload', guard='r[0]["loc"]["id"] == "unload"', #'[#id (#loc (#1 r)) = "unload"]',
                                                    variables=['r'],
                                                    action="""
(vehicle, clients, ver) = r

# metric: finished_drive
new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "finished_drive",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

new_r = (
    {
        "id": vehicle["id"],
        "cap": vehicle_cap_max,
        "dist_trvl": vehicle["dist_trvl"],
        "loc": vehicle["loc"],
    },
    clients,
    ver,
)

r1 = new_r
""", #'input(r);\noutput(r1);\naction\nlet\n  val (vehicle, clients, ver) = r\n  val new_metric = {\n    v_id = #id vehicle,\n    loc = #id (#loc vehicle),\n    event = "finished_drive",\n    e_time = time()\n  }\n  val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\n  val new_r = ({\n    id = #id vehicle, \n    cap = vehicle_cap_max, \n    dist_trvl = #dist_trvl vehicle, \n    loc = #loc vehicle}, \n    clients,\n    ver)\nin\n  (new_r)\nend',
                                                    transition_delay=360)
    cpn.add_transition(trans_objs['execute_route.Unload'])
    trans_objs['execute_route.Save'] = Transition(name='execute_route.Save', guard=None,
                                                  variables=['served_client', 'r'],
                                                  action="""
(vehicle, _clients_ignored, _ver_ignored) = r

metric = {
    "v_id": vehicle["id"],
    "dist_trvl": vehicle["dist_trvl"],
    "u_time": time(),
    "cap": vehicle_cap_max - vehicle["cap"],
}

metric_vehicle_unloads.append(metric)
                                                  """, # 'input(r);\naction\nlet\nval (vehicle, _, _) = r\nval metric = {\nv_id = #id vehicle,\ndist_trvl = #dist_trvl vehicle,\nu_time = time(),\ncap = vehicle_cap_max - #cap vehicle}\nin\nmetric_vehicle_unloads := (!metric_vehicle_unloads) ^^ [metric];\n()\nend',
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Save'])
    trans_objs['execute_route.Save'] = Transition(name='execute_route.Save', guard=None,
                                                  variables=['served_client', 'r'],
                                                  action="""
metric = {
    "v_id": served_client["v_id"],
    "c_id": served_client["c_id"],
    "cap": served_client["cap"],
    "overflow": served_client["overflow"],
    "done": served_client["done"],
    "s_time": time(),
}

metric_client_served.append(metric)
                                                  """, #'input(served_client)\naction\nlet\nval metric = {\nv_id = #v_id served_client,\nc_id = #c_id served_client,\ncap = #cap served_client,\noverflow = #overflow served_client,\ndone = #done served_client,\ns_time = time()\n}\nin\nmetric_client_served := (!metric_client_served) ^^ [metric];\n()\nend;',
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.Save'])
    trans_objs['execute_route.WaitAtDepot'] = Transition(name='execute_route.WaitAtDepot', guard=None, variables=['r'],
                                                         action="""
vehicle = r[0]

new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "depot",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

t = delay_at_location(r, time())
                                                         """, #'input(r)\noutput(t)\naction \nlet\n  val new_metric = {\n    v_id = #id (#1 r),\n    loc = #id (#loc (#1 r)),\n    event = "depot",\n    e_time = time()\n  }\n  val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\nin\n  delay_at_location(r, time())\nend',
                                                         transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtDepot'])
    trans_objs['execute_route.WaitAtClient'] = Transition(name='execute_route.WaitAtClient', guard=None,
                                                          variables=['r'],
                                                          action="""
vehicle = r[0]

new_metric = {
    "v_id": vehicle["id"],
    "loc": vehicle["loc"]["id"],
    "event": "serve",
    "e_time": time(),
}
metric_vehicle_state.append(new_metric)

t = delay_at_location(r, time())
                                                          """, # 'input(r)\noutput(t)\naction \nlet\n  val new_metric = {\n    v_id = #id (#1 r),\n    loc = #id (#loc (#1 r)),\n    event = "serve",\n    e_time = time()\n  }\n  val _ = metric_vehicle_state := (!metric_vehicle_state) ^^ [new_metric]\nin\n  delay_at_location(r, time())\nend',
                                                          transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtClient'])
    trans_objs['dynamic_algorithm.DynamicRequestHandle'] = Transition(name='dynamic_algorithm.DynamicRequestHandle',
                                                                      guard="len(vrs) > 0", #'[List.length vrs > 0]',
                                                                      variables=['dcr', 'vrs', 'rts'],
                                                                      action="""
current_time = time()

# Write inputs for external solver/service
write_dynamic_client_requests_to_file(
    output_path_dynamic_request_param_client_requests(current_time),
    [dcr],
)
write_map_to_file(
    output_path_dynamic_request_param_map(current_time),
    rts,
)
write_vehicle_routes_to_file(
    output_path_dynamic_request_param_current_routes(current_time),
    vrs,
)

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        token = parse_dynamic_request_result_line(line)
        # ML did: token ++ read_all_tokens => token is likely a list; handle both
        if isinstance(token, list):
            out.extend(token)
        else:
            out.append(token)
    return out

# Build message to external service (same fields/order as ML)
period_number = str(current_period)
vehicle_cap = str(vehicle_cap_max)
client_full_cap = str(client_cap_full)
client_overflow_cap = str(client_cap_overflow)
cur_time_str = str(current_time)

handle_dynamic_request(
    requests=DynamicClientRequests([DynamicClientRequest(
        client_request=ClientRequest:
    c_id: str
    r_time: int
    overflow: bool
    )]), 
    routes=VehicleRoutes(), 
    map=Map()
)


message = (
    "dynamic_request" + ";" +
    period_number + ";" +
    vehicle_cap + ";" +
    client_full_cap + ";" +
    client_overflow_cap + ";" +
    cur_time_str
)

# Request result filename from service
openConnection("ConDynamicRequest", "localhost", 9999)
send("ConDynamicRequest", message, stringEncode)
res_filename = receive("ConDynamicRequest", stringDecode)
send("ConDynamicRequest", "quit", stringEncode)
closeConnection("ConDynamicRequest")

# Read result file and parse tokens
with open(base_model_path + res_filename, "r", encoding="utf-8") as infile:
    data = read_all_tokens(infile)

dyn_req_res = ms_to_col(data)
                                                                      """, # 'input(dcr, vrs, rts);\noutput(dyn_req_res);\naction\nlet\n  val current_time = time();\n  val _ = write_dynamic_client_requests_to_file(\n            output_path_dynamic_request_param_client_requests(current_time),\n            [dcr]);\n  val _ = write_map_to_file(\n            output_path_dynamic_request_param_map(current_time),\n            rts);\n  val _ = write_vehicle_routes_to_file(\n            output_path_dynamic_request_param_current_routes(current_time),\n            vrs);\n\n  fun read_all_tokens file =\n    (case TextIO.inputLine file of\n       NONE => []\n     | SOME line =>\n         let\n           val input_stream = TextIO.openString line;\n           val token = DYNAMIC_REQUEST_RESULT.input_ms input_stream;\n           val _ = TextIO.closeIn input_stream;\n         in\n           token ++ read_all_tokens file\n         end);\n\n  val current_time = IntInf.toString (time());\n  val period_number = Int.toString (!current_period);\n  val vehicle_cap = IntInf.toString(vehicle_cap_max);\n  val client_full_cap = IntInf.toString(client_cap_full);\n  val client_overflow_cap = IntInf.toString(client_cap_overflow);\n  val message =\n    "dynamic_request" ^ ";" ^ period_number ^ ";" ^ vehicle_cap ^ ";" ^\n    client_full_cap ^ ";" ^ client_overflow_cap ^ ";" ^ current_time;\n\n  val _ = openConnection("ConDynamicRequest", "localhost", 9999);\n  val _ = send("ConDynamicRequest", message, stringEncode);\n  val res_filename = receive("ConDynamicRequest", stringDecode);\n  val _ = send("ConDynamicRequest", "quit", stringEncode);\n  val _ = closeConnection("ConDynamicRequest");\n\n  val infile = TextIO.openIn (base_model_path ^ res_filename);\n  val data = read_all_tokens infile;\n  val _ = TextIO.closeIn infile;\nin\n  ms_to_col data\nend;',
                                                                      transition_delay=120)
    cpn.add_transition(trans_objs['dynamic_algorithm.DynamicRequestHandle'])
    trans_objs['dynamic_algorithm.ApplyRouteUpdate'] = Transition(name='dynamic_algorithm.ApplyRouteUpdate', guard=None,
                                                                  variables=['vrs', 'rug'],
                                                                  action="""
current_time = time()

write_vehicle_routes_to_file(
    output_path_dynamic_request_param_current_routes(current_time),
    vrs,
)

write_route_update_group_to_file(
    output_path_apply_route_update_route_group_update_param_file(current_time),
    rug,
)

message = "apply_route_update" + ";" + str(current_time)

openConnection("ConApplyRouteUpdate", "localhost", 9999)
send("ConApplyRouteUpdate", message, stringEncode)
res_filename = receive("ConApplyRouteUpdate", stringDecode)
send("ConApplyRouteUpdate", "quit", stringEncode)
closeConnection("ConApplyRouteUpdate")

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        token = parse_route_update_result_line(line)
        # ML: token ++ read_all_tokens => token can be list; support both
        if isinstance(token, list):
            out.extend(token)
        else:
            out.append(token)
    return out

with open(base_model_path + res_filename, "r", encoding="utf-8") as infile:
    data = read_all_tokens(infile)

route_update_res = ms_to_col(data)

# CPN output: ( #1 route_update_res, #2 route_update_res )
vrs1 = route_update_res[0]
dcrs = route_update_res[1]
                                                                  """, # 'input(rug, vrs)\noutput(vrs1, dcrs)\naction\nlet\n  val current_time = time()\n  val _ = write_vehicle_routes_to_file(output_path_dynamic_request_param_current_routes(current_time), vrs)\n  val _ = write_route_update_group_to_file(\n              output_path_apply_route_update_route_group_update_param_file(current_time),\n              rug)\n\n  val message = "apply_route_update" ^ ";" ^ IntInf.toString (current_time)\n\n  val _ = openConnection("ConApplyRouteUpdate", "localhost", 9999);\n  val _ = send("ConApplyRouteUpdate", message, stringEncode);\n  val res_filename = receive("ConApplyRouteUpdate", stringDecode);\n  val _ = send("ConApplyRouteUpdate", "quit", stringEncode);\n  val _ = closeConnection("ConApplyRouteUpdate");\n\n  fun read_all_tokens file =\n    case TextIO.inputLine file of\n         NONE => []\n       | SOME line =>\n           let\n             val input_stream = TextIO.openString line\n             val token = ROUTE_UPDATE_RESULT.input_ms input_stream\n             val _ = TextIO.closeIn input_stream\n           in\n             token ++ read_all_tokens file\n           end\n\n  val infile = TextIO.openIn (base_model_path ^ res_filename)\n  val data = read_all_tokens infile\n  val _ = TextIO.closeIn infile\n\n  val route_update_res = ms_to_col data\nin\n  (#1 route_update_res, #2 route_update_res)\nend;',
                                                                  transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.ApplyRouteUpdate'])
    trans_objs['dynamic_algorithm.Accept'] = Transition(name='dynamic_algorithm.Accept',
                                                        guard="""dynamic_enabled and all(
    not (m["c_id"] == cr["c_id"] and m["r_time"] >= cr["r_time"])
    for m in handled_dynamic_client_requests
)""", # '[dynamic_enabled andalso List.all (fn m => not (#c_id m = #c_id cr andalso #r_time m >= #r_time cr)) (!handled_dynamic_client_requests)]',
                                                        variables=['cr', 'i'],
                                                        action="""
handled_dynamic_client_requests.append(cr)
                                                        """, # 'input(cr)\naction\nlet\nin\n  handled_dynamic_client_requests := (!handled_dynamic_client_requests)^^[cr];\n  ()\nend;',
                                                        transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.Accept'])
    trans_objs['dynamic_algorithm.Skip'] = Transition(name='dynamic_algorithm.Skip', guard='dcr[1] > 3', # '[#2 dcr > 3]',
                                                      variables=['dcr', 'vrs'], action=None, transition_delay=0)
    cpn.add_transition(trans_objs['dynamic_algorithm.Skip'])
    trans_objs['init_route_states.Load'] = Transition(name='init_route_states.Load', guard=None,
                                                      variables=['route_partition'],
                                                      action="""
filename = input_path_map(route_partition)

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        tok = parse_route_line(line)  # replaces ROUTE'timed.input_ms
        # ML uses token ++ rest; support tok being a list or a single token
        if isinstance(tok, list):
            out.extend(tok)
        else:
            out.append(tok)
    return out

with open(filename, "r", encoding="utf-8") as f:
    data = read_all_tokens(f)

r0 = data

                                                      """, # "input(route_partition)\naction \nlet \nval arq_ent = TextIO.openIn(input_path_map(route_partition)); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = ROUTE'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\nr0 := data;\n()\nend;",
                                                      transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.Load'])
    trans_objs['init_route_states.LoadPartitions'] = Transition(name='init_route_states.LoadPartitions', guard=None,
                                                                variables=['1`1', 'rp0'],
                                                                action="""
filename = input_path_map_partitions

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        # maybe parse_partition_line(line) ?
        tok = parse_partition_timed_ms(line)  # replaces PARTITION'timed.input_ms
        # support tok as list or single token
        if isinstance(tok, list):
            out.extend(tok)
        else:
            out.append(tok)
    return out

with open(filename, "r", encoding="utf-8") as f:
    data = read_all_tokens(f)

rp0 = data

                                                                """, # "action \nlet \nval arq_ent = TextIO.openIn(input_path_map_partitions); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = PARTITION'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\nrp0 := data;\n()\nend;",
                                                                transition_delay=0)
    cpn.add_transition(trans_objs['init_route_states.LoadPartitions'])
    trans_objs['init_clients.Load'] = Transition(name='init_clients.Load', guard=None, variables=['1`1', 'cl0'],
                                                 action="""
filename = input_path_clients

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        tok = parse_client_line(line)  # replaces CLIENT'timed.input_ms
        # ML: token ++ rest
        if isinstance(tok, list):
            out.extend(tok)
        else:
            out.append(tok)
    return out

with open(filename, "r", encoding="utf-8") as f:
    data = read_all_tokens(f)

cl0 = data

                                                 """, # "action \nlet \nval arq_ent = TextIO.openIn(input_path_clients); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = CLIENT'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\ncl0 := data;\n()\nend;",
                                                 transition_delay=0)
    cpn.add_transition(trans_objs['init_clients.Load'])
    trans_objs['init_vehicles.Load'] = Transition(name='init_vehicles.Load', guard=None, variables=['1`1', 'vid0'],
                                                  action="""
filename = input_path_vehicles

def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        tok = parse_vehicle_id_ms(line)  # replaces VEHICLE_ID'timed.input_ms
        # ML: token ++ rest
        if isinstance(tok, list):
            out.extend(tok)
        else:
            out.append(tok)
    return out

with open(filename, "r", encoding="utf-8") as f:
    data = read_all_tokens(f)

vid0 = data
                                                  """, # "action \nlet \nval arq_ent = TextIO.openIn(input_path_vehicles); \n\nfun read_all_tokens file =\ncase TextIO.inputLine file of\nNONE => empty\n| SOME line =>\nlet\nval input_stream = TextIO.openString line\nval token = VEHICLE_ID'timed.input_ms input_stream\nval _ = TextIO.closeIn input_stream\nin\ntoken ++ read_all_tokens file\nend;\n\nval data = read_all_tokens arq_ent;\nval _ = TextIO.closeIn arq_ent;\nin\nvid0 := data;\n()\nend;",
                                                  transition_delay=0)
    cpn.add_transition(trans_objs['init_vehicles.Load'])
    trans_objs['batch_algorithm.WriteInput'] = Transition(name='batch_algorithm.WriteInput', guard=None,
                                                          variables=['cs', 'v_ids', 'i'],
                                                          action="""

routes = create_batch_weekly_routes(
    client_contracts: List[ClientContract],
    vehicle_contracts: List[VehicleContract],
    maps: Dict[int, Map],              # time→Map (arcs among {"depot","unload"}∪clients)
    service_client_sec: int = SERVICE_SECONDS,
    unload_sec: int = UNLOAD_SECONDS,
    time_grid_step_sec: int = 3600,    # candidate period start grid
    max_unload_copies_per_period: int = 8,
    unload_fixed_penalty: int = 0,     # optional small cost to discourage extra unloads/periods
    min_load_ratio_at_unload: float = 0.0,  # 0.0 to disable; try 0.3–0.6 to avoid near-empty unloads
    # model size & speed knobs
    scheduling_windows: Optional[List[Tuple[int, int]]] = None,  # allowed start windows for working periods
    fixed_snapshot_time: Optional[int] = None,                   # if set, freeze travel at this snapshot
    max_periods_per_vehicle: Optional[int] = None,               # cap number of clones per vehicle (now enforced IN MODEL)
    # solver knobs
    max_time_sec: float = 300.0,
    num_workers: int = 8,
    log_search: bool = True,
) -> List[ScheduledRoute]:


# inputs: cs, v_ids
# globals expected: current_period, base_model_path, vehicle_cap_max, client_cap_full, client_cap_overflow
# helpers expected: write_clients_to_file, write_vehicles_to_file
# helpers expected: output_path_batch_model_param_clients, output_path_batch_model_param_vehicles
# socket helpers expected: openConnection, send, receive, closeConnection, stringEncode, stringDecode
# time() expected to return IntInf-like integer (python int is fine)
# parser expected: parse_vehicle_route_line (replaces VEHICLE_ROUTE'timed.input_ms)

period = current_period  # (in ML: !current_period)

# Write params to files
write_clients_to_file(output_path_batch_model_param_clients(period), cs)
write_vehicles_to_file(output_path_batch_model_param_vehicles(period), v_ids)


# Build message
current_time = str(time())
start_time = str(time())
end_time = str(time() + 604800)
day_number = str(current_period)
vehicle_cap = str(vehicle_cap_max)
client_full_cap = str(client_cap_full)
client_overflow_cap = str(client_cap_overflow)

message = (
    "batch_routes"
    + ";" + day_number
    + ";" + vehicle_cap
    + ";" + client_full_cap
    + ";" + client_overflow_cap
    + ";" + current_time
    + ";" + start_time
    + ";" + end_time
)

# Socket roundtrip
openConnection("ConBatch", "localhost", 9999)
send("ConBatch", message, stringEncode)
res_filename = receive("ConBatch", stringDecode)
send("ConBatch", "quit", stringEncode)
closeConnection("ConBatch")

# Read resulting vehicle routes from file
def read_all_tokens(file_obj):
    out = []
    for line in file_obj:
        line = line.strip()
        if not line:
            continue
        tok = parse_vehicle_route_line(line)  # replaces VEHICLE_ROUTE'timed.input_ms
        if isinstance(tok, list):
            out.extend(tok)
        else:
            out.append(tok)
    return out

result_path = base_model_path + res_filename
with open(result_path, "r", encoding="utf-8") as f:
    data = read_all_tokens(f)

# ML: batch_routes := data; ()
batch_routes = data

                                                          """, # 'input(cs, v_ids);\naction\nlet\n\n  val period = !current_period;\n  val _ = write_clients_to_file(output_path_batch_model_param_clients(period), cs)\n  val _ = write_vehicles_to_file(output_path_batch_model_param_vehicles(period), v_ids)\n  \n  val current_time = IntInf.toString (time())\n  val start_time = IntInf.toString(time())\n  val end_time = IntInf.toString(time() + 604800)\n  val day_number = Int.toString (!current_period)\n  val vehicle_cap = IntInf.toString(vehicle_cap_max)\n  val client_full_cap = IntInf.toString(client_cap_full)\n  val client_overflow_cap = IntInf.toString(client_cap_overflow)\n  val message = "batch_routes" ^ ";" ^ day_number ^ ";" ^ vehicle_cap ^ ";" ^ client_full_cap ^ ";" ^ client_overflow_cap ^ ";" ^ current_time ^ ";" ^ start_time ^ ";" ^ end_time\n\n  val _ = openConnection("ConBatch", "localhost", 9999);\n  val _ = send("ConBatch", message, stringEncode);\n  val res_filename = receive("ConBatch", stringDecode);\n  val _ = send("ConBatch", "quit", stringEncode);\n  val _ = closeConnection("ConBatch");\n\n  fun read_all_tokens file =\n    case TextIO.inputLine file of\n      NONE => []\n    | SOME line =>\n  let\n    val input_stream = TextIO.openString line\n    val token = VEHICLE_ROUTE\'timed.input_ms input_stream\n    val _ = TextIO.closeIn input_stream\n  in\n    token ++ read_all_tokens file\n  end\n\n  val infile = TextIO.openIn (base_model_path ^ res_filename)\n  val data = read_all_tokens infile\n  val _ = TextIO.closeIn infile\nin\n  batch_routes := data;\n  ()\nend;',
                                                          transition_delay=0)
    cpn.add_transition(trans_objs['batch_algorithm.WriteInput'])
    trans_objs['scheduler.ScheduleNext'] = Transition(name='scheduler.ScheduleNext', guard=None, variables=['tok'],
                                                      action="""current_period = tok""", # 'input(tok)\naction\ncurrent_period := tok',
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
    trans_objs['scheduler.WriteMetrics'] = Transition(name='scheduler.WriteMetrics', guard=None, variables=['tok'],
                                                      action="""
# Flush metrics to files for the current period
write_metric_drive_routes_to_file(
    output_path_metric_drive_routes(current_period),
    metric_drive_route
)

write_metric_vehicle_unloads_to_file(
    output_path_metric_vehicle_unloads(current_period),
    metric_vehicle_unloads
)

write_metric_client_states_to_file(
    output_path_metric_client_states(current_period),
    metric_client_state
)

write_metric_vehicle_states_to_file(
    output_path_metric_vehicle_states(current_period),
    metric_vehicle_state
)

# These were commented out in CPN ML – intentionally skipped
# write_metric_client_requests_to_file(
#     output_path_metric_client_requests(current_period),
#     metric_client_request
# )
# write_metric_client_requests_to_file(
#     output_path_metric_client_requests_sensor(current_period),
#     metric_client_request_sensor
# )

write_metric_client_served_to_file(
    output_path_metric_client_served(current_period),
    metric_client_served
)

# Reset metrics (CPN: := [])
metric_drive_route = []
metric_vehicle_unloads = []
metric_client_state = []
metric_vehicle_state = []
metric_client_request = []
metric_client_request_sensor = []
metric_client_served = []

                                                      """, # 'action\nlet\n  val _ = write_metric_drive_routes_to_file(output_path_metric_drive_routes(!current_period), !metric_drive_route);\n  val _ = write_metric_vehicle_unloads_to_file(output_path_metric_vehicle_unloads(!current_period), !metric_vehicle_unloads);\n  val _ = write_metric_client_states_to_file(output_path_metric_client_states(!current_period), !metric_client_state);\n  val _ = write_metric_vehicle_states_to_file(output_path_metric_vehicle_states(!current_period), !metric_vehicle_state);\n  (* val _ = write_metric_client_requests_to_file(output_path_metric_client_requests(!current_period), !metric_client_request); *)\n  (* val _ = write_metric_client_requests_to_file(output_path_metric_client_requests_sensor(!current_period), !metric_client_request_sensor); *)\n  val _ = write_metric_client_served_to_file(output_path_metric_client_served(!current_period), !metric_client_served);\nin\n  metric_drive_route := [];\n  metric_vehicle_unloads := [];\n  metric_client_state := [];\n  metric_vehicle_state := [];\n  metric_client_request := [];\n  metric_client_request_sensor := [];\n  metric_client_served := [];\n()\nend;',
                                                      transition_delay=0)
    cpn.add_transition(trans_objs['scheduler.WriteMetrics'])
    cpn.add_arc(
        Arc(source=place_objs['main.AvailableVehicles'], target=trans_objs['main.AddVehicle'], expression='v_ids'))
    cpn.add_arc(
        Arc(source=place_objs['main.RegisteredVehicles'], target=trans_objs['main.AddVehicle'], expression='v_id'))
    cpn.add_arc(Arc(source=trans_objs['main.AddVehicle'], target=place_objs['main.AvailableVehicles'],
                    expression='v_id::v_ids'))
    cpn.add_arc(Arc(source=trans_objs['main.AddVehicle'], target=place_objs['main.FreeVehicle'], expression='v_id'))
    cpn.add_arc(Arc(source=place_objs['main.RegisteredClients'], target=trans_objs['main.AddClient'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.AddClient'], expression='c_sts'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableClients'], target=trans_objs['main.AddClient'], expression='cs'))
    cpn.add_arc(Arc(source=trans_objs['main.AddClient'], target=place_objs['main.ClientStates'],
                    expression='{id = c, cap = 0}::c_sts'))
    cpn.add_arc(
        Arc(source=trans_objs['main.AddClient'], target=place_objs['main.AvailableClients'], expression='c::cs'))
    cpn.add_arc(Arc(source=trans_objs['main.AddClient'], target=place_objs['main.SensorScheduler'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.SetState'], expression='c_sts'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStateUpdate'], target=trans_objs['main.SetState'], expression='c_st'))
    cpn.add_arc(Arc(source=trans_objs['main.SetState'], target=place_objs['main.ClientStates'], expression='c_sts_new'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.MergeRequests'], expression='cr1'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.MergeRequests'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['main.MergeRequests'], target=place_objs['main.ClientRequest'], expression='cr2'))
    cpn.add_arc(Arc(source=place_objs['main.Route'], target=trans_objs['main.UpdateRoute'], expression='rt'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['main.UpdateRoute'], expression='rts'))
    cpn.add_arc(Arc(source=trans_objs['main.UpdateRoute'], target=place_objs['main.Map'],
                    expression='update_route_map(rt, rts)'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['main.Metric'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['main.Metric'], target=place_objs['main.ClientRequest'], expression='cr'))
    cpn.add_arc(Arc(source=place_objs['main.SensorScheduler'], target=trans_objs['main.Measure'], expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientStates'], target=trans_objs['main.Measure'], expression='c_sts'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.SensorScheduler'],
                    expression='c@+sensor_measure_period'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.ClientStates'], expression='c_sts'))
    cpn.add_arc(Arc(source=trans_objs['main.Measure'], target=place_objs['main.ClientRequest'],
                    expression='if #cap c_st >= client_cap_full then 1`{c_id =  # id c_st, r_time = time(), overflow = (#cap c_st >= client_cap_overflow)}  else empty '))
    cpn.add_arc(Arc(source=place_objs['init_client_states.Partitions'], target=trans_objs['init_client_states.Load'],
                    expression='client_state_partition'))
    cpn.add_arc(Arc(source=trans_objs['init_client_states.Load'], target=place_objs['main.ClientStateUpdate'],
                    expression='c0'))
    cpn.add_arc(
        Arc(source=place_objs['init_client_states.Init'], target=trans_objs['init_client_states.LoadPartitions'],
            expression='1'))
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
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['main.Map'], expression='rts'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['execute_route.Driving'],
                    expression='r1@t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['main.CurrentRoutes'],
                    expression='r1::vrs'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Serve'], expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.ClientStates'], target=trans_objs['execute_route.Serve'], expression='c_sts'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Serving'], expression='r1'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.ClientStates'], expression='c_sts'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.ServedClient'],
                    expression='#c_id served_client'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Metric'],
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
                    expression='#id v'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.FinishVehicleRoute'], target=place_objs['main.ModelMeta'],
                    expression='mm_batch1'))
    cpn.add_arc(Arc(source=place_objs['main.ModelMeta'], target=trans_objs['execute_route.RoutesFinished'],
                    expression='mm_batch'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.RoutesFinished'], target=place_objs['execute_route.FinishedRoutes'],
            expression='1`(#day mm_batch)@(time())'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Unloading'], target=trans_objs['execute_route.WaitAtUnload'],
                    expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtUnload'], target=place_objs['execute_route.Waiting'],
                    expression='r@t'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Park'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Park'], expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.FinishedRoute'],
                    expression='free_vehicle_states'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['execute_route.Depot'], expression='vrs2'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Park'], target=place_objs['main.CurrentRoutes'], expression='vrs1'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Waiting'], target=trans_objs['execute_route.Drive'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['execute_route.Drive'], expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.Drive'], expression='vrs'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['execute_route.Driving'], expression='r1@t'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.Map'], expression='rts'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Drive'], target=place_objs['main.CurrentRoutes'], expression='vrs1'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Driving'], target=trans_objs['execute_route.Unload'], expression='r'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Unload'], target=place_objs['execute_route.Unloading'], expression='r1'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Unload'], target=place_objs['execute_route.Metric'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric'], target=trans_objs['execute_route.Save'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric'], target=trans_objs['execute_route.Save'],
                    expression='served_client'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric'], target=trans_objs['execute_route.Save'], expression='r'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Metric'], target=trans_objs['execute_route.Save'],
                    expression='served_client'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.Depot'], target=trans_objs['execute_route.WaitAtDepot'], expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtDepot'], target=place_objs['execute_route.Waiting'],
                    expression='r@t'))
    cpn.add_arc(Arc(source=place_objs['execute_route.Serving'], target=trans_objs['execute_route.WaitAtClient'],
                    expression='r'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.WaitAtClient'], target=place_objs['execute_route.Waiting'],
                    expression='r@t'))
    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.InProgress'],
                    target=trans_objs['dynamic_algorithm.DynamicRequestHandle'], expression='dcr'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'], target=place_objs['main.Map'],
                    expression='rts'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'], target=place_objs['main.CurrentRoutes'],
            expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    target=place_objs['dynamic_algorithm.IgnoredUnableToHandle'],
                    expression='#ignored_requests dyn_req_res'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    target=place_objs['dynamic_algorithm.RouteUpdateGroup'], expression='#route_updates dyn_req_res'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.RouteUpdateGroup'],
                    target=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], expression='rug'))
    cpn.add_arc(Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['dynamic_algorithm.ApplyRouteUpdate'],
                    expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], target=place_objs['main.CurrentRoutes'],
                    expression='vrs1'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], target=place_objs['dynamic_algorithm.InProgress'],
            expression='dcrs'))
    cpn.add_arc(
        Arc(source=place_objs['main.ClientRequest'], target=trans_objs['dynamic_algorithm.Accept'], expression='cr'))
    cpn.add_arc(Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['dynamic_algorithm.Accept'],
                    expression='i'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['dynamic_algorithm.InProgress'],
                    expression='(cr, 1)'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.ClientRequest'], expression='cr'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.DynamicRequestEnabled'],
                    expression='i'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.InProgress'], target=trans_objs['dynamic_algorithm.Skip'],
                    expression='dcr'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['dynamic_algorithm.Skip'], expression='vrs'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Skip'], target=place_objs['dynamic_algorithm.IgnoredAttemptsExceeded'],
            expression='dcr'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Skip'], target=place_objs['main.CurrentRoutes'], expression='vrs'))
    cpn.add_arc(Arc(source=place_objs['init_route_states.Partitions'], target=trans_objs['init_route_states.Load'],
                    expression='route_partition'))
    cpn.add_arc(Arc(source=trans_objs['init_route_states.Load'], target=place_objs['main.Route'], expression='(!r0)'))
    cpn.add_arc(Arc(source=place_objs['init_route_states.Init'], target=trans_objs['init_route_states.LoadPartitions'],
                    expression='1'))
    cpn.add_arc(
        Arc(source=trans_objs['init_route_states.LoadPartitions'], target=place_objs['init_route_states.Partitions'],
            expression='rp0'))
    cpn.add_arc(Arc(source=place_objs['init_clients.Init'], target=trans_objs['init_clients.Load'], expression='1'))
    cpn.add_arc(
        Arc(source=trans_objs['init_clients.Load'], target=place_objs['main.RegisteredClients'], expression='cl0'))
    cpn.add_arc(Arc(source=place_objs['init_vehicles.Init'], target=trans_objs['init_vehicles.Load'], expression='1'))
    cpn.add_arc(Arc(source=trans_objs['init_vehicles.Load'], target=place_objs['main.RegisteredVehicles'],
                    expression='vid0'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableClients'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='cs'))
    cpn.add_arc(Arc(source=place_objs['main.AvailableVehicles'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='v_ids'))
    cpn.add_arc(Arc(source=place_objs['main.BatchTrainEnabled'], target=trans_objs['batch_algorithm.WriteInput'],
                    expression='i'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableClients'],
                    expression='cs'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.AvailableVehicles'],
                    expression='v_ids'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.ModelMeta'],
                    expression='{day=(!current_period),v_ids=v_ids}'))
    cpn.add_arc(Arc(source=trans_objs['batch_algorithm.WriteInput'], target=place_objs['main.PendingVehicleRoute'],
                    expression='(!batch_routes)'))
    cpn.add_arc(
        Arc(source=place_objs['scheduler.Period'], target=trans_objs['scheduler.ScheduleNext'], expression='tok'))
    cpn.add_arc(Arc(source=trans_objs['scheduler.ScheduleNext'], target=place_objs['scheduler.Period'],
                    expression='(tok+1)@+604800'))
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
    cpn.add_arc(Arc(source=trans_objs['scheduler.WriteMetrics'], target=place_objs['scheduler.PeriodCompleted'],
                    expression='tok'))
    # marking.set_tokens('main.FreeVehicle', []) # ['empty', '']
    # marking.set_tokens('main.ClientRequest', []) # ['empty', '']
    marking.set_tokens('main.AvailableVehicles', ['[]']) # ['empty', '']
    marking.set_tokens('main.AvailableClients', ['[]']) # ['empty', '']
    marking.set_tokens('main.ClientStates', ['[]'])
    # marking.set_tokens('main.RegisteredClients', []) # ['empty']
    # marking.set_tokens('main.RegisteredVehicles', []) # ['empty']
    # marking.set_tokens('main.ClientStateUpdate', [''])
    marking.set_tokens('main.Map', ['[]'])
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




    viz = visualizer.CPNGraphViz()
    viz.apply(cpn, marking, format="pdf")
    # viz.view()
    viz.view_interactive()

    simulate_until_deadlock(cpn, marking, context)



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


    user_mod = load_user_module(
        project_src="../../..",
        entry_module="global"
    )

    execute(user_mod)