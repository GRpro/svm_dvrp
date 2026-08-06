import argparse
import sys
from pathlib import Path

import pandas as pd

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = "metric_client_states.csv"


def compute(path):
    # Load the data
    df = pd.read_csv(path)

    # Clean booleans
    df["overflow"] = df["overflow"].astype(str).str.lower() == "true"
    df["full"] = df["full"].astype(str).str.lower() == "true"

    # Sort by client and time
    df = df.sort_values(by=["client_id", "start_time"])

    overflow_records = []  # store (client_id, duration, overflow_volume)
    total_waste_per_client = {}

    # Process per client
    for client_id, group in df.groupby("client_id"):
        group = group.reset_index(drop=True)
        in_overflow = False
        overflow_start_time = None
        overflow_start_capacity = None
        overflow_end_capacity = None
        total_waste = 0

        for i in range(len(group)):
            row = group.iloc[i]
            cap = row["capacity"]
            time = row["start_time"]

            if row["overflow"]:
                if not in_overflow:
                    in_overflow = True
                    overflow_start_time = time
                    overflow_start_capacity = cap
                overflow_end_capacity = cap  # track latest cap during overflow
            else:
                if in_overflow:
                    # End of overflow → use last cap before serve
                    overflow_end_capacity = group.iloc[i - 1]["capacity"]
                    duration = time - overflow_start_time
                    overflow_volume = overflow_end_capacity - overflow_start_capacity
                    overflow_records.append((client_id, duration, overflow_volume))
                    in_overflow = False
                    overflow_start_time = None
                    overflow_start_capacity = None
                    overflow_end_capacity = None

            # Total waste: when next cap drops
            if i < len(group) - 1:
                next_cap = group.iloc[i + 1]["capacity"]
                if next_cap < cap:
                    total_waste += cap
            else:
                total_waste += cap

        # If still in overflow at end → use last overflow cap
        if in_overflow:
            last_time = group.iloc[-1]["start_time"]
            duration = last_time - overflow_start_time
            overflow_volume = overflow_end_capacity - overflow_start_capacity
            overflow_records.append((client_id, duration, overflow_volume))

        total_waste_per_client[client_id] = total_waste

    # Separate lists for stats
    overflow_times = [rec[1] for rec in overflow_records]
    overflow_volumes = [rec[2] for rec in overflow_records]

    # Find client for max/min
    def find_client_for_extreme(records, index):
        if not records:
            return (None, None), (None, None)
        value = max(records, key=lambda x: x[index])
        min_value = min(records, key=lambda x: x[index])
        return (value[0], value[index]), (min_value[0], min_value[index])

    (max_time_client, max_time), (min_time_client, min_time) = find_client_for_extreme(
        overflow_records, 1
    )
    (max_vol_client, max_vol), (min_vol_client, min_vol) = find_client_for_extreme(
        overflow_records, 2
    )

    # Compute stats helper
    def compute_stats(values):
        if not values:
            return {}
        series = pd.Series(values)
        return {
            "total": series.sum(),
            "max": series.max(),
            "min": series.min(),
            "median": series.median(),
            "avg": series.mean(),
            "stddev": series.std(),
        }

    # Calculate stats
    overflow_time_stats = compute_stats(overflow_times)
    overflow_volume_stats = compute_stats(overflow_volumes)

    # Print results
    print("\n=== CLIENT FILL METRICS ===")

    print("\nOverflow Delay (seconds):")
    for k, v in overflow_time_stats.items():
        print(f"{k}: {v}")
    if max_time_client:
        print(f"Max client: {max_time_client} ({max_time})")
        print(f"Min client: {min_time_client} ({min_time})")

    print("\nOverflow Volume (dm³):")
    for k, v in overflow_volume_stats.items():
        print(f"{k}: {v}")
    if max_vol_client:
        print(f"Max client: {max_vol_client} ({max_vol})")
        print(f"Min client: {min_vol_client} ({min_vol})")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Client fill/overflow metrics from metric_client_states.csv"
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Client-states CSV (default: <root>/metric/metric_client_states.csv)",
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root for default paths (default: <repo>/simulate; blank → default)",
    )
    args = parser.parse_args(argv)
    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    csv_path = Path(args.csv) if args.csv is not None else paths.metric_dir / _DEFAULT_CSV
    if not csv_path.is_file():
        print(f"error: CSV not found: {csv_path}", file=sys.stderr)
        print(
            "hint: run `python -m metric.ocel_project [--root …]` to write family CSVs",
            file=sys.stderr,
        )
        return 1
    compute(str(csv_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
