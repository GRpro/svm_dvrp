#!/usr/bin/env python3
"""Build each СФ night as a 1-vehicle tour and merge into a weekly route."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from batch.defaults import SERVICE_SECONDS, UNLOAD_SECONDS, VEHICLE_TRUNK_CAPACITY
from batch.routes_batch import InfeasiblePlanError, ScheduledRoute, _interp_meta
from batch.batch_scheduling import write_pretrained_batch_routes
from input.route_states_partition import remove_files_by_prefix
from experiments.simulate_kyiv_pechersk.write_route_states import write_cpn_partition
from common.datatype import (
    ClientContract,
    ClientContractWindow,
    ClientContracts,
    Location,
    RouteStates,
    VehicleContracts,
)
from experiments.simulate_kyiv_pechersk.derive_contracts import DAY_SECONDS, NIGHT_SECONDS

NIGHT_NAMES = ("Sun22", "Mon22", "Tue22", "Wed22", "Thu22", "Fri22", "Sat22")


def _night_contracts(contracts: list[ClientContract], night: int) -> list[ClientContract]:
    """One visit per yard; demand is volume × cans scheduled that night."""
    lo, hi = night * DAY_SECONDS, night * DAY_SECONDS + NIGHT_SECONDS
    out: list[ClientContract] = []
    for contract in contracts:
        for window in contract.collection_windows:
            if window.start_time == lo and window.end_time == hi:
                demand = contract.capacity_per_collection * window.num_collections
                out.append(
                    ClientContract(
                        contract.client_id,
                        [ClientContractWindow(lo, hi, 1)],
                        demand,
                    )
                )
    return out


def _travel(maps: dict, t: int, a: str, b: str) -> int:
    return _interp_meta(sorted(maps), maps, t, a, b).time


def greedy_night_route(
    night_ccs: list[ClientContract],
    maps: dict,
    vehicle_id: str,
    night_start: int,
    trunk: int,
    service_sec: int,
    unload_sec: int,
) -> ScheduledRoute:
    remaining = {c.client_id: c.capacity_per_collection for c in night_ccs}
    t = night_start
    loc = "depot"
    load = 0
    stops = [Location("depot", t)]

    def go(dest: str, dwell: int) -> None:
        nonlocal t, loc
        t = t + _travel(maps, t, loc, dest) + dwell
        loc = dest
        stops.append(Location(dest, t))

    while remaining:
        fit = [cid for cid, demand in remaining.items() if load + demand <= trunk]
        if not fit:
            if load <= 0:
                raise InfeasiblePlanError("Yard demand exceeds trunk capacity.")
            go("unload", unload_sec)
            load = 0
            continue
        dest = min(fit, key=lambda cid: _travel(maps, t, loc, cid))
        go(dest, service_sec)
        load += remaining.pop(dest)
    if load > 0:
        go("unload", unload_sec)
    go("depot", 0)
    return ScheduledRoute(vehicle_id, stops)


def _cpn_route(route: ScheduledRoute) -> str:
    vehicle_route = route.to_vehicle_route()
    vehicle_route.state.capacity = VEHICLE_TRUNK_CAPACITY
    return vehicle_route.as_cpn_ms() + "\n"


def _merge_routes(nights: list[ScheduledRoute], vehicle_id: str) -> ScheduledRoute:
    merged: list[Location] = []
    for route in nights:
        for loc in route.locations:
            if loc.id == "depot" and merged and merged[-1].id == "depot":
                merged[-1] = loc
            else:
                merged.append(loc)
    if not merged:
        merged = [Location("depot", 0), Location("depot", 0)]
    return ScheduledRoute(vehicle_id, merged)


def route_hops(route: ScheduledRoute) -> set[tuple[str, str]]:
    hops: set[tuple[str, str]] = {("depot", "unload"), ("unload", "depot")}
    prev: str | None = None
    for loc in route.locations:
        if prev is not None and prev != loc.id:
            hops.add((prev, loc.id))
            hops.add((loc.id, prev))
        prev = loc.id
    return hops


def rewrite_slim_route_partitions(run_dir: Path, route: ScheduledRoute) -> None:
    """Keep only hops the tour uses so CPN Map updates stay small."""
    hops = route_hops(route)
    rows: list[dict[str, str]] = []
    with (run_dir / "route_states.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row["from"], row["to"]) in hops:
                slim = dict(row)
                slim["time_s"] = "0"
                rows.append(slim)
    remove_files_by_prefix(str(run_dir), "route_states_")
    write_cpn_partition(run_dir / "route_states_0.txt", rows)
    (run_dir / "route_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
    print(f"Slim map route_states_0.txt: {len(rows)} hops")


def _status_row(label: str, route: ScheduledRoute, tasks: int) -> str:
    finish = route.locations[-1].leave_at
    night = NIGHT_NAMES.index(label)
    due = night * DAY_SECONDS + NIGHT_SECONDS
    overtime = max(0, finish - due)
    return f"greedy stops={len(route.locations)} tasks={tasks} finish={finish} overtime_s={overtime}"


def train(run_dir: Path, *, nights: list[int] | None = None) -> dict[str, str]:
    with (run_dir / "client_contracts_sf_night.csv").open(encoding="utf-8", newline="") as handle:
        contracts = ClientContracts.from_csv_fd(handle).contracts
    with (run_dir / "vehicle_contracts_sf.csv").open(encoding="utf-8", newline="") as handle:
        vehicles = VehicleContracts.from_csv_fd(handle, VEHICLE_TRUNK_CAPACITY).vehicle_contracts
    with (run_dir / "route_states.csv").open(encoding="utf-8", newline="") as handle:
        maps = RouteStates.from_csv_fd(handle).route_states

    chosen = nights if nights is not None else list(range(7))
    solved: list[ScheduledRoute] = []
    status: dict[str, str] = {}
    model_dir = run_dir / "model"
    model_dir.mkdir(parents=True, exist_ok=True)
    vehicle_id = vehicles[0].vehicle_id

    for night in chosen:
        night_ccs = _night_contracts(contracts, night)
        label = NIGHT_NAMES[night]
        if not night_ccs:
            status[label] = "empty"
            continue
        demand = sum(c.capacity_per_collection for c in night_ccs)
        print(f"Building {label}: {len(night_ccs)} yards, {demand} L")
        route = greedy_night_route(
            night_ccs,
            maps,
            vehicle_id,
            night * DAY_SECONDS,
            VEHICLE_TRUNK_CAPACITY,
            SERVICE_SECONDS,
            UNLOAD_SECONDS,
        )
        solved.append(route)
        status[label] = _status_row(label, route, len(night_ccs))
        (model_dir / f"result_batch_routes_{label}.txt").write_text(
            _cpn_route(route),
            encoding="utf-8",
        )
        print(f"{label}: {status[label]}")

    merged = _merge_routes(solved, vehicle_id)
    rewrite_slim_route_partitions(run_dir, merged)
    write_pretrained_batch_routes(
        [merged],
        routes_path=model_dir / "result_batch_routes.txt",
        expected_states_csv_path=model_dir / "metric_vehicle_states_expected.csv",
        client_contracts=None,
        vehicle_contracts=None,
        collection_windows=None,
    )
    (model_dir / "result_batch_routes.txt").write_text(_cpn_route(merged), encoding="utf-8")
    with (model_dir / "night_solve_status.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["night", "status"])
        writer.writeheader()
        for label, msg in status.items():
            writer.writerow({"night": label, "status": msg})
    return status


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(_HERE))
    parser.add_argument("--nights", default="", help="Comma night indexes 0=Sun22..6=Sat22 (default all)")
    args = parser.parse_args(argv)
    nights = [int(x) for x in args.nights.split(",") if x.strip() != ""] or None
    status = train(Path(args.root), nights=nights)
    for label, msg in status.items():
        print(f"{label}: {msg}")


if __name__ == "__main__":
    main()
