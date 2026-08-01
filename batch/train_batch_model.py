"""Train the batch VRP model and write pretrained route artifacts for CPN simulation.

Usage:
    python -m batch.train_batch_model
"""

from __future__ import annotations

from batch.batch_scheduling import train_and_write_batch_model
from swmdcvrptw.simulation_paths import SimulationPaths


def main() -> None:
    paths = SimulationPaths.default_repo_simulate()
    scheduled = train_and_write_batch_model(day=1)
    print(
        f"Wrote {len(scheduled)} scheduled routes to {paths.batch_routes(1)} "
        f"and {paths.metric_vehicle_states_expected(1)}"
    )


if __name__ == "__main__":
    main()
