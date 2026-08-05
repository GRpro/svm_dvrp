"""Injectable batch / dynamic algorithm seams for ``NetConfig``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol, Sequence

from common.datatype import (
    DynamicClientRequests,
    Map,
    RouteUpdateGroup,
    RouteUpdateResult,
    VehicleRoute,
    VehicleRoutes,
)
from dynamic.routes_dynamic import apply_route_update, handle_dynamic_request


class BatchAlgorithm(Protocol):
    """Loader-shaped batch seam: supply pretrained routes for WriteInput."""

    def load_routes(self) -> Sequence[VehicleRoute]:
        ...


class DynamicAlgorithm(Protocol):
    """Planning + apply for the dynamic subnet."""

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


def default_batch_algorithm() -> PretrainedBatchAlgorithm:
    """File-backed batch loader using the active ``sim_user`` routes path."""
    from swmdcvrptw.sim_user import input_path_batch_routes

    return PretrainedBatchAlgorithm.from_path(input_path_batch_routes())
