"""Pytest fixtures for SSA family worlds."""

from __future__ import annotations

import pytest

from test.ssa.worlds import interleaved_smoke_world, quiet_hv_world


@pytest.fixture
def mini_dynamic_off():
    return quiet_hv_world()


@pytest.fixture
def mini_dynamic_on():
    return interleaved_smoke_world()
