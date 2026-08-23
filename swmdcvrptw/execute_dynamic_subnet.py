"""Composable execute_route + dynamic_algorithm subnet for MTDVRPTW."""

from __future__ import annotations

from typing import Any, Dict

from cpnpy.cpn.cpn_imp import Arc, Place, Transition

from common.datatype import (
    ClientRequest,
    DynamicClientRequest,
    DynamicClientRequests,
    Location,
    Map,
    RouteKey,
    RouteMetadata,
    RouteUpdateGroup,
    VehicleRoutes,
    VehicleRouteUpdate,
)
from swmdcvrptw import cpn_tokens
from swmdcvrptw.sim_user import find_client_state, find_route

# Keep in sync with swmdcvrptw.mtdvrptw (avoid circular import).
P_HIGH_1 = 200
P_HIGH_2 = 300
P_HIGH_3 = 400
P_NORMAL = 1000
P_LOW = 10000


def not_handled_before(cr, m_handled) -> bool:
    """Accept guard: no prior handled request for this client at ``r_time`` or later."""
    return all(
        not (m["c_id"] == cr["c_id"] and m["r_time"] >= cr["r_time"])
        for m in m_handled
    )


def is_attempt_allowed(dcr, dynamic_max_attempts) -> bool:
    """Handle/Skip guard: DCR attempt counter is within ``dynamic_max_attempts``."""
    return dcr["_$2"] <= dynamic_max_attempts


def bind_dynamic_guard_helpers(env: dict) -> None:
    """Register guard callables under the names used in transition guard strings."""
    env["not_handled_before"] = not_handled_before
    env["is_attempt_allowed"] = is_attempt_allowed

# Always required by the subnet (full net and view).
REQUIRED_HUBS_CORE = (
    "main.ClientRequest",
    "main.PendingVehicleRoute",
    "main.Map",
    "main.FreeVehicle",
    "main.CurrentRoutes",
    "main.ClientStates",
    "main.ClientStateUpdate",
    "metrics.HandledDynamicRequests",
)

# Full-net only: batch finish-join + dynamic admit fuse (omitted from the view submodel).
REQUIRED_HUBS_BATCH_JOIN = (
    "main.BatchVehicleIds",
    "main.DynamicRequestEnabled",
)

REQUIRED_HUBS = REQUIRED_HUBS_CORE + REQUIRED_HUBS_BATCH_JOIN

VIEW_OMIT_PLACES = frozenset(
    {
        "execute_route.FinishedRoutes",
        "main.BatchVehicleIds",
        "main.DynamicRequestEnabled",
    }
)

VIEW_OMIT_TRANSITIONS = frozenset(
    {
        "execute_route.FinishVehicleRoute",
        "execute_route.RoutesFinished",
    }
)

REQUIRED_EXECUTE_CYCLE = (
    "execute_route.Driving",
    "execute_route.Unloading",
    "execute_route.Serving",
    "execute_route.Depot",
    "execute_route.Waiting",
)

BOUNDARY_HUBS = (
    "main.ClientRequest",
    "main.PendingVehicleRoute",
    "main.Map",
    "main.FreeVehicle",
)


