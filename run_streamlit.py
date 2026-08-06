"""Streamlit Petri-net visualizer entrypoint.

Do not import ``cpnpy.visualization.streamlit`` (or the ``cpn_graph`` custom
component) before Streamlit owns the process. ``declare_component`` only
registers frontend assets when a ``ScriptRunContext`` exists; a top-level
pre-import leaves the registry empty and the graph iframe 404s.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# Session caches one SimulationRuntime (owns marking + context). Legacy triple keys
# (mtdvrptw_cpn / _marking / _context / _cpn_built) are ignored — never rehydrate them.
STREAMLIT_SESSION_RUNTIME = "mtdvrptw_runtime"

if TYPE_CHECKING:
    from cpnpy.visualization.streamlit import SimulationRuntime
    from swmdcvrptw.mtdvrptw import NetConfig


def get_or_build_runtime_for_streamlit(
    user_code,
    session_state,
    config: NetConfig | None = None,
) -> SimulationRuntime:
    """Build once per Streamlit session; return the cached SimulationRuntime.

    The runtime owns the live Marking and EvaluationContext. Metrics live on
    list-token places in the marking, so Reset restores empty collectors via the
    initial marking deepcopy (no env-list clear).
    """
    from cpnpy.visualization.streamlit import SimulationRuntime
    from swmdcvrptw.mtdvrptw import NetConfig, build_net

    cached = session_state.get(STREAMLIT_SESSION_RUNTIME)
    if isinstance(cached, SimulationRuntime):
        return cached
    if config is None:
        config = NetConfig.from_defaults()
    cpn, marking, context = build_net(user_code, config)
    runtime = SimulationRuntime(cpn, marking, context)
    session_state[STREAMLIT_SESSION_RUNTIME] = runtime
    return runtime


def parse_visualizer_args(argv: list[str] | None = None):
    """Parse ``--root`` / dynamic flags; leave other args for Streamlit."""
    import argparse

    from swmdcvrptw.simulation_paths import parse_cli_root

    parser = argparse.ArgumentParser(description="Streamlit CPN visualizer")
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
    args, _unknown = parser.parse_known_args(argv)
    return args


def main() -> None:
    from swmdcvrptw.mtdvrptw import NetConfig
    from swmdcvrptw.simulation_paths import SimulationPaths

    args = parse_visualizer_args()

    if not _under_streamlit_runtime():
        # Replace this process with a clean ``streamlit run`` so cpn_graph is
        # first imported under ScriptRunContext and registers its assets.
        # Script args must follow ``--`` (Streamlit ≥1.x treats bare ``--root``
        # as its own CLI option otherwise).
        script = str(Path(__file__).resolve())
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                script,
                "--",
                *sys.argv[1:],
            ],
        )

    user_mod = importlib.import_module("swmdcvrptw.sim_user")
    paths = SimulationPaths.from_cli_root(args.root, _PROJECT_ROOT)
    paths.require_core_inputs()
    paths.apply_to_user_module(user_mod)
    execute(
        user_mod,
        NetConfig.from_defaults(
            batch_routes_path=paths.batch_routes(),
            dynamic_enabled=args.dynamic,
            dynamic_retry_enabled=args.dynamic_retry,
        ),
    )


def execute(user_code, config: NetConfig | None = None) -> None:
    import streamlit as st
    from cpnpy.visualization.streamlit import CPNStreamlitVisualizer

    st.set_page_config(layout="wide", page_title="CPN-py Visualizer")
    st.title("CPN-py Interactive Visualizer")

    runtime = get_or_build_runtime_for_streamlit(user_code, st.session_state, config)
    viz = CPNStreamlitVisualizer(
        runtime=runtime,
        session_key=STREAMLIT_SESSION_RUNTIME,
    )
    viz.register_monitor(
        "Drive enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="execute_route.Drive",
        default_enabled=False,
    )
    viz.register_monitor(
        "WriteInput enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="batch_algorithm.WriteInput",
        default_enabled=True,
    )
    viz.render(height=800)


def _under_streamlit_runtime() -> bool:
    streamlit_mod = sys.modules.get("streamlit")
    if streamlit_mod is None:
        return False
    runtime: Any = getattr(streamlit_mod, "runtime", None)
    return bool(runtime and runtime.exists())


if __name__ == "__main__":
    main()
