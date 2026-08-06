"""Batch OR-Tools scheduling: load inputs, solve, write pretrained route artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from common.datatype import (
    ClientContract,
    CollectionWindow,
    Map,
    RouteStates,
    VehicleContract,
    VehicleContracts,
    VehicleRoutes,
    get_client_ids,
    init_client_contracts,
    init_collection_windows,
)
from batch.routes_batch import ScheduledRoute, create_batch_weekly_routes
from batch.defaults import (
    MAX_BATCH_MODEL_COMPUTE_TIME_SEC,
    MAX_UNLOADS_PET_TRIP,
    MAX_VEHICLE_TRIPS,
    SERVICE_SECONDS,
    UNLOAD_SECONDS,
    VEHICLE_TRUNK_CAPACITY,
)
from batch.validation import validate_routes

_REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class BatchSchedulingInputs:
    """Reference data for batch route scheduling."""

    client_contracts: List[ClientContract]
    vehicle_contracts: List[VehicleContract]
    collection_windows: List[CollectionWindow]
    route_states: Dict[int, Map]


def load_batch_scheduling_inputs(
    project_root: Path | None = None,
) -> BatchSchedulingInputs:
    """Load (and regenerate) CSVs needed by ``create_batch_weekly_routes``."""
    root = project_root if project_root is not None else _REPO_ROOT
    client_ids = get_client_ids(str(root / "locations.csv"))

    with open(root / "routes_config" / "vehicle_contracts.csv", newline="") as csvfile:
        vehicle_contracts = VehicleContracts.from_csv_fd(
            csvfile, VEHICLE_TRUNK_CAPACITY
        ).vehicle_contracts

    client_contracts = init_client_contracts(
        str(root / "routes_config" / "client_contracts.csv"),
        client_ids,
    )
    collection_windows = init_collection_windows(
        str(root / "routes_config" / "collection_windows.csv")
    )

    with open(root / "route_states.csv", newline="") as csvfile:
        route_states = RouteStates.from_csv_fd(csvfile).route_states

    return BatchSchedulingInputs(
        client_contracts=client_contracts,
        vehicle_contracts=vehicle_contracts,
        collection_windows=collection_windows,
        route_states=route_states,
    )


def schedule_batch_vehicle_routes(
    client_ids: List[str],
    vehicle_ids: List[str],
    refs: BatchSchedulingInputs,
    *,
    create_routes: Callable[..., List[ScheduledRoute]] = create_batch_weekly_routes,
) -> List[ScheduledRoute]:
    """Filter reference data to the active fleets and run the batch solver."""
    client_ids_set = set(client_ids)
    vehicle_ids_set = set(vehicle_ids)
    filtered_client_contracts = [
        cc for cc in refs.client_contracts if cc.client_id in client_ids_set
    ]
    filtered_vehicle_contracts = [
        vc for vc in refs.vehicle_contracts if vc.vehicle_id in vehicle_ids_set
    ]
    return create_routes(
        client_contracts=filtered_client_contracts,
        vehicle_contracts=filtered_vehicle_contracts,
        maps=refs.route_states,
        service_client_sec=SERVICE_SECONDS,
        unload_sec=UNLOAD_SECONDS,
        time_grid_step_sec=3600,
        max_unload_copies_per_period=MAX_UNLOADS_PET_TRIP,
        unload_fixed_penalty=0,
        min_load_ratio_at_unload=0.1,
        scheduling_windows=[(w.start_time, w.end_time) for w in refs.collection_windows],
        fixed_snapshot_time=None,
        max_periods_per_vehicle=MAX_VEHICLE_TRIPS,
        max_time_sec=MAX_BATCH_MODEL_COMPUTE_TIME_SEC,
    )


def write_batch_route_artifacts(
    vehicle_routes: VehicleRoutes,
    *,
    routes_path: str | Path,
    expected_states_csv_path: str | Path,
) -> tuple[Path, Path]:
    """Write pretrained MS routes and the matching expected vehicle-states CSV together.

    Both artifacts are derived from the same ``VehicleRoutes`` so they stay in sync.
    """
    routes_path = Path(routes_path)
    expected_path = Path(expected_states_csv_path)
    routes_path.parent.mkdir(parents=True, exist_ok=True)
    expected_path.parent.mkdir(parents=True, exist_ok=True)

    with open(routes_path, "w", encoding="utf-8") as f:
        f.writelines(f"{r.as_cpn_ms()}\n" for r in vehicle_routes.vehicle_routes)

    with open(expected_path, "w", newline="", encoding="utf-8") as csvfile:
        vehicle_routes.write_expected_vehicle_states(csvfile)

    return routes_path, expected_path


def write_pretrained_batch_routes(
    scheduled_routes: List[ScheduledRoute],
    *,
    routes_path: str | Path,
    expected_states_csv_path: str | Path,
    client_contracts: Optional[List[ClientContract]] = None,
    vehicle_contracts: Optional[List[VehicleContract]] = None,
    collection_windows: Optional[List[CollectionWindow]] = None,
) -> tuple[Path, Path]:
    """Validate scheduled routes and write MS + expected-states artifacts together."""
    if client_contracts is not None and vehicle_contracts is not None and collection_windows is not None:
        validate_routes(
            routes=scheduled_routes,
            client_contracts=client_contracts,
            vehicle_contracts=vehicle_contracts,
            service_client_sec=SERVICE_SECONDS,
            unload_op_sec=UNLOAD_SECONDS,
            scheduling_windows=collection_windows,
        )

    vehicle_routes = VehicleRoutes([sr.to_vehicle_route() for sr in scheduled_routes])
    return write_batch_route_artifacts(
        vehicle_routes,
        routes_path=routes_path,
        expected_states_csv_path=expected_states_csv_path,
    )


def train_and_write_batch_model(
    project_root: Path | None = None,
    simulate_root: Path | None = None,
) -> List[ScheduledRoute]:
    """Load inputs, solve for the full fleet, validate, and write pretrained artifacts.

    Batch contracts are read from ``<project_root>/routes_config/``. Artifacts are
    written under ``simulate_root`` (default ``<project_root>/simulate``).
    """
    from swmdcvrptw.simulation_paths import SimulationPaths

    root = project_root if project_root is not None else _REPO_ROOT
    refs = load_batch_scheduling_inputs(root)
    paths = SimulationPaths.from_cli_root(simulate_root, root)

    client_ids = [cc.client_id for cc in refs.client_contracts]
    vehicle_ids = [vc.vehicle_id for vc in refs.vehicle_contracts]
    scheduled = schedule_batch_vehicle_routes(client_ids, vehicle_ids, refs)

    write_pretrained_batch_routes(
        scheduled,
        routes_path=paths.batch_routes(),
        expected_states_csv_path=paths.metric_vehicle_states_expected(),
        client_contracts=refs.client_contracts,
        vehicle_contracts=refs.vehicle_contracts,
        collection_windows=refs.collection_windows,
    )
    return scheduled
