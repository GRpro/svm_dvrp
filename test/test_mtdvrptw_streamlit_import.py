"""``mtdvrptw`` must import without Streamlit when only the package dir is on path."""

import importlib.util
import sys
from pathlib import Path


def test_mtdvrptw_imports_when_only_script_dir_on_path():
    """Regression: package modules resolve with repo-root bootstrap in mtdvrptw."""
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "swmdcvrptw" / "mtdvrptw.py"
    script_dir = str(script.parent)

    purge_exact = {
        "datatype",
        "common",
        "common.datatype",
        "sim_user",
        "setup",
        "routes_batch",
        "routes_dynamic",
        "batch",
        "batch.routes_batch",
        "dynamic",
        "dynamic.routes_dynamic",
        "run_streamlit",
    }

    def _should_purge(name: str) -> bool:
        return (
            name == "mtdvrptw"
            or name.startswith("mtdvrptw.")
            or name == "swmdcvrptw"
            or name.startswith("swmdcvrptw.")
            or name in purge_exact
        )

    old_path = list(sys.path)
    saved = {name: mod for name, mod in sys.modules.items() if _should_purge(name)}
    try:
        sys.path = [p for p in sys.path if Path(p).resolve() != repo_root.resolve()]
        sys.path = [p for p in sys.path if p not in ("", str(repo_root))]
        for name in list(saved):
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
        # Drop anything the probe (or side imports) left under purged names.
        for name in list(sys.modules):
            if _should_purge(name):
                del sys.modules[name]
        sys.modules.update(saved)
        sys.path[:] = old_path
