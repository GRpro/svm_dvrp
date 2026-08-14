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


def test_default_output_path_under_simulate_metric(sim_ocel_mod):
    path = sim_ocel_mod.default_output_path(PROJECT_ROOT)
    assert path == PROJECT_ROOT / "simulate" / "metric" / "run.jsonocel"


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
            sim_ocel_mod,
            "load_build_config",
            return_value=fake_config,
        ) as load_cfg,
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

    load_cfg.assert_called_once()
    assert load_cfg.call_args.args[0].root == (PROJECT_ROOT / "simulate").resolve()
    build_net.assert_called_once_with(user_mod, fake_config)
    seed_fn.assert_called_once_with(42)
    simulate.assert_called_once_with(
        fake_cpn, fake_marking, fake_context, skip_object_types=set()
    )
    write_ocel2.assert_called_once_with(fake_ocel, str(out))
    assert result == out
    assert out.parent.is_dir()
    assert call_order == ["seed:42", "simulate"]


def test_run_ocel_export_skips_routes_when_route_states_exist(sim_ocel_mod, tmp_path):
    (tmp_path / "route_states.csv").write_text("ok\n", encoding="utf-8")
    fake_ocel = MagicMock()
    fake_ocel.events = []
    with (
        patch.object(sim_ocel_mod, "load_build_config", return_value=object()),
        patch.object(
            sim_ocel_mod,
            "build_net",
            return_value=(object(), object(), object()),
        ),
        patch.object(sim_ocel_mod, "simulate_cpn_to_ocel", return_value=fake_ocel) as simulate,
        patch.object(sim_ocel_mod, "write_ocel2"),
        patch.object(sim_ocel_mod.random, "seed"),
    ):
        sim_ocel_mod.run_ocel_export(
            MagicMock(),
            output_path=tmp_path / "out.jsonocel",
            seed=0,
            project_root=PROJECT_ROOT,
            root=tmp_path,
        )
    assert simulate.call_args.kwargs["skip_object_types"] == {"ROUTES"}


def test_run_ocel_export_uses_default_path_when_output_omitted(sim_ocel_mod, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    fake_ocel = MagicMock()
    fake_ocel.events = []
    fake_config = object()

    with (
        patch.object(
            sim_ocel_mod,
            "load_build_config",
            return_value=fake_config,
        ) as load_cfg,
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

    expected = root / "simulate" / "metric" / "run.jsonocel"
    assert result == expected
    write_ocel2.assert_called_once_with(fake_ocel, str(expected))
    load_cfg.assert_called_once()
    assert build_net.call_args.args[1] is fake_config


def test_run_ocel_export_root_applies_paths(sim_ocel_mod, tmp_path):
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    fake_ocel = MagicMock()
    fake_ocel.events = []
    fake_config = object()
    user_mod = MagicMock()

    with (
        patch.object(
            sim_ocel_mod,
            "load_build_config",
            return_value=fake_config,
        ) as load_cfg,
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
            root=fixture,
        )

    expected = fixture.resolve() / "metric" / "run.jsonocel"
    assert result == expected
    write_ocel2.assert_called_once_with(fake_ocel, str(expected))
    assert user_mod.base_path.endswith("/")
    assert str(fixture.resolve()) in user_mod.base_path
    load_cfg.assert_called_once()
    assert load_cfg.call_args.args[0].root == fixture.resolve()
    build_net.assert_called_once_with(user_mod, fake_config)


def test_run_ocel_export_uses_passed_config_without_loader(sim_ocel_mod, tmp_path):
    fake_ocel = MagicMock()
    fake_ocel.events = []
    fake_config = object()

    with (
        patch.object(sim_ocel_mod, "load_build_config") as load_cfg,
        patch.object(
            sim_ocel_mod,
            "build_net",
            return_value=(object(), object(), object()),
        ),
        patch.object(sim_ocel_mod, "simulate_cpn_to_ocel", return_value=fake_ocel),
        patch.object(sim_ocel_mod, "write_ocel2"),
        patch.object(sim_ocel_mod.random, "seed"),
    ):
        sim_ocel_mod.run_ocel_export(
            object(),
            output_path=tmp_path / "out.jsonocel",
            seed=0,
            project_root=PROJECT_ROOT,
            config=fake_config,
        )

    load_cfg.assert_not_called()


def _stub_core_inputs(root: Path) -> None:
    for name in (
        "clients.txt",
        "vehicles.txt",
        "route_states_partitions.txt",
        "client_states_partitions.txt",
    ):
        (root / name).write_text("", encoding="utf-8")


def test_main_loads_build_config_and_passes_it(sim_ocel_mod, tmp_path):
    _stub_core_inputs(tmp_path)
    user_mod = MagicMock()
    fake_config = object()
    with (
        patch.object(sim_ocel_mod, "load_user_module", return_value=user_mod),
        patch.object(sim_ocel_mod, "load_build_config", return_value=fake_config) as load_cfg,
        patch.object(sim_ocel_mod, "run_ocel_export") as export,
    ):
        code = sim_ocel_mod.main(
            [
                "--root",
                str(tmp_path),
                "--seed",
                "3",
            ]
        )

    assert code == 0
    load_cfg.assert_called_once()
    export.assert_called_once()
    kwargs = export.call_args.kwargs
    assert kwargs["root"] == tmp_path
    assert kwargs["seed"] == 3
    assert kwargs["config"] is fake_config


def test_main_rejects_dynamic_flag(sim_ocel_mod, tmp_path):
    _stub_core_inputs(tmp_path)
    with pytest.raises(SystemExit):
        sim_ocel_mod.main(["--root", str(tmp_path), "--dynamic"])


def test_main_blank_root_falls_back_without_treating_cwd_as_root(sim_ocel_mod, tmp_path, monkeypatch):
    """Regression: ``--root ''`` must not resolve to Path('.') (repo cwd)."""
    monkeypatch.chdir(tmp_path)
    user_mod = MagicMock()
    fake_config = object()
    with (
        patch.object(sim_ocel_mod, "load_user_module", return_value=user_mod),
        patch.object(sim_ocel_mod, "load_build_config", return_value=fake_config),
        patch.object(sim_ocel_mod, "run_ocel_export") as export,
        patch.object(
            sim_ocel_mod.SimulationPaths,
            "require_core_inputs",
            lambda self: None,
        ),
    ):
        code = sim_ocel_mod.main(["--root", ""])

    assert code == 0
    # Blank → None passed through; export uses default simulate/
    assert export.call_args.kwargs["root"] is None
    assert export.call_args.kwargs["config"] is fake_config
