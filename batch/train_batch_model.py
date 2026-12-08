"""Train the batch VRP model and write pretrained route artifacts for CPN simulation.

Usage:
    python -m batch.train_batch_model
    python -m batch.train_batch_model --root /path/to/run_root
"""

from __future__ import annotations

import argparse
from pathlib import Path

from batch.batch_scheduling import train_and_write_batch_model
from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO_ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Train batch VRP and write routes + expected states under --root/model/"
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root for outputs (default: <repo>/simulate; blank → default)",
    )
    args = parser.parse_args(argv)

    paths = SimulationPaths.from_cli_root(args.root, _REPO_ROOT)
    scheduled = train_and_write_batch_model(
        project_root=_REPO_ROOT,
        simulate_root=paths.root,
    )
    print(
        f"Wrote {len(scheduled)} scheduled routes to {paths.batch_routes()} "
        f"and {paths.metric_vehicle_states_expected()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
