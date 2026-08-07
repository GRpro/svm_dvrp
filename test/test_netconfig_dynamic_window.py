"""NetConfig dynamic admit window fields and validation."""

from __future__ import annotations

import pytest

from swmdcvrptw.mtdvrptw import NetConfig
from test.ssa.harness import mini_config


def test_defaults_enable_zero_disable_equals_horizon():
    cfg = NetConfig.from_defaults()
    assert cfg.dynamic_enable_at == 0
    assert cfg.dynamic_disable_at == cfg.horizon_seconds == 604800


def test_from_defaults_disable_tracks_custom_horizon():
    cfg = NetConfig.from_defaults(horizon_seconds=5000)
    assert cfg.dynamic_enable_at == 0
    assert cfg.dynamic_disable_at == 5000


def test_enable_equals_disable_raises():
    with pytest.raises(ValueError, match="dynamic_enable_at"):
        mini_config(horizon_seconds=100, dynamic_enable_at=50, dynamic_disable_at=50)


def test_disable_greater_than_horizon_raises():
    with pytest.raises(ValueError, match="dynamic_disable_at"):
        mini_config(horizon_seconds=100, dynamic_enable_at=0, dynamic_disable_at=101)


def test_enable_negative_raises():
    with pytest.raises(ValueError, match="dynamic_enable_at"):
        mini_config(horizon_seconds=100, dynamic_enable_at=-1, dynamic_disable_at=50)


def test_enable_positive_disable_at_horizon_ok():
    cfg = mini_config(horizon_seconds=100, dynamic_enable_at=10, dynamic_disable_at=100)
    assert cfg.dynamic_enable_at == 10
    assert cfg.dynamic_disable_at == 100


def test_horizon_zero_allows_degenerate_empty_window():
    cfg = NetConfig.from_defaults(horizon_seconds=0)
    assert cfg.dynamic_enable_at == 0
    assert cfg.dynamic_disable_at == 0
