"""``run_streamlit`` must not pre-import the cpn_graph custom component."""

import importlib
import sys
from pathlib import Path


_COMPONENT = "cpnpy.visualization.streamlit.cpn_graph_component"


def test_importing_run_streamlit_does_not_load_cpn_graph_component():
    """Regression: top-level import skipped Streamlit registration → graph 404."""
    repo_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo_root))
    try:
        for name in list(sys.modules):
            if (
                name == "run_streamlit"
                or name == _COMPONENT
                or name.startswith(f"{_COMPONENT}.")
                or name.startswith("cpnpy.visualization.streamlit")
            ):
                del sys.modules[name]

        importlib.import_module("run_streamlit")

        assert _COMPONENT not in sys.modules
        assert "cpnpy.visualization.streamlit.ui" not in sys.modules
    finally:
        if sys.path and sys.path[0] == str(repo_root):
            sys.path.pop(0)
