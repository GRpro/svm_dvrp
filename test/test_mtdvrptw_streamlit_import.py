"""``mtdvrptw`` must import without Streamlit when only the package dir is on path."""

import importlib.util
import sys
from pathlib import Path


def test_mtdvrptw_imports_when_only_script_dir_on_path():
    """Regression: package modules resolve with repo-root bootstrap in mtdvrptw."""
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "swmdcvrptw" / "mtdvrptw.py"
    script_dir = str(script.parent)

    old_path = list(sys.path)
    try:
        sys.path = [p for p in sys.path if Path(p).resolve() != repo_root.resolve()]
        sys.path = [p for p in sys.path if p not in ("", str(repo_root))]
        for name in list(sys.modules):
            if name == "mtdvrptw" or name.startswith("mtdvrptw.") or name in (
                "datatype",
                "common",
                "common.datatype",
                "sim_user",
                "swmdcvrptw.sim_user",
                "setup",
                "routes_batch",
                "routes_dynamic",
                "batch",
                "batch.routes_batch",
                "dynamic",
                "dynamic.routes_dynamic",
                "swmdcvrptw",
                "swmdcvrptw.cpn_tokens",
                "swmdcvrptw.mtdvrptw",
                "swmdcvrptw.simulation_paths",
                "swmdcvrptw.net_config",
                "run_streamlit",
            ):
                del sys.modules[name]
        sys.path.insert(0, script_dir)

        spec = importlib.util.spec_from_file_location("mtdvrptw_path_probe", script)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["mtdvrptw_path_probe"] = mod
        spec.loader.exec_module(mod)
        assert hasattr(mod, "build_net")
        assert hasattr(mod, "NetConfig")
        assert not hasattr(mod, "execute")
        assert not hasattr(mod, "get_or_build_runtime_for_streamlit")
    finally:
        sys.modules.pop("mtdvrptw_path_probe", None)
        sys.path[:] = old_path
