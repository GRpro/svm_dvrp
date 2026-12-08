"""Pechersk СФ run: night week, dynamic off until extra clients are added."""

from __future__ import annotations

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths

# Service week ends next Sunday 08:00; horizon keeps Saturday overtime.
WEEK_END_SECONDS = 6 * 86400 + 36000
HORIZON_SECONDS = 7 * 86400


def build_config(paths: SimulationPaths) -> NetConfig:
    return NetConfig.from_defaults(
        batch_routes_path=paths.batch_routes(),
        dynamic_enabled=False,
        horizon_seconds=HORIZON_SECONDS,
        client_cap_full=990,
        client_cap_overflow=1_100,
    )
