"""Streamlit entry for the execute_route + dynamic_algorithm teaching subnet.

Diagram-only concise visualizer (same UX as ``dynamic_algorithm_streamlit``).
Do not import ``cpnpy.visualization.streamlit`` before Streamlit owns the process.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

STREAMLIT_SESSION_RUNTIME = "dynamic_execute_runtime"
# Full-net ``run_streamlit.py`` uses Streamlit default 8501.
DEFAULT_STREAMLIT_PORT = 8504
_SOURCE_MTIME_KEY = f"{STREAMLIT_SESSION_RUNTIME}__build_view_mtime"
_DIAGRAM_STYLE = Path(__file__).resolve().parent / "diagram_style.json"

if TYPE_CHECKING:
    from cpnpy.visualization.streamlit import SimulationRuntime


def _build_view_mtime_ns() -> int:
    from examples import _visual_subnet_common as common_mod
    from examples.dynamic_execute_streamlit import build_view as build_view_mod

    paths = (
        Path(build_view_mod.__file__).resolve(),
        Path(common_mod.__file__).resolve(),
        _DIAGRAM_STYLE,
    )
    return max(p.stat().st_mtime_ns for p in paths if p.is_file())


def get_or_build_runtime(session_state) -> SimulationRuntime:
    """Build (or rebuild) when teaching build modules change."""
    import importlib

    from cpnpy.visualization.streamlit import SimulationRuntime
    from examples.dynamic_execute_streamlit import build_view as build_view_mod

    mtime = _build_view_mtime_ns()
    cached = session_state.get(STREAMLIT_SESSION_RUNTIME)
    if (
        isinstance(cached, SimulationRuntime)
        and session_state.get(_SOURCE_MTIME_KEY) == mtime
    ):
        return cached

    importlib.reload(importlib.import_module("examples._visual_subnet_common"))
    build_view_mod = importlib.reload(build_view_mod)
    cpn, marking, context = build_view_mod.build_execute_dynamic_view_net()
    build_view_mod.assert_view_contract(cpn)
    runtime = SimulationRuntime(cpn, marking, context)
    session_state[STREAMLIT_SESSION_RUNTIME] = runtime
    session_state[_SOURCE_MTIME_KEY] = mtime
    return runtime


def execute() -> None:
    import streamlit as st

    from examples.dynamic_algorithm_streamlit.concise_visualizer import (
        ConciseTeachingVisualizer,
        load_diagram_style,
    )
    from examples.dynamic_execute_streamlit.build_view import (
        ARC_INSCRIPTION_OVERRIDES,
    )

    style = load_diagram_style(_DIAGRAM_STYLE)
    title = style.get("title") or "dynamic_execute"
    st.set_page_config(layout="wide", page_title=title)
    st.title(title)
    st.caption(
        "Diagram-only Streamlit CPN graph (B&W, no tokens/priority/simulation). "
        "Labels from `diagram_style.json`; example guards/arcs from "
        "`GUARD_OVERRIDES` / `ARC_INSCRIPTION_OVERRIDES` in `build_view.py`. "
        f"Session key: {STREAMLIT_SESSION_RUNTIME}."
    )

    runtime = get_or_build_runtime(st.session_state)
    viz = ConciseTeachingVisualizer(
        runtime=runtime,
        session_key=STREAMLIT_SESSION_RUNTIME,
        diagram_style=style,
        arc_inscription_overrides=ARC_INSCRIPTION_OVERRIDES,
    )
    viz.register_monitor(
        "Drive enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="execute_route.Drive",
        default_enabled=False,
    )
    viz.register_monitor(
        "Handle enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="dynamic_algorithm.DynamicRequestHandle",
        default_enabled=False,
    )
    viz.register_monitor(
        "Accept enabled",
        lambda cpn, marking: True,
        before=True,
        transition_name="dynamic_algorithm.Accept",
        default_enabled=False,
    )
    viz.render(height=800)


def _under_streamlit_runtime() -> bool:
    streamlit_mod = sys.modules.get("streamlit")
    if streamlit_mod is None:
        return False
    runtime: Any = getattr(streamlit_mod, "runtime", None)
    return bool(runtime and runtime.exists())


def main() -> None:
    if not _under_streamlit_runtime():
        script = str(Path(__file__).resolve())
        extra = list(sys.argv[1:])
        if "--server.port" not in extra:
            extra = ["--server.port", str(DEFAULT_STREAMLIT_PORT), *extra]
        # Streamlit server flags (e.g. --server.port) must stay before any `--`.
        os.execv(
            sys.executable,
            [sys.executable, "-m", "streamlit", "run", script, *extra],
        )
    execute()


if __name__ == "__main__":
    main()
