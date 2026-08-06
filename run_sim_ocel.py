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

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root
from swmdcvrptw.mtdvrptw import build_net
from swmdcvrptw.mtdvrptw import NetConfig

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
    dynamic_enabled: bool = False,
    dynamic_retry_enabled: bool = False,
) -> Path:
    """Build the net, simulate to OCEL, write file; return the output path.

    When ``root`` is set, rebinds ``user_mod`` paths via ``SimulationPaths``
    before ``build_net``. Default I/O root is repo ``simulate/``.
    """
    project = Path(project_root) if project_root is not None else Path(__file__).resolve().parent
    paths = SimulationPaths.from_cli_root(root, project)
    if root is not None:
        paths.apply_to_user_module(user_mod)

    default_out = paths.ocel_path()
    routes_path = paths.batch_routes()

    out = Path(output_path) if output_path is not None else default_out
    out.parent.mkdir(parents=True, exist_ok=True)

    cpn, marking, context = build_net(
        user_mod,
        NetConfig.from_defaults(
            batch_routes_path=routes_path,
            dynamic_enabled=dynamic_enabled,
            dynamic_retry_enabled=dynamic_retry_enabled,
        ),
    )
    random.seed(seed)
    ocel = simulate_cpn_to_ocel(cpn, marking, context)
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
    parser.add_argument(
        "--dynamic",
        action="store_true",
        help="Enable on-demand Accept / dynamic_algorithm page",
    )
    parser.add_argument(
        "--dynamic-retry",
        action="store_true",
        help="Enable RetryUnable for IgnoredUnableToHandle requests",
    )
    args = parser.parse_args(argv)

    user_mod = load_user_module(project_root, "swmdcvrptw.sim_user")
    paths = SimulationPaths.from_cli_root(args.root, project_root)
    paths.require_core_inputs()
    paths.apply_to_user_module(user_mod)

    run_ocel_export(
        user_mod,
        output_path=args.output,
        seed=args.seed,
        project_root=project_root,
        root=args.root,
        dynamic_enabled=args.dynamic,
        dynamic_retry_enabled=args.dynamic_retry,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
