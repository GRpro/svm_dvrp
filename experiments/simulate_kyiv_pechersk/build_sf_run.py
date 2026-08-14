#!/usr/bin/env python3
"""Build the Pechersk СФ run-root files (night windows, maps, 99% fills)."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from common.datatype import ClientContracts
from input.client_states_partition import split_client_states
from input.route_states_partition import remove_files_by_prefix
from experiments.simulate_kyiv_pechersk.derive_contracts import (
    DAY_SECONDS,
    DEPOT_LAT,
    DEPOT_LON,
    UNLOAD_LAT,
    UNLOAD_LON,
    WEEK_END_SECONDS,
    WASTE_SF,
    build_streams,
    fill_rows_99pct_before_collection,
    pechersk_rows,
    write_night_collection_windows,
)
from experiments.simulate_kyiv_pechersk.write_route_states import write_route_states


def write_locations(path: Path, streams) -> dict[str, tuple[float, float]]:
    coords = {
        "depot": (DEPOT_LAT, DEPOT_LON),
        "unload": (UNLOAD_LAT, UNLOAD_LON),
    }
    for stream in streams:
        coords[stream.client_id] = (stream.lat, stream.lon)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "lat", "lon"])
        writer.writeheader()
        for name, (lat, lon) in coords.items():
            writer.writerow({"name": name, "lat": f"{lat:.7f}", "lon": f"{lon:.7f}"})
    return coords


def write_token_file(path: Path, ids: list[str]) -> None:
    path.write_text("".join(f'1`"{i}"@0\n' for i in ids), encoding="utf-8")


def write_fill_csv(path: Path, rows: list[dict[str, int]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "cap", "time_s"])
        writer.writeheader()
        writer.writerows(rows)


def build(containers_path: Path, output_dir: Path) -> dict[str, int]:
    streams = build_streams(pechersk_rows(containers_path), WASTE_SF)
    contracts = [s.to_night_contract() for s in streams if s.to_night_contract().collection_windows]
    output_dir.mkdir(parents=True, exist_ok=True)

    with (output_dir / "client_contracts_sf_night.csv").open("w", newline="", encoding="utf-8") as handle:
        ClientContracts(contracts).to_csv_fd(handle)
    write_night_collection_windows(output_dir / "collection_windows.csv")
    with (output_dir / "vehicle_contracts_sf.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "vehicle_id",
                "max_working_time",
                "min_rest_time_between_working_periods",
                "max_collections_per_working_period",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "vehicle_id": "v1",
                "max_working_time": DAY_SECONDS,
                "min_rest_time_between_working_periods": 0,
                "max_collections_per_working_period": 0,
            }
        )

    write_locations(output_dir / "locations.csv", streams)
    write_route_states(output_dir / "locations.csv", output_dir)
    fill_rows = fill_rows_99pct_before_collection(contracts)
    write_fill_csv(output_dir / "client_states.csv", fill_rows)

    remove_files_by_prefix(str(output_dir), "client_states_")
    split_client_states(
        output_dir / "client_states.csv",
        output_dir=output_dir,
        output_prefix="client_states_",
        partition_seconds=DAY_SECONDS,
    )
    write_token_file(output_dir / "clients.txt", [c.client_id for c in contracts])
    write_token_file(output_dir / "vehicles.txt", ["v1"])
    return {
        "clients": len(contracts),
        "fill_events": len(fill_rows),
        "week_end": WEEK_END_SECONDS,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--containers", default=str(_REPO / "experiments" / "containers.csv"))
    parser.add_argument("--output-dir", default=str(_HERE))
    args = parser.parse_args(argv)
    stats = build(Path(args.containers), Path(args.output_dir))
    print(f"СФ night clients: {stats['clients']}; fill events: {stats['fill_events']}; week_end={stats['week_end']}")


if __name__ == "__main__":
    main()
