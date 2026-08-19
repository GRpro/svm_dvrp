"""``run_streamlit`` must not pre-import the cpn_graph custom component."""

import importlib
import sys
from pathlib import Path
from unittest.mock import patch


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


def test_streamlit_monitors_include_accept_and_start_disabled():
    src = Path(__file__).resolve().parents[1] / "run_streamlit.py"
    text = src.read_text(encoding="utf-8")
    assert 'transition_name="dynamic_algorithm.Accept"' in text
    assert text.count("default_enabled=True") == 0
    assert text.count("default_enabled=False") >= 4
    repo_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo_root))
    try:
        if "run_streamlit" in sys.modules:
            del sys.modules["run_streamlit"]
        mod = importlib.import_module("run_streamlit")
        args = mod.parse_visualizer_args(["--root", "simulate_mini"])
        assert args.root == Path("simulate_mini")
        assert not hasattr(args, "dynamic")

        defaults = mod.parse_visualizer_args([])
        assert defaults.root is None

        blank = mod.parse_visualizer_args(["--root", ""])
        assert blank.root is None
        whitespace = mod.parse_visualizer_args(["--root", "  "])
        assert whitespace.root is None
    finally:
        if sys.path and sys.path[0] == str(repo_root):
            sys.path.pop(0)


def test_streamlit_reexec_argv_includes_double_dash_before_script_args():
    """Streamlit CLI rejects unknown options unless they follow ``--``."""
    repo_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo_root))
    try:
        if "run_streamlit" in sys.modules:
            del sys.modules["run_streamlit"]
        mod = importlib.import_module("run_streamlit")
        captured: list[list[str]] = []

        def fake_execv(_exe, argv):
            captured.append(list(argv))
            raise SystemExit(0)

        with (
            patch.object(mod, "_under_streamlit_runtime", return_value=False),
            patch.object(mod.os, "execv", side_effect=fake_execv),
            patch.object(
                mod.sys, "argv", ["run_streamlit.py", "--root", "simulate_mini"]
            ),
        ):
            try:
                mod.main()
            except SystemExit as e:
                assert e.code == 0

        assert len(captured) == 1
        argv = captured[0]
        assert "-m" in argv and "streamlit" in argv and "run" in argv
        dash = argv.index("--")
        assert argv[dash + 1 :] == ["--root", "simulate_mini"]
        assert Path(argv[argv.index("run") + 1]).name == "run_streamlit.py"
    finally:
        if sys.path and sys.path[0] == str(repo_root):
            sys.path.pop(0)
