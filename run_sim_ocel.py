"""Offline week-1 CPN simulation to OCEL2 (not Streamlit).

Builds the same net as the Streamlit visualizer via ``build_net(sim_user, config)``,
runs ``simulate_cpn_to_ocel`` until deadlock, and writes an OCEL2 file.

Side effects: the full week still executes batch I/O and ``WriteMetrics`` CSV
flush (same as Streamlit through week end). Metric places are unchanged.

Usage::

    python run_sim_ocel.py
    python run_sim_ocel.py --output /tmp/week1.jsonocel --seed 0
    python run_sim_ocel.py --fixture-root /path/to/simulate_layout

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

from swmdcvrptw.simulation_paths import SimulationPaths
from swmdcvrptw.mtdvrptw import build_net
from swmdcvrptw.mtdvrptw import NetConfig

write_ocel2 = pm4py.write_ocel2


def default_output_path(project_root: Path) -> Path:
    return SimulationPaths.default_repo_simulate(project_root).ocel_dir / "week1.jsonocel"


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
    fixture_root: Optional[Path] = None,
) -> Path:
    """Build the net, simulate to OCEL, write file; return the output path.

    When ``fixture_root`` is set, rebinds ``user_mod`` paths via
    ``SimulationPaths`` before ``build_net``. Default I/O root is repo
    ``simulate/``.
    """
    root = Path(project_root) if project_root is not None else Path(__file__).resolve().parent
    if fixture_root is not None:
        paths = SimulationPaths.from_root(fixture_root)
        paths.apply_to_user_module(user_mod)
    else:
        paths = SimulationPaths.default_repo_simulate(root)

    default_out = paths.ocel_dir / "week1.jsonocel"
    routes_path = paths.batch_routes()

    out = Path(output_path) if output_path is not None else default_out
    out.parent.mkdir(parents=True, exist_ok=True)

    cpn, marking, context = build_net(
        user_mod, NetConfig.from_defaults(batch_routes_path=routes_path)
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
        "--fixture-root",
        type=Path,
        default=None,
        help="Optional simulation I/O root (default: <repo>/simulate)",
    )
    args = parser.parse_args(argv)

    user_mod = load_user_module(project_root, "swmdcvrptw.sim_user")
    if args.fixture_root is None:
        SimulationPaths.default_repo_simulate(project_root).apply_to_user_module(user_mod)

    run_ocel_export(
        user_mod,
        output_path=args.output,
        seed=args.seed,
        project_root=project_root,
        fixture_root=args.fixture_root,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
