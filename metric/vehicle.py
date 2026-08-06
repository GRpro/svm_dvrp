import argparse
import sys
from pathlib import Path

import pandas as pd
from statistics import mean, median, stdev

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = "metric_drive_routes.csv"


def compute(path):

    # Load the data
    drive_df = pd.read_csv(path)

    # Group by vehicle and collect distances and times
    vehicle_metrics = drive_df.groupby('vehicle_id').agg({
        'drive_distance': list,
        'drive_time': list
    }).reset_index()

    # === Per-Vehicle Summary ===
    print("\n=== PER-VEHICLE DISTANCE AND TIME METRICS ===")
    all_distances = []
    all_times = []

    for _, row in vehicle_metrics.iterrows():
        vid = row['vehicle_id']
        distances = row['drive_distance']
        times = row['drive_time']

        all_distances.extend(distances)
        all_times.extend(times)

        print(f"\nVehicle {vid}:")
        print(f"  Distance:")
        print(f"    Total  = {sum(distances):>6} | Mean = {mean(distances):.2f} | Median = {median(distances)}")
        print(f"    Min    = {min(distances)} | Max = {max(distances)} | StdDev = {stdev(distances):.2f}" if len(distances) > 1 else "    StdDev = N/A")

        print(f"  Time:")
        print(f"    Total  = {sum(times):>6} | Mean = {mean(times):.2f} | Median = {median(times)}")
        print(f"    Min    = {min(times)} | Max = {max(times)} | StdDev = {stdev(times):.2f}" if len(times) > 1 else "    StdDev = N/A")

    # === Global Summary ===
    print("\n\n=== GLOBAL METRICS ACROSS ALL VEHICLES ===")

    def print_stats(name, values):
        print(f"{name}:")
        print(f"  Total  = {sum(values):>6}")
        print(f"  Mean   = {mean(values):.2f}")
        print(f"  Median = {median(values)}")
        print(f"  Min    = {min(values)}")
        print(f"  Max    = {max(values)}")
        print(f"  StdDev = {stdev(values):.2f}" if len(values) > 1 else "  StdDev = N/A")
        print()

    print_stats("Drive Distance", all_distances)
    print_stats("Drive Time", all_times)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Drive-route distance/time metrics from metric_drive_routes.csv"
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Drive-routes CSV (default: <root>/metric/metric_drive_routes.csv)",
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
