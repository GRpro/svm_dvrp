import argparse
import sys
from pathlib import Path

import pandas as pd
from statistics import mean, median, stdev

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = "metric_client_served.csv"


def compute(path):
    # Load the data
    df = pd.read_csv(path)

    # --- Count service frequency per client
    service_counts = df["client_id"].value_counts().to_dict()
    service_counts_df = pd.DataFrame.from_dict(
        service_counts, orient="index", columns=["service_count"]
    )

    # --- Compute served_time statistics
    served_times = df["served_time"]
    served_time_stats = {
        "total": served_times.sum(),
        "min": served_times.min(),
        "max": served_times.max(),
        "mean": mean(served_times),
        "median": median(served_times),
        "stddev": stdev(served_times) if len(served_times) > 1 else 0,
    }

    # --- Compute served volume (cap) statistics
    served_caps = df["cap"]
    served_volume_stats = {
        "total": served_caps.sum(),
        "min": served_caps.min(),
        "max": served_caps.max(),
        "mean": mean(served_caps),
        "median": median(served_caps),
        "stddev": stdev(served_caps) if len(served_caps) > 1 else 0,
    }

    # --- Combine into one DataFrame
    metrics_df = pd.DataFrame(
        {
            "served_time": served_time_stats,
            "served_volume": served_volume_stats,
        }
    )

    # --- Output
    print("\n=== Client Service Time & Volume Metrics ===")
    print(metrics_df)

    print("\n=== Service Count Per Client ===")
    print(service_counts_df)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Client service metrics from metric_client_served.csv"
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Client-served CSV (default: <root>/metric/metric_client_served.csv)",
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
