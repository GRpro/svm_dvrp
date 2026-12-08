import argparse
import sys
from pathlib import Path

import pandas as pd
from statistics import mean, median, stdev

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = "metric_vehicle_unloads.csv"


def compute(path):
    # Load the data
    unload_data = pd.read_csv(path)
    if unload_data.empty:
        print("\n=== Unload Metrics ===")
        print("No unload events.")
        return

    # --- Define metrics to compute
    metrics = {
        "dist_traveled": {},
        "unload_time": {},
        "capacity": {},
    }

    # --- Compute per-metric statistics
    for metric in metrics:
        series = unload_data[metric]
        metrics[metric] = {
            "min": series.min(),
            "max": series.max(),
            "mean": mean(series),
            "median": median(series),
            "stddev": stdev(series) if len(series) > 1 else 0,
        }

    # --- Total waste unloaded
    total_waste = unload_data["capacity"].sum()

    # --- Convert summary to DataFrame
    metrics_df = pd.DataFrame(metrics)

    # --- Append total row
    metrics_df.loc["total"] = {
        "dist_traveled": "",
        "unload_time": "",
        "capacity": total_waste,
    }

    # --- Optional: Number of unloads per vehicle
    unload_counts = unload_data["vehicle_id"].value_counts().to_dict()
    unload_counts_df = pd.DataFrame.from_dict(
        unload_counts, orient="index", columns=["unload_count"]
    )

    # --- Output result
    print("\n=== Unload Metrics Summary ===")
    print(metrics_df)

    print("\n=== Unload Count Per Vehicle ===")
    print(unload_counts_df)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Unload metrics from metric_vehicle_unloads.csv")
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Unload CSV (default: <root>/metric/metric_vehicle_unloads.csv)",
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
