"""Injectable batch / dynamic algorithm seams for ``NetConfig``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol, Sequence

from common.datatype import (
    DynamicClientRequest,
    DynamicClientRequests,
    Location,
    Map,
    RouteUpdateGroup,
    RouteUpdateResult,
    VehicleRoute,
    VehicleRouteUpdate,
    VehicleRoutes,
)
from dynamic.routes_dynamic import apply_route_update, handle_dynamic_request


class BatchAlgorithm(Protocol):
    """Loader-shaped batch seam: supply pretrained routes for WriteInput."""

    def load_routes(self) -> Sequence[VehicleRoute]:
        ...


class DynamicAlgorithm(Protocol):
    """Planning + apply for the dynamic subnet.

    At Handle, each vehicle is ``loc`` then remaining. ``loc`` is already
    committed (in-flight Drive dest, or where the vehicle is). ``loc1`` is
    ``future[0]`` — the first stop *after* ``loc``, not the hop in ``loc``.
    Do not rewrite ``loc`` or insert as that hop; earliest legal splice is
    after loc1. ``after_location`` is a remaining stop (``id`` + ``leave_at``),
    never current ``loc`` at Handle: next-stop uses loc1; cheapest-detour uses
    the earliest modified remaining index. ``apply`` never writes ``loc``: if
    the anchor is now ``loc``, replace remaining with ``updated_locations``;
    if it is still in remaining, splice after it; else reject the group. See
    README “Dynamic algorithm”.
    """

    def handle(
        self,
        requests: DynamicClientRequests,
        routes: VehicleRoutes,
        city_map: Map,
    ) -> Optional[RouteUpdateGroup]:
        ...

    def apply(
        self, routes: VehicleRoutes, group: RouteUpdateGroup
    ) -> RouteUpdateResult:
        ...


@dataclass(frozen=True)
class PretrainedBatchAlgorithm:
    """Load batch routes from a pretrained MS file."""

    path: str

    def load_routes(self) -> Sequence[VehicleRoute]:
        from swmdcvrptw.sim_user import read_batch_routes_from_file

        return read_batch_routes_from_file(self.path)

    @classmethod
    def from_path(cls, path: str | Path) -> "PretrainedBatchAlgorithm":
        return cls(path=str(path))


@dataclass(frozen=True)
class FixedBatchAlgorithm:
    """In-memory routes for tests / e2e without a file."""

    routes: tuple[VehicleRoute, ...]

    def load_routes(self) -> Sequence[VehicleRoute]:
        return list(self.routes)

    @classmethod
    def from_routes(cls, routes: Sequence[VehicleRoute]) -> "FixedBatchAlgorithm":
        return cls(routes=tuple(routes))


@dataclass(frozen=True)
class DefaultDynamicAlgorithm:
    """Production dynamic algorithm: wraps ``routes_dynamic`` functions."""

    def handle(
        self,
        requests: DynamicClientRequests,
        routes: VehicleRoutes,
        city_map: Map,
    ) -> Optional[RouteUpdateGroup]:
        return handle_dynamic_request(requests, routes, city_map)

    def apply(
        self, routes: VehicleRoutes, group: RouteUpdateGroup
    ) -> RouteUpdateResult:
        return apply_route_update(routes, group)


def _plan_next_stop(
    requests: DynamicClientRequests,
    routes: VehicleRoutes,
    city_map: Map,
) -> Optional[RouteUpdateGroup]:
    """Insert each request immediately after loc1 (future[0]), FIFO prefix, if edges exist."""
    vehicles = list(routes.vehicle_routes)
    if not vehicles or not requests.client_requests:
        return None

    sorted_requests = sorted(
        requests.client_requests, key=lambda r: r.client_request.r_time
    )
    vehicle = vehicles[0]
    future = list(vehicle.future_locs())
    if len(future) <= 1:
        return None
    loc1 = future[0]
    prefix_len = 0
    accepted: list[DynamicClientRequest] = []

    for dynamic_req in sorted_requests:
        req = dynamic_req.client_request
        insert_at = prefix_len + 1
        if insert_at >= len(future):
            continue
        loc_from = future[insert_at - 1]
        loc_to = future[insert_at]
        to_req = city_map.lookup(loc_from.id, req.c_id)
        from_req = city_map.lookup(req.c_id, loc_to.id)
        if not to_req or not from_req:
            continue
        direct = city_map.lookup(loc_from.id, loc_to.id)
        delay = max(
            0,
            to_req.time + from_req.time - (direct.time if direct else 0),
        )
        insert_loc = Location(id=req.c_id, leave_at=loc_from.leave_at + to_req.time)
        depot_after = next(
            (j for j in range(insert_at, len(future)) if future[j].id == "depot"),
            len(future),
        )
        updated: list[Location] = []
        for i, loc in enumerate(future):
            if i == insert_at:
                updated.append(insert_loc)
            if i < insert_at:
                updated.append(loc)
            elif i < depot_after and loc.id != "depot":
                updated.append(Location(id=loc.id, leave_at=loc.leave_at + delay))
            else:
                updated.append(loc)
        future = updated
        prefix_len += 1
        accepted.append(dynamic_req)

    if not accepted:
        return None
    return RouteUpdateGroup(
        updates=[
            VehicleRouteUpdate(
                id=vehicle.id(),
                after_location=loc1,
                updated_locations=future[1:],
                expected_version=vehicle.version,
            )
        ],
        related_requests=accepted,
    )


@dataclass(frozen=True)
class NextStopDynamicAlgorithm:
    """Insert the new client as the next stop after loc1 (future[0]), never as immediate next."""

    def handle(
        self,
        requests: DynamicClientRequests,
        routes: VehicleRoutes,
        city_map: Map,
    ) -> Optional[RouteUpdateGroup]:
        return _plan_next_stop(requests, routes, city_map)

    def apply(
        self, routes: VehicleRoutes, group: RouteUpdateGroup
    ) -> RouteUpdateResult:
        return apply_route_update(routes, group)


def default_batch_algorithm() -> PretrainedBatchAlgorithm:
    """File-backed batch loader using the active ``sim_user`` routes path."""
    from swmdcvrptw.sim_user import input_path_batch_routes

    return PretrainedBatchAlgorithm.from_path(input_path_batch_routes())
