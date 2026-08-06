import argparse
import sys
from pathlib import Path

import pandas as pd
from statistics import mean, median, stdev

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]


def compute(path_actual, path_expected):
    # Load the data
    actual_df = pd.read_csv(path_actual)
    expected_df = pd.read_csv(path_expected)

    # === Helper: Match expected and actual by visit index, ignoring unplanned unloads ===
    def match_by_index(expected_df, actual_df, event_filter):
        expected = expected_df[expected_df['event'] == 'started_drive'].copy()
        actual = actual_df[actual_df['event'].isin(event_filter)].copy()

        # Add visit indices
        expected = expected.sort_values(by=['vehicle_id', 'location', 'time']).reset_index(drop=True)
        actual = actual.sort_values(by=['vehicle_id', 'location', 'time']).reset_index(drop=True)
        expected['visit_index'] = expected.groupby(['vehicle_id', 'location']).cumcount()
        actual['visit_index'] = actual.groupby(['vehicle_id', 'location']).cumcount()

        # Merge only where the event is scheduled
        merged = pd.merge(
            actual, expected,
            on=['vehicle_id', 'location', 'visit_index'],
            suffixes=('_actual', '_expected')
        )

        return merged

    # ----------------------------------------------------------
    # 1. LATENESS: service ready later than expected departure
    # ----------------------------------------------------------

    # Match planned serve/unload/depot to expected started_drive
    merged_lateness = match_by_index(expected_df, actual_df, ['serve', 'unload', 'depot'])

    # Lateness = service ready - expected departure
    merged_lateness['lateness'] = merged_lateness['time_actual'] - merged_lateness['time_expected']
    lateness_list = merged_lateness[merged_lateness['lateness'] > 0]['lateness'].tolist()

    print("=== VEHICLE LATENESS (Service ended after expected departure) ===")
    if lateness_list:
        print(f"Total: {sum(lateness_list)} | Count: {len(lateness_list)}")
        print(f"Avg: {mean(lateness_list):.2f} | Median: {median(lateness_list)}")
        print(f"Min: {min(lateness_list)} | Max: {max(lateness_list)}")
        if len(lateness_list) > 1:
            print(f"Std Dev: {stdev(lateness_list):.2f}")
        else:
            print("Std Dev: N/A")
    else:
        print("No lateness recorded.")

    # ----------------------------------------------------------
    # 2. EARLINESS: wait time after service
    # ----------------------------------------------------------

    # Filter actual to only planned service completions
    actual_service = actual_df[actual_df['event'].isin(['serve', 'unload', 'depot'])].copy()
    expected_locations = expected_df[['vehicle_id', 'location']].value_counts().to_dict()
    actual_service['visit_index'] = actual_service.groupby(['vehicle_id', 'location']).cumcount()

    # Remove unexpected unloads
    actual_service = actual_service[
        (actual_service['event'] != 'unload') |
        (actual_service.apply(lambda r: expected_locations.get((r['vehicle_id'], r['location']), 0) > r['visit_index'], axis=1))
    ]

    # Get finished_wait events with visit index
    finished_waits = actual_df[actual_df['event'] == 'finished_wait'].copy()
    finished_waits['visit_index'] = finished_waits.groupby(['vehicle_id', 'location']).cumcount()

    # Merge service with corresponding finished_wait
    merged_waits = pd.merge(
        actual_service,
        finished_waits,
        on=['vehicle_id', 'location', 'visit_index'],
        suffixes=('_start', '_end')
    )

    # Wait time = finished_wait - service ready
    merged_waits['wait_time'] = merged_waits['time_end'] - merged_waits['time_start']
    valid_waits = merged_waits[
        (merged_waits['wait_time'] > 0) &
        (merged_waits['location'] != 'depot') # don't include wait when vehicle arrives earlier at depot as that's expected to happen
        ]
    wait_times = valid_waits['wait_time'].tolist()

    print("\n=== VEHICLE EARLINESS (Wait After Service Completion) ===")
    if wait_times:
        print(f"Total: {sum(wait_times)} | Count: {len(wait_times)}")
        print(f"Avg: {mean(wait_times):.2f} | Median: {median(wait_times)}")
        print(f"Min: {min(wait_times)} | Max: {max(wait_times)}")
        if len(wait_times) > 1:
            print(f"Std Dev: {stdev(wait_times):.2f}")
        else:
            print("Std Dev: N/A")
    else:
        print("No wait times recorded.")

    # ----------------------------------------------------------
    # 3. Per-Location Wait Time
    # ----------------------------------------------------------
    print("\n=== PER-LOCATION WAIT TIME STATISTICS ===")
    grouped = valid_waits.groupby('location')['wait_time'].apply(list)
    for loc, times in grouped.items():
        print(f"Location {loc}: count={len(times)}, avg={mean(times):.2f}, median={median(times)}, min={min(times)}, max={max(times)}")
        if len(times) > 1:
            print(f"  Std Dev: {stdev(times):.2f}")
        else:
            print("  Std Dev: N/A")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Vehicle lateness/earliness from actual vs expected vehicle-states CSVs"
    )
    parser.add_argument(
        "--actual",
        type=Path,
        default=None,
        help="Actual vehicle-states CSV (default: <root>/metric/metric_vehicle_states.csv)",
    )
    parser.add_argument(
        "--expected",
        type=Path,
        default=None,
        help="Expected vehicle-states CSV (default: <root>/model/metric_vehicle_states_expected.csv)",
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root for default paths (default: <repo>/simulate; blank → default)",
    )
    args = parser.parse_args(argv)
    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    actual = (
        Path(args.actual)
        if args.actual is not None
        else paths.metric_dir / "metric_vehicle_states.csv"
    )
    expected = (
        Path(args.expected)
        if args.expected is not None
        else paths.metric_vehicle_states_expected()
    )
    missing = [p for p in (actual, expected) if not p.is_file()]
    if missing:
        for p in missing:
            print(f"error: CSV not found: {p}", file=sys.stderr)
        return 1
    compute(path_actual=str(actual), path_expected=str(expected))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())