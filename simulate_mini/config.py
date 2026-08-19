"""Showcase defaults for ``simulate_mini/`` (short horizon, dynamic on).

Admit window is half-open ``[0, dynamic_disable_at)`` so Measure@0 (Wave A)
and the first post-refill Measure (Wave B) fire, then Accept/Measure stop.
Handle delay is sized past trip-1 Drive-to-loc2 (see README.md).
"""

from __future__ import annotations

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths

# Long enough for batch trip-2 + insert drives + Wave B OCC retry Apply.
MINI_HORIZON_SECONDS = 8000
# Refill partition is @3500; default sensor period is 3600. Close admit soon after
# the Wave B Measure so a second sensor tick (@~7100) cannot spam.
MINI_DYNAMIC_DISABLE_AT = 4000
# Trip-1: hop depot→c1 (100) + wait to c1@280 (180) + serve (180) → Drive to c2 at 460.
# Handle delay must be strictly greater so Apply sees lost_anchor (Drive past loc1).
# Trip-2 waits at c2 until 5000 so Wave B Apply/retry finish during WaitAtClient.
MINI_DYNAMIC_HANDLE_DELAY = 500


def build_config(paths: SimulationPaths) -> NetConfig:
    return NetConfig.from_defaults(
        batch_routes_path=paths.batch_routes(),
        dynamic_enabled=True,
        horizon_seconds=MINI_HORIZON_SECONDS,
        dynamic_enable_at=0,
        dynamic_disable_at=MINI_DYNAMIC_DISABLE_AT,
        dynamic_handle_delay=MINI_DYNAMIC_HANDLE_DELAY,
    )
