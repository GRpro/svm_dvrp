"""CSV-only metrics analysis orchestrator.

Requires family CSVs already written by ``python -m metric.ocel_project``.
Runs the five family analyzers in-process, then optionally opens the diagram.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]

_FAMILY_CSV = (
    ("drive_routes", "metric_drive_routes.csv"),
    ("vehicle_unloads", "metric_vehicle_unloads.csv"),
    ("client_states", "metric_client_states.csv"),
    ("vehicle_states", "metric_vehicle_states.csv"),
    ("client_served", "metric_client_served.csv"),
    ("dynamic_requests", "metric_dynamic_requests.csv"),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Analyze metric family CSVs and open vehicle-state diagram"
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root (default: <repo>/simulate; blank → default)",
    )
    parser.add_argument(
        "--no-diagram",
        action="store_true",
        help="Skip opening the Plotly vehicle-state diagram",
    )
    args = parser.parse_args(argv)

    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    required = [paths.metric_dir / name for _, name in _FAMILY_CSV]
    required.append(paths.metric_vehicle_states_expected())
    for path in required:
        if not path.is_file():
            print(f"error: CSV not found: {path}", file=sys.stderr)
            print(
                "hint: run `python -m metric.ocel_project [--root …]` first",
                file=sys.stderr,
            )
            return 1

    from metric import client, client_service, dynamic, route, unload, vehicle
    from metric import route_diagram

    vehicle.compute(str(paths.metric_dir / "metric_drive_routes.csv"))
    unload.compute(str(paths.metric_dir / "metric_vehicle_unloads.csv"))
    client.compute(str(paths.metric_dir / "metric_client_states.csv"))
    client_service.compute(str(paths.metric_dir / "metric_client_served.csv"))
    route.compute(
        path_actual=str(paths.metric_dir / "metric_vehicle_states.csv"),
        path_expected=str(paths.metric_vehicle_states_expected()),
    )
    dynamic.compute(
        paths.metric_dir / "metric_dynamic_requests.csv",
        drive_actual=paths.metric_dir / "metric_drive_routes.csv",
        drive_expected=paths.metric_vehicle_states_expected(),
    )
    sys.stdout.flush()

    if args.no_diagram:
        return 0

    actual = paths.metric_dir / "metric_vehicle_states.csv"
    print(f"Opening vehicle-state diagram from {actual} …")
    sys.stdout.flush()
    route_diagram.compute(
        actual_path=actual,
        expected_path=paths.metric_vehicle_states_expected(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
