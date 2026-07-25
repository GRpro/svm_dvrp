"""Streamlit puts the script directory on sys.path, not the repo root."""

import importlib.util
import sys
from pathlib import Path


def test_mtdvrptw_imports_when_only_script_dir_on_path():
    """Regression: streamlit run swmdcvrptw/mtdvrptw.py must resolve datatype/sim_user."""
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "swmdcvrptw" / "mtdvrptw.py"
    script_dir = str(script.parent)

    # Isolate from pytest's path; keep site-packages via remaining sys.path entries.
    old_path = list(sys.path)
    try:
        sys.path = [p for p in sys.path if Path(p).resolve() != repo_root.resolve()]
        sys.path = [p for p in sys.path if p not in ("", str(repo_root))]
        # Drop any prior mtdvrptw / datatype modules so we re-exec cleanly
        for name in list(sys.modules):
            if name == "mtdvrptw" or name.startswith("mtdvrptw.") or name in (
                "datatype",
                "sim_user",
                "setup",
                "routes_batch",
                "routes_dynamic",
                "swmdcvrptw",
                "swmdcvrptw.cpn_tokens",
                "swmdcvrptw.mtdvrptw",
            ):
                del sys.modules[name]
        sys.path.insert(0, script_dir)

        spec = importlib.util.spec_from_file_location("mtdvrptw_streamlit_probe", script)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert hasattr(mod, "build_net")
    finally:
        sys.path[:] = old_path
