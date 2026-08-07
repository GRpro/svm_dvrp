"""Week-scale production defaults for the repo ``simulate/`` run root."""

from __future__ import annotations

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths


def build_config(paths: SimulationPaths) -> NetConfig:
    return NetConfig.from_defaults(
        batch_routes_path=paths.batch_routes(),
        dynamic_enabled=False,
        horizon_seconds=604800,
    )
