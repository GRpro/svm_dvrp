"""Tests for dynamic_requests OCEL projection and CSV analyzer."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from metric.dynamic import compute
from metric.ocel_project import (
    FAMILY_CSV_FILES,
    project_dynamic_requests,
    write_family_csvs,
)


def test_project_dynamic_requests_empty_index():
    index = MagicMock()
    index.iter_events = MagicMock(return_value=iter([]))
    assert project_dynamic_requests(index) == []


def test_write_dynamic_family_header(tmp_path):
    written = write_family_csvs({"dynamic_requests": []}, tmp_path)
    path = written["dynamic_requests"]
    assert path.name == FAMILY_CSV_FILES["dynamic_requests"]
    header = path.read_text(encoding="utf-8").splitlines()[0]
    assert "outcome" in header
    assert "fail_reason" in header


def test_metric_dynamic_compute_prints_outcomes(tmp_path, capsys):
    csv_path = tmp_path / "metric_dynamic_requests.csv"
    pd.DataFrame(
        [
            {
                "client_id": "c1",
                "request_time": 1000,
                "overflow": False,
                "outcome": "planner_ignored",
                "attempts": 1,
                "accept_time": 1000,
                "outcome_time": 1120,
                "latency": 120,
                "fail_reason": "",
                "freeze_seconds": 0,
            },
            {
                "client_id": "c2",
                "request_time": 2000,
                "overflow": False,
                "outcome": "occ_abandoned",
                "attempts": 3,
                "accept_time": 2000,
                "outcome_time": 2500,
                "latency": 500,
                "fail_reason": "version_mismatch",
                "freeze_seconds": 40,
            },
        ]
    ).to_csv(csv_path, index=False)

    compute(csv_path, horizon_seconds=5000)
    out = capsys.readouterr().out
    assert "planner_ignored" in out
    assert "occ_abandoned" in out
    assert "version_mismatch" in out
    assert "FREEZE OCCUPANCY" in out
