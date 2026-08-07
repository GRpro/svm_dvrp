"""NetConfig dynamic admit window fields and validation."""

from __future__ import annotations

import pytest

from swmdcvrptw.mtdvrptw import (
    DEFAULT_CLIENT_CAP_FULL,
    DEFAULT_CLIENT_CAP_OVERFLOW,
    DEFAULT_SENSOR_MEASURE_PERIOD,
    DEFAULT_VEHICLE_CAP_MAX,
    P_HIGH_0,
    P_LOW,
    NetConfig,
    build_net,
)
from test.ssa.harness import mini_config


def test_from_defaults_cap_and_sensor_literals():
    cfg = NetConfig.from_defaults()
    assert cfg.vehicle_cap_max == DEFAULT_VEHICLE_CAP_MAX == 20000
    assert cfg.client_cap_full == DEFAULT_CLIENT_CAP_FULL == 4000
    assert cfg.client_cap_overflow == DEFAULT_CLIENT_CAP_OVERFLOW == 5000
    assert cfg.sensor_measure_period == DEFAULT_SENSOR_MEASURE_PERIOD == 3600


def test_netconfig_has_no_priority_fields():
    cfg = NetConfig.from_defaults()
    for name in (
        "p_high_0",
        "p_high_1",
        "p_high_2",
        "p_high_3",
        "p_normal",
        "p_low",
    ):
        assert not hasattr(cfg, name)


def test_build_net_binds_priority_and_cap_env():
    import swmdcvrptw.sim_user as sim_user

    _cpn, _marking, context = build_net(sim_user, NetConfig.from_defaults())
    assert context.env["P_HIGH_0"] == P_HIGH_0
    assert context.env["P_LOW"] == P_LOW
    assert context.env["vehicle_cap_max"] == DEFAULT_VEHICLE_CAP_MAX
    assert context.env["client_cap_full"] == DEFAULT_CLIENT_CAP_FULL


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
