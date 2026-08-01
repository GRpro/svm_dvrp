"""Project metric CSVs from an existing OCEL2 file (does not run simulation).

Assumes the OCEL was already produced (e.g. by ``run_sim_ocel.py``). Reconstructs
the five WriteMetrics CSV families from domain objects only (ignores METRIC_*).

Usage::

    python sim_ocel_metrics.py --ocel simulate/ocel/week1.jsonocel
    python sim_ocel_metrics.py --ocel simulate/ocel/week1.jsonocel --out-dir /tmp/m --period 1
    python sim_ocel_metrics.py --fixture-root /path/to/simulate_layout

Writes CSVs under ``simulate/ocel/`` by default (alongside the OCEL file) so they
do not overwrite WriteMetrics output in ``simulate/metric/``.

Regenerate paired goldens::

    python run_sim_ocel.py --seed 0
    # keep simulate/metric/metric_*_1.csv written by WriteMetrics
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from swmdcvrptw.simulation_paths import SimulationPaths


def main(argv: Optional[list[str]] = None) -> int:
    project_root = Path(__file__).resolve().parent
    default_paths = SimulationPaths.default_repo_simulate(project_root)

    parser = argparse.ArgumentParser(
        description="Project WriteMetrics CSVs from an existing OCEL2 file"
    )
    parser.add_argument(
        "--ocel",
        type=Path,
        default=None,
        help="Path to OCEL2 file (default: <root>/ocel/week1.jsonocel)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: <root>/ocel under fixture or simulate)",
    )
    parser.add_argument(
        "--period",
        type=int,
        default=1,
        help="Period index matching WriteMetrics flush (default: 1)",
    )
    parser.add_argument(
        "--fixture-root",
        type=Path,
        default=None,
        help="Optional simulation I/O root (default: <repo>/simulate)",
    )
    args = parser.parse_args(argv)

    try:
        from metric.ocel_project import (
            OcelIndex,
            project_all_metrics,
            write_projected_metrics,
        )
    except ImportError as exc:
        if "pm4py" in str(exc).lower() or getattr(exc, "name", None) == "pm4py":
            print(f"error: pm4py is required to read OCEL ({exc})", file=sys.stderr)
            return 1
        raise

    paths = (
        SimulationPaths.from_root(args.fixture_root)
        if args.fixture_root is not None
        else default_paths
    )
    ocel_path = args.ocel if args.ocel is not None else paths.ocel_dir / "week1.jsonocel"
    if not ocel_path.is_file():
        print(f"error: OCEL file not found: {ocel_path}", file=sys.stderr)
        return 1

    out_dir = args.out_dir if args.out_dir is not None else paths.ocel_dir

    index = OcelIndex.from_path(ocel_path)
    metrics = project_all_metrics(index, period=args.period)
    written = write_projected_metrics(metrics, out_dir, period=args.period)
    for name, path in written.items():
        n = len(metrics[name])
        print(f"Wrote {n} {name} rows to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
