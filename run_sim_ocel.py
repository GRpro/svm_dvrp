"""Offline CPN simulation to OCEL2 (not Streamlit).

Builds the same net as the Streamlit visualizer via ``build_net(sim_user, config)``,
runs ``simulate_cpn_to_ocel`` until deadlock, and writes an OCEL2 file.

Side effects: the full run still executes batch I/O and ``CompleteHorizon``
(same as Streamlit through horizon end). Metrics are projected afterward via
``project_all_metrics`` on the written OCEL (tests / ``metric/all.py``).

Usage::

    python run_sim_ocel.py
    python run_sim_ocel.py --output /tmp/run.jsonocel --seed 0
    python run_sim_ocel.py --root /path/to/simulate_layout

Requires editable cpn-py and pm4py in the active environment.
"""

from __future__ import annotations

import argparse
import importlib
import random
import sys
from pathlib import Path
from typing import Any, Optional

import pm4py
from cpnpy.simulation.ocel_simu import simulate_cpn_to_ocel

from swmdcvrptw.mtdvrptw import NetConfig, build_net
from swmdcvrptw.run_config import load_build_config
from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

write_ocel2 = pm4py.write_ocel2


def default_output_path(project_root: Path) -> Path:
    return SimulationPaths.default_repo_simulate(project_root).ocel_path()


def load_user_module(project_src: Path, entry_module: str = "swmdcvrptw.sim_user"):
    project_src = Path(project_src).resolve()
    sys.path.insert(0, str(project_src))
    try:
        return importlib.import_module(entry_module)
    finally:
        sys.path.pop(0)


def run_ocel_export(
    user_mod: Any,
    *,
    output_path: Optional[Path] = None,
    seed: int = 0,
    project_root: Optional[Path] = None,
    root: Optional[Path] = None,
    config: NetConfig | None = None,
) -> Path:
    """Build the net, simulate to OCEL, write file; return the output path.

    When ``root`` is set, rebinds ``user_mod`` paths via ``SimulationPaths``
    before ``build_net``. Default I/O root is repo ``simulate/``.
    ``config`` defaults to ``load_build_config`` for the resolved root.
    """
    project = Path(project_root) if project_root is not None else Path(__file__).resolve().parent
    paths = SimulationPaths.from_cli_root(root, project)
    if root is not None:
        paths.apply_to_user_module(user_mod)

    if config is None:
        config = load_build_config(paths)

    default_out = paths.ocel_path()

    out = Path(output_path) if output_path is not None else default_out
    out.parent.mkdir(parents=True, exist_ok=True)

    cpn, marking, context = build_net(user_mod, config)
    random.seed(seed)
    # ROUTES is the full map token. Attaching it to every Drive inflates the OCEL.
    # metric.ocel_project reads hop distance/time from route_states.csv instead.
    # Keep ROUTES in the log only when that CSV is absent.
    skip_object_types = (
        {"ROUTES"} if (paths.root / "route_states.csv").is_file() else set()
    )
    ocel = simulate_cpn_to_ocel(
        cpn,
        marking,
        context,
        skip_object_types=skip_object_types,
    )
    write_ocel2(ocel, str(out))

    n_events = len(ocel.events) if ocel.events is not None else 0
    print(f"Wrote {n_events} events to {out}")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    project_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Simulate MTDVRPTW week-1 to OCEL2")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Output path (default: {default_output_path(project_root)})",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="RNG seed for equal-priority transition choice (default: 0)",
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation I/O root (default: <repo>/simulate; blank → default)",
    )
    args = parser.parse_args(argv)

    user_mod = load_user_module(project_root, "swmdcvrptw.sim_user")
    paths = SimulationPaths.from_cli_root(args.root, project_root)
    paths.require_core_inputs()
    paths.apply_to_user_module(user_mod)
    config = load_build_config(paths)

    run_ocel_export(
        user_mod,
        output_path=args.output,
        seed=args.seed,
        project_root=project_root,
        root=args.root,
        config=config,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
