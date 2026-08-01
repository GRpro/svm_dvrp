"""Wiring tests for the offline OCEL export runpoint (no full-week simulation)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sim_ocel_mod():
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        for name in ("sim_ocel", "run_sim_ocel"):
            if name in sys.modules:
                del sys.modules[name]
        return importlib.import_module("run_sim_ocel")
    finally:
        sys.path.pop(0)


def test_sim_ocel_imports_without_streamlit(sim_ocel_mod):
    assert hasattr(sim_ocel_mod, "run_ocel_export")
    assert hasattr(sim_ocel_mod, "default_output_path")
    assert "streamlit.web.cli" not in sys.modules


def test_default_output_path_under_simulate_ocel(sim_ocel_mod):
    path = sim_ocel_mod.default_output_path(PROJECT_ROOT)
    assert path == PROJECT_ROOT / "simulate" / "ocel" / "week1.jsonocel"


def test_run_ocel_export_wires_build_simulate_write(sim_ocel_mod, tmp_path):
    fake_cpn = object()
    fake_marking = object()
    fake_context = object()
    fake_ocel = MagicMock()
    fake_ocel.events = [1, 2, 3]
    fake_config = object()
    out = tmp_path / "nested" / "out.jsonocel"
    user_mod = object()
    call_order: list[str] = []

    def track_seed(n):
        call_order.append(f"seed:{n}")

    def track_simulate(*_a, **_k):
        call_order.append("simulate")
        return fake_ocel

    with (
        patch.object(
            sim_ocel_mod.NetConfig,
            "from_defaults",
            return_value=fake_config,
        ) as from_defaults,
        patch.object(
            sim_ocel_mod,
            "build_net",
            return_value=(fake_cpn, fake_marking, fake_context),
        ) as build_net,
        patch.object(
            sim_ocel_mod,
            "simulate_cpn_to_ocel",
            side_effect=track_simulate,
        ) as simulate,
        patch.object(sim_ocel_mod, "write_ocel2") as write_ocel2,
        patch.object(sim_ocel_mod.random, "seed", side_effect=track_seed) as seed_fn,
    ):
        result = sim_ocel_mod.run_ocel_export(
            user_mod,
            output_path=out,
            seed=42,
            project_root=PROJECT_ROOT,
        )

    from_defaults.assert_called_once_with(
        batch_routes_path=PROJECT_ROOT / "simulate" / "model" / "result_batch_routes_1.txt",
    )
    build_net.assert_called_once_with(user_mod, fake_config)
    seed_fn.assert_called_once_with(42)
    simulate.assert_called_once_with(fake_cpn, fake_marking, fake_context)
    write_ocel2.assert_called_once_with(fake_ocel, str(out))
    assert result == out
    assert out.parent.is_dir()
    assert call_order == ["seed:42", "simulate"]


def test_run_ocel_export_uses_default_path_when_output_omitted(sim_ocel_mod, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    fake_ocel = MagicMock()
    fake_ocel.events = []
    fake_config = object()

    with (
        patch.object(
            sim_ocel_mod.NetConfig,
            "from_defaults",
            return_value=fake_config,
        ) as from_defaults,
        patch.object(
            sim_ocel_mod,
            "build_net",
            return_value=(object(), object(), object()),
        ) as build_net,
        patch.object(sim_ocel_mod, "simulate_cpn_to_ocel", return_value=fake_ocel),
        patch.object(sim_ocel_mod, "write_ocel2") as write_ocel2,
        patch.object(sim_ocel_mod.random, "seed"),
    ):
        result = sim_ocel_mod.run_ocel_export(
            object(),
            output_path=None,
            seed=0,
            project_root=root,
        )

    expected = root / "simulate" / "ocel" / "week1.jsonocel"
    assert result == expected
    write_ocel2.assert_called_once_with(fake_ocel, str(expected))
    from_defaults.assert_called_once_with(
        batch_routes_path=root / "simulate" / "model" / "result_batch_routes_1.txt",
    )
    assert build_net.call_args.args[1] is fake_config


def test_run_ocel_export_fixture_root_applies_paths(sim_ocel_mod, tmp_path):
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    fake_ocel = MagicMock()
    fake_ocel.events = []
    fake_config = object()
    user_mod = MagicMock()

    with (
        patch.object(
            sim_ocel_mod.NetConfig,
            "from_defaults",
            return_value=fake_config,
        ) as from_defaults,
        patch.object(
            sim_ocel_mod,
            "build_net",
            return_value=(object(), object(), object()),
        ) as build_net,
        patch.object(sim_ocel_mod, "simulate_cpn_to_ocel", return_value=fake_ocel),
        patch.object(sim_ocel_mod, "write_ocel2") as write_ocel2,
        patch.object(sim_ocel_mod.random, "seed"),
    ):
        result = sim_ocel_mod.run_ocel_export(
            user_mod,
            output_path=None,
            seed=0,
            project_root=PROJECT_ROOT,
            fixture_root=fixture,
        )

    expected = fixture.resolve() / "ocel" / "week1.jsonocel"
    assert result == expected
    write_ocel2.assert_called_once_with(fake_ocel, str(expected))
    assert user_mod.base_path.endswith("/")
    assert str(fixture.resolve()) in user_mod.base_path
    from_defaults.assert_called_once_with(
        batch_routes_path=fixture.resolve() / "model" / "result_batch_routes_1.txt",
    )
    build_net.assert_called_once_with(user_mod, fake_config)
