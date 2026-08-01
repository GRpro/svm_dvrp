"""Shared e2e helpers: week pipeline + small in-memory NetConfig builders."""

from __future__ import annotations

import random
from contextlib import contextmanager
from itertools import permutations
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple

import pm4py
from cpnpy.simulation.ocel_simu import simulate_cpn_to_ocel

from metric.bundle import MetricBundle
from metric.ocel_project import OcelIndex, project_all_metrics
from swmdcvrptw.simulation_paths import SimulationPaths
from swmdcvrptw.mtdvrptw import build_net
from swmdcvrptw.mtdvrptw import NetConfig

write_ocel2 = pm4py.write_ocel2

REPO_ROOT = Path(__file__).resolve().parents[2]
MAP_EDGE = 100


def client_state(client_id: str, cap: int) -> Dict[str, Any]:
    return {"id": client_id, "cap": cap}


def pairwise_map_edges(
    locations: Sequence[str], *, edge: int = MAP_EDGE
) -> List[Dict[str, Any]]:
    return [
        {"from": a, "to": b, "e_dist": edge, "e_time": edge}
        for a, b in permutations(locations, 2)
    ]


@contextmanager
def restore_sim_paths(user_mod: Any, project_root: Path = REPO_ROOT) -> Iterator[None]:
    """Restore ``sim_user`` I/O paths after a fixture-rooted pipeline run."""
    default_paths = SimulationPaths.default_repo_simulate(project_root)
    try:
        yield
    finally:
        default_paths.apply_to_user_module(user_mod)


def run_week_pipeline(
    user_mod: Any,
    fixture_root: Path | str,
    *,
    seed: int = 0,
    ocel_filename: str = "week1.jsonocel",
    config: NetConfig | None = None,
) -> Tuple[Path, MetricBundle, MetricBundle]:
    """Apply output paths, simulate to OCEL, return (ocel_path, live, projected).

    When ``config`` is set, CPN inputs come from those callables (no input
    files). Otherwise inputs are loaded from ``fixture_root`` via sim_user paths.
    """
    root = Path(fixture_root).resolve()
    paths = SimulationPaths.from_root(root)
    paths.apply_to_user_module(user_mod)

    ocel_path = paths.ocel_dir / ocel_filename
    ocel_path.parent.mkdir(parents=True, exist_ok=True)
    paths.metric_dir.mkdir(parents=True, exist_ok=True)
    paths.model_dir.mkdir(parents=True, exist_ok=True)

    if config is None:
        config = NetConfig.from_defaults(batch_routes_path=paths.batch_routes())
    cpn, marking, context = build_net(user_mod, config)
    random.seed(seed)
    ocel = simulate_cpn_to_ocel(cpn, marking, context)
    write_ocel2(ocel, str(ocel_path))

    live = context.env.get("last_metric_flush")
    if live is None:
        raise AssertionError("WriteMetrics did not stash last_metric_flush on context.env")
    projected = project_all_metrics(
        OcelIndex.from_path(ocel_path),
        period=1,
        vehicle_cap_max=config.vehicle_cap_max,
        client_cap_full=config.client_cap_full,
        client_cap_overflow=config.client_cap_overflow,
    )
    return ocel_path, live, projected
