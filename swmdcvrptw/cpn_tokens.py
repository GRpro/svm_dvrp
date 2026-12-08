"""CPN product-token adapters — Petri-net encoding, not business logic.

Business code should use domain types from ``datatype`` / ``swmdcvrptw.sim_user``.
This module converts between those domain objects and cpnpy product-token shapes
(``_$1`` / ``_$2`` / ``_$3``).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

from common.datatype import Location, Locations, VehicleRoute, VehicleState


ProductToken = Dict[str, Any]
RouteToken = Union[ProductToken, tuple]


def vehicle_route_product_token(vs_rec: dict, locs_list: list, version: int) -> ProductToken:
    return {"_$1": vs_rec, "_$2": locs_list, "_$3": version}


def vehicle_route_product_parts(v_tok: RouteToken):
    if isinstance(v_tok, dict):
        return v_tok["_$1"], v_tok["_$2"], v_tok["_$3"]
    return v_tok[0], v_tok[1], v_tok[2]


def dynamic_client_request_product_token(cr_rec: dict, attempt: int) -> ProductToken:
    return {"_$1": cr_rec, "_$2": attempt}


def dynamic_client_request_product_parts(dcr_tok: RouteToken):
    if isinstance(dcr_tok, dict):
        return dcr_tok["_$1"], dcr_tok["_$2"]
    return dcr_tok[0], dcr_tok[1]


def vehicle_route_vehicle(route: RouteToken):
    if isinstance(route, dict):
        return route["_$1"]
    return route[0]


def vehicle_route_locations(route: RouteToken):
    if isinstance(route, dict):
        return route["_$2"]
    return route[1]


def vehicle_route_version(route: RouteToken):
    if isinstance(route, dict):
        return route["_$3"]
    return route[2]


def current_routes_upsert(routes: List, route: RouteToken) -> List:
    vehicle_id = vehicle_route_vehicle(route)["id"]
    return [route] + [r for r in routes if vehicle_route_vehicle(r)["id"] != vehicle_id]


def current_routes_remove(routes: List, v_id: str) -> List:
    return [r for r in routes if vehicle_route_vehicle(r)["id"] != v_id]


def current_routes_find(routes: List, v_id: str) -> Optional[RouteToken]:
    for r in routes:
        if vehicle_route_vehicle(r)["id"] == v_id:
            return r
    return None


def delay_at_location(route: RouteToken, current_time: int) -> int:
    leave_at = vehicle_route_vehicle(route)["loc"]["leave_at"]
    return max(leave_at, current_time)


def tokens_to_vehicle_routes(v_tokens) -> List[VehicleRoute]:
    vrs_objs = []
    for v_tok in v_tokens:
        vs_rec, locs_list, version = vehicle_route_product_parts(v_tok)
        vs = VehicleState(
            vehicle_id=vs_rec["id"],
            capacity=vs_rec["cap"],
            distance_travelled=vs_rec["dist_trvl"],
            current_location=Location(vs_rec["loc"]["id"], vs_rec["loc"]["leave_at"]),
        )
        locs = Locations([Location(l["id"], l["leave_at"]) for l in locs_list])
        vrs_objs.append(VehicleRoute(state=vs, locations=locs, version=version))
    return vrs_objs


def vehicle_routes_to_tokens(v_objs: List[VehicleRoute]) -> List[ProductToken]:
    return [
        vehicle_route_product_token(
            {
                "id": vr.state.vehicle_id,
                "cap": vr.state.capacity,
                "dist_trvl": vr.state.distance_travelled,
                "loc": {
                    "id": vr.state.current_location.id,
                    "leave_at": vr.state.current_location.leave_at,
                },
            },
            [{"id": l.id, "leave_at": l.leave_at} for l in vr.locations.locations],
            vr.version,
        )
        for vr in v_objs
    ]


def vehicle_routes_to_timed_tokens(v_objs: List[VehicleRoute]) -> List:
    """Product values wrapped with absolute CPN timestamps for deposit."""
    from cpnpy.cpn.cpn_imp import Token

    return [
        Token(product, vr.timestamp)
        for product, vr in zip(vehicle_routes_to_tokens(v_objs), v_objs)
    ]


def dcr_to_token(dcr_obj) -> ProductToken:
    return dynamic_client_request_product_token(
        {
            "c_id": dcr_obj.client_request.c_id,
            "r_time": dcr_obj.client_request.r_time,
            "overflow": dcr_obj.client_request.overflow,
        },
        dcr_obj.attempt,
    )


def parse_vehicle_route_line(line: str) -> Tuple[ProductToken, int]:
    """Parse a CPN multiset vehicle-route line into a product token + timestamp."""
    route = VehicleRoute.from_cpn_ms(line)
    vs_rec = {
        "id": route.state.vehicle_id,
        "cap": route.state.capacity,
        "dist_trvl": route.state.distance_travelled,
        "loc": {
            "id": route.state.current_location.id,
            "leave_at": route.state.current_location.leave_at,
        },
    }
    locs_list = [{"id": loc.id, "leave_at": loc.leave_at} for loc in route.locations.locations]
    token = vehicle_route_product_token(vs_rec, locs_list, route.version)
    return token, route.timestamp
