"""Analyze metrics projected from OCEL (in-memory MetricBundle).

Family CSVs under ``simulate/metric/`` remain optional read-only fixtures for the
legacy per-family scripts; this entry point prefers OCEL projection.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]


if __name__ == "__main__":
    sys.path.insert(0, str(_REPO))
    ocel_path = _REPO / "simulate" / "ocel" / "run.jsonocel"
    if not ocel_path.is_file():
        print(f"error: OCEL not found: {ocel_path}", file=sys.stderr)
        raise SystemExit(1)

    from metric.ocel_project import OcelIndex, project_all_metrics

    metrics = project_all_metrics(OcelIndex.from_path(ocel_path))
    for name, rows in metrics.items():
        print(f"{name}: {len(rows)} rows")

    # Optional: run legacy CSV-based family scripts against read-only fixtures.
    fixture_dir = _REPO / "simulate" / "metric"
    expected = fixture_dir / "metric_vehicle_states_expected.csv"
    if (fixture_dir / "metric_client_states.csv").is_file():
        import client
        import client_service
        import unload
        import route
        import route_diagram
        import vehicle

        client.compute(os.path.join(fixture_dir, "metric_client_states.csv"))
        client_service.compute(os.path.join(fixture_dir, "metric_client_served.csv"))
        unload.compute(os.path.join(fixture_dir, "metric_vehicle_unloads.csv"))
        route.compute(
            path_actual=os.path.join(fixture_dir, "metric_vehicle_states.csv"),
            path_expected=str(expected),
        )
        vehicle.compute(os.path.join(fixture_dir, "metric_drive_routes.csv"))
        route_diagram.compute(
            actual_path=os.path.join(fixture_dir, "metric_vehicle_states.csv"),
            expected_path=str(expected),
        )
