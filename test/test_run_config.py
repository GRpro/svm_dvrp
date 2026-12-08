"""Unit tests for run-root ``config.py`` loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.run_config import RunConfigError, load_build_config
from swmdcvrptw.simulation_paths import SimulationPaths


def _write_config(root: Path, body: str) -> SimulationPaths:
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.py").write_text(body, encoding="utf-8")
    return SimulationPaths.from_root(root)


def test_missing_config_py_raises_file_not_found(tmp_path):
    paths = SimulationPaths.from_root(tmp_path)
    with pytest.raises(FileNotFoundError, match="config.py"):
        load_build_config(paths)


def test_missing_build_config_raises(tmp_path):
    paths = _write_config(tmp_path, "X = 1\n")
    with pytest.raises(RunConfigError, match="build_config"):
        load_build_config(paths)


def test_non_netconfig_return_raises(tmp_path):
    paths = _write_config(
        tmp_path,
        "def build_config(paths):\n    return {'dynamic_enabled': True}\n",
    )
    with pytest.raises(RunConfigError, match="NetConfig"):
        load_build_config(paths)


def test_valid_factory_returns_netconfig(tmp_path):
    paths = _write_config(
        tmp_path,
        "from swmdcvrptw.mtdvrptw import NetConfig\n"
        "def build_config(paths):\n"
        "    return NetConfig.from_defaults(\n"
        "        batch_routes_path=paths.batch_routes(),\n"
        "        dynamic_enabled=True,\n"
        "        horizon_seconds=1000,\n"
        "    )\n",
    )
    cfg = load_build_config(paths)
    assert isinstance(cfg, NetConfig)
    assert cfg.dynamic_enabled is True
    assert cfg.horizon_seconds == 1000


def test_repo_simulate_factory():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "simulate"
    cfg = load_build_config(SimulationPaths.from_root(root))
    assert cfg.dynamic_enabled is False
    assert cfg.horizon_seconds == 604800


def test_repo_simulate_mini_factory():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "simulate_mini"
    cfg = load_build_config(SimulationPaths.from_root(root))
    assert cfg.dynamic_enabled is True
    assert cfg.horizon_seconds == 8000
    assert cfg.dynamic_disable_at == 4000
    assert cfg.dynamic_handle_delay == 500
    assert cfg.service_seconds == 180
    assert cfg.unload_seconds == 360
