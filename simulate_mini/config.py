"""Showcase defaults for ``simulate_mini/`` (short horizon, dynamic on).

Admit window is half-open ``[0, dynamic_disable_at)`` so only one post-refill
Measure pair fires (c1 insertable, c3 planner_ignored). See README.md.
"""

from __future__ import annotations

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths

# Long enough for batch trip-2 + insert drives; CompleHorizon after dynamic closes.
MINI_HORIZON_SECONDS = 8000
# Refill partition is @3500; default sensor period is 3600. Close admit soon after
# the first Measure opportunity so a second sensor tick (@~7100) cannot spam.
MINI_DYNAMIC_DISABLE_AT = 4000


def build_config(paths: SimulationPaths) -> NetConfig:
    return NetConfig.from_defaults(
        batch_routes_path=paths.batch_routes(),
        dynamic_enabled=True,
        horizon_seconds=MINI_HORIZON_SECONDS,
        dynamic_enable_at=0,
        dynamic_disable_at=MINI_DYNAMIC_DISABLE_AT,
        dynamic_handle_delay=0,
    )
