"""Load per-run-root ``config.py`` factories into ``NetConfig``."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths


class RunConfigError(ValueError):
    """Raised when a run-root ``config.py`` is missing or invalid."""


def load_build_config(paths: SimulationPaths) -> NetConfig:
    """Import ``<root>/config.py`` and call ``build_config(paths) -> NetConfig``.

    Raises:
        FileNotFoundError: when ``config.py`` is absent under ``paths.root``.
        RunConfigError: when ``build_config`` is missing or returns a non-NetConfig.
    """
    config_path = Path(paths.root) / "config.py"
    if not config_path.is_file():
        raise FileNotFoundError(
            f"Run root {paths.root} is missing required config.py "
            f"(expected {config_path}). Add build_config(paths) -> NetConfig."
        )

    module_name = f"_svm_dvrp_run_config_{abs(hash(str(config_path.resolve())))}"
    spec = importlib.util.spec_from_file_location(module_name, config_path)
    if spec is None or spec.loader is None:
        raise RunConfigError(f"Unable to load config module from {config_path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise

    build_config = getattr(module, "build_config", None)
    if not callable(build_config):
        raise RunConfigError(
            f"{config_path} must define callable build_config(paths) -> NetConfig"
        )

    result: Any = build_config(paths)
    # Resolve at call time: suite tests may delete/reimport swmdcvrptw.mtdvrptw
    # while this module still holds a stale top-level NetConfig binding.
    from swmdcvrptw.mtdvrptw import NetConfig as net_config_cls

    if not isinstance(result, net_config_cls):
        got = f"{type(result).__module__}.{type(result).__qualname__}"
        raise RunConfigError(
            f"{config_path} build_config must return NetConfig, got {got}"
        )
    return result
