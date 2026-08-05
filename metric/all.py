"""Analyze metrics projected from OCEL (in-memory MetricBundle).

Family CSVs under ``simulate/metric/`` remain optional read-only fixtures for the
legacy per-family scripts; this entry point prefers OCEL projection and opens
the vehicle-state Plotly diagram from that projection.
"""

from __future__ import annotations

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
    from metric import route_diagram

    metrics = project_all_metrics(OcelIndex.from_path(ocel_path))
    for name, rows in metrics.items():
        print(f"{name}: {len(rows)} rows")

    print(f"Opening vehicle-state diagram from {ocel_path} …")
    route_diagram.compute(ocel_path=ocel_path)