def add_execute_dynamic_subnet(
    cpn,
    place_objs: Dict[str, Place],
    trans_objs: Dict[str, Transition],
    colorsets: Dict[str, Any],
    config,
    *,
    global_marking,
    include_metric_sc: bool = True,
    include_batch_join: bool = True,
) -> None:
    """Add execute_route.* + dynamic_algorithm.* places, transitions, and arcs.

    Caller must already have created the required hubs in ``place_objs`` / ``cpn``.
    When ``include_batch_join`` is False (view submodel), omit FinishVehicleRoute,
    RoutesFinished, FinishedRoutes, BatchVehicleIds, and DynamicRequestEnabled.
    """
    needed = REQUIRED_HUBS if include_batch_join else REQUIRED_HUBS_CORE
    missing = [n for n in needed if n not in place_objs]
    if missing:
        raise ValueError(f"add_execute_dynamic_subnet missing hubs: {missing}")

    # Bind adapter helpers as locals so nested actions close over them
    # (cpnpy rebinds action __globals__ to EvaluationContext.env).
    vehicle_route_product_token = cpn_tokens.vehicle_route_product_token
    vehicle_route_product_parts = cpn_tokens.vehicle_route_product_parts
    dynamic_client_request_product_parts = cpn_tokens.dynamic_client_request_product_parts
    tokens_to_vehicle_routes = cpn_tokens.tokens_to_vehicle_routes
    vehicle_routes_to_tokens = cpn_tokens.vehicle_routes_to_tokens
    dcr_to_token = cpn_tokens.dcr_to_token
    current_routes_remove = cpn_tokens.current_routes_remove
    current_routes_find = cpn_tokens.current_routes_find
    current_routes_upsert = cpn_tokens.current_routes_upsert
    delay_at_location = cpn_tokens.delay_at_location

    def remaining_from_current_routes(vrs, vehicle_id, fallback_clients, fallback_ver):
        cur_vr = current_routes_find(vrs, vehicle_id)
        if cur_vr is None:
            return fallback_clients, fallback_ver
        _vs, clients, ver = vehicle_route_product_parts(cur_vr)
        return clients, ver

    vehicle_cap_max = config.vehicle_cap_max
    client_cap_overflow = config.client_cap_overflow
    SERVICE_SECONDS = config.service_seconds
    UNLOAD_SECONDS = config.unload_seconds

    def wait_delay_at_location(route):
        now = global_marking.time
        return max(0, delay_at_location(route, now) - now)

    place_objs['execute_route.FinishedRoute'] = Place('execute_route.FinishedRoute', colorsets['VEHICLE_STATE'])
    cpn.add_place(place_objs['execute_route.FinishedRoute'])
    place_objs['execute_route.Driving'] = Place('execute_route.Driving', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Driving'])
    place_objs['execute_route.Unloading'] = Place('execute_route.Unloading', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Unloading'])
    place_objs['execute_route.Serving'] = Place('execute_route.Serving', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Serving'])
    if include_batch_join:
        place_objs['execute_route.FinishedRoutes'] = Place('execute_route.FinishedRoutes', colorsets['TOKEN'])
        cpn.add_place(place_objs['execute_route.FinishedRoutes'])
    place_objs['execute_route.ServedClient'] = Place('execute_route.ServedClient', colorsets['CLIENT'])
    cpn.add_place(place_objs['execute_route.ServedClient'])
    place_objs['execute_route.Depot'] = Place('execute_route.Depot', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Depot'])
    place_objs['execute_route.Waiting'] = Place('execute_route.Waiting', colorsets['VEHICLE_ROUTE'])
    cpn.add_place(place_objs['execute_route.Waiting'])
    if include_metric_sc:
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

    def action_start_route(inp, out):
        # No travel/wait delay: deposit on Driving at the current clock (``r1``, not ``r1@+t``).
        # ``out.t = global_marking.time`` would treat absolute time as a relative ``@+`` delay.
        out.r1 = inp.r
        out.vrs1 = current_routes_upsert(inp.vrs, inp.r)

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
        vehicle, r_clients, r_ver = vehicle_route_product_parts(r)
        clients, ver = remaining_from_current_routes(
            inp.vrs, vehicle["id"], r_clients, r_ver
        )
        orig_clients = clients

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

            new_ver = ver + 1 if next_locs != orig_clients else ver
            r1 = vehicle_route_product_token(zeroed_vehicle, next_locs, new_ver)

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

            new_ver = ver + 1 if next_locs != orig_clients else ver
            r1 = vehicle_route_product_token(reduced_vehicle, next_locs, new_ver)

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
    if include_batch_join:
        def action_finish_vehicle_route(inp, out):
            v = inp.v
            v_ids = inp.v_ids
            out.v_ids1 = [v_id for v_id in v_ids if v_id != v["id"]]

        trans_objs['execute_route.FinishVehicleRoute'] = Transition(
            name='execute_route.FinishVehicleRoute',
            guard=None,
            variables=['v', 'v_ids'],
            action=action_finish_vehicle_route,
            priority=P_LOW,
            transition_delay=0,
        )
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
        vehicle, r_clients, _ver = vehicle_route_product_parts(r)
        clients, _list_ver = remaining_from_current_routes(
            vrs, vehicle["id"], r_clients, 0
        )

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
            'any('
            'vr["_$1"]["id"] == r["_$1"]["id"] and len(vr["_$2"]) > 0 and any('
            'rt["from"] == r["_$1"]["loc"]["id"] and rt["to"] == vr["_$2"][0]["id"] '
            'for rt in rts) '
            'for vr in vrs)'
        ),
        variables=['r', 'vrs', 'rts'],
        action=action_drive,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['execute_route.Drive'])
    def action_unload(inp, out):
        r = inp.r
        vehicle, r_clients, r_ver = vehicle_route_product_parts(r)
        clients, ver = remaining_from_current_routes(
            inp.vrs, vehicle["id"], r_clients, r_ver
        )
        orig_clients = clients

        new_ver = ver + 1 if clients != orig_clients else ver
        new_r = vehicle_route_product_token(
            {
                "id": vehicle["id"],
                "cap": vehicle_cap_max,
                "dist_trvl": vehicle["dist_trvl"],
                "loc": vehicle["loc"],
            },
            clients,
            new_ver,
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
    if include_metric_sc:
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
        guard='len(vrs) > 0 and is_attempt_allowed(dcr, dynamic_max_attempts)',
        variables=['dcr', 'vrs', 'rts'],
        action=action_dynamic_algorithm_dynamic_request_handle,
        transition_delay=0,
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

    trans_objs['dynamic_algorithm.ApplyRouteUpdate'] = Transition(
        name='dynamic_algorithm.ApplyRouteUpdate',
        guard=None,
        variables=['vrs', 'rug'],
        action=action_dynamic_algorithm_apply_route_update,
        priority=P_NORMAL,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['dynamic_algorithm.ApplyRouteUpdate'])
    def action_accept(inp, out):
        out.m_handled = list(inp.m_handled) + [inp.cr]

    accept_vars = ['cr', 'i', 'm_handled'] if include_batch_join else ['cr', 'm_handled']
    trans_objs['dynamic_algorithm.Accept'] = Transition(
        name='dynamic_algorithm.Accept',
        guard='dynamic_enabled and not_handled_before(cr, m_handled)',
        variables=accept_vars,
        action=action_accept,
        priority=P_HIGH_1,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['dynamic_algorithm.Accept'])
    trans_objs['dynamic_algorithm.Skip'] = Transition(
        name='dynamic_algorithm.Skip',
        guard='not is_attempt_allowed(dcr, dynamic_max_attempts)',
        variables=['dcr'],
        action=None,
        transition_delay=0,
    )
    cpn.add_transition(trans_objs['dynamic_algorithm.Skip'])
    def action_wait_at_depot(inp, out):
        out.t = wait_delay_at_location(inp.r)

    trans_objs['execute_route.WaitAtDepot'] = Transition(name='execute_route.WaitAtDepot', guard=None,
                                                         variables=['r'],
                                                         action=action_wait_at_depot,
                                                         priority=P_NORMAL,
                                                         transition_delay=0)
    cpn.add_transition(trans_objs['execute_route.WaitAtDepot'])

    cpn.add_arc(Arc(source=place_objs['main.Map'], target=trans_objs['execute_route.StartRoute'], expression='rts'))
    cpn.add_arc(
        Arc(source=place_objs['main.FreeVehicle'], target=trans_objs['execute_route.StartRoute'], expression='v_id'))
    cpn.add_arc(Arc(source=place_objs['main.PendingVehicleRoute'], target=trans_objs['execute_route.StartRoute'],
                    expression='r'))
    cpn.add_arc(
        Arc(source=place_objs['main.CurrentRoutes'], target=trans_objs['execute_route.StartRoute'], expression='vrs'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['main.Map'], expression='[rts]'))
    cpn.add_arc(Arc(source=trans_objs['execute_route.StartRoute'], target=place_objs['execute_route.Driving'],
                    expression='r1'))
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
    if include_metric_sc:
        cpn.add_arc(Arc(source=trans_objs['execute_route.Serve'], target=place_objs['execute_route.Metric_SC'],
                    expression='served_client'))
    cpn.add_arc(
        Arc(source=trans_objs['execute_route.Serve'], target=place_objs['main.ClientStateUpdate'], expression='c_st'))
    cpn.add_arc(
        Arc(source=place_objs['execute_route.ServedClient'], target=trans_objs['execute_route.CancelPendingClient'],
            expression='c'))
    cpn.add_arc(Arc(source=place_objs['main.ClientRequest'], target=trans_objs['execute_route.CancelPendingClient'],
                    expression='cr'))
    if include_batch_join:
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
    if include_metric_sc:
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
    # Handle is a same-step read: always restore CurrentRoutes. Planning wait is the timed rug.
    cpn.add_arc(
        Arc(
            source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            target=place_objs['main.CurrentRoutes'],
            expression='[vrs]',
        )
    )
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
                    target=place_objs['dynamic_algorithm.IgnoredUnableToHandle'],
                    expression='dyn_req_res["ignored_requests"]'))
    cpn.add_arc(
        Arc(
            source=trans_objs['dynamic_algorithm.DynamicRequestHandle'],
            target=place_objs['dynamic_algorithm.RouteUpdateGroup'],
            expression='dyn_req_res["route_updates"] @+ dynamic_handle_delay',
        )
    )
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.RouteUpdateGroup'],
                    target=trans_objs['dynamic_algorithm.ApplyRouteUpdate'], expression='rug'))
    cpn.add_arc(
        Arc(
            source=place_objs['main.CurrentRoutes'],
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
    if include_batch_join:
        cpn.add_arc(Arc(source=place_objs['main.DynamicRequestEnabled'], target=trans_objs['dynamic_algorithm.Accept'],
                        expression='i'))
    cpn.add_arc(Arc(source=place_objs['metrics.HandledDynamicRequests'], target=trans_objs['dynamic_algorithm.Accept'],
                    expression='m_handled'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['dynamic_algorithm.InProgress'],
                    expression='[{"_$1": cr, "_$2": 1}]'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.ClientRequest'], expression='cr'))
    if include_batch_join:
        cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['main.DynamicRequestEnabled'],
                        expression='i'))
    cpn.add_arc(Arc(source=trans_objs['dynamic_algorithm.Accept'], target=place_objs['metrics.HandledDynamicRequests'],
                    expression='[m_handled]'))
    cpn.add_arc(Arc(source=place_objs['dynamic_algorithm.InProgress'], target=trans_objs['dynamic_algorithm.Skip'],
                    expression='dcr'))
    cpn.add_arc(
        Arc(source=trans_objs['dynamic_algorithm.Skip'], target=place_objs['dynamic_algorithm.IgnoredAttemptsExceeded'],
            expression='dcr'))

