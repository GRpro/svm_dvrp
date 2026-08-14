from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.simulate_kyiv_pechersk.aggregate_panel import (
    PANEL_FIELDS,
    cell_metrics,
    paired_deltas,
    planned_week_metres,
    require_panel,
    summarize,
)

TAPE = [
    {"id": "a", "time_s": "10000"},
    {"id": "b", "time_s": "20000"},
]


def _write_family(metric_dir: Path, *, served, dynamic, drives) -> None:
    metric_dir.mkdir(parents=True)
    for name, rows, fields in (
        ("metric_client_served.csv", served, ["client_id", "served_time"]),
        (
            "metric_dynamic_requests.csv",
            dynamic,
            ["client_id", "request_time", "outcome"],
        ),
        ("metric_drive_routes.csv", drives, ["drive_distance"]),
    ):
        with (metric_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)


def test_wait_inserted_serve_ignores_planner_ignored_later_serve(tmp_path):
    metric = tmp_path / "metric"
    _write_family(
        metric,
        served=[
            {"client_id": "a", "served_time": "80000"},
            {"client_id": "b", "served_time": "90000"},
        ],
        dynamic=[
            {"client_id": "a", "request_time": "10000", "outcome": "inserted"},
            {"client_id": "b", "request_time": "86400", "outcome": "planner_ignored"},
        ],
        drives=[{"drive_distance": "1000"}, {"drive_distance": "500"}],
    )
    row = cell_metrics(metric, tape_events=TAPE)
    assert row["extras_served"] == 1
    assert row["wait_s"] == 70000
    assert row["unserved_rate"] == pytest.approx(0.5)
    assert row["drive_distance_m"] == 1500
    assert row["f2_inserted"] == 1
    assert row["f2_planner_ignored"] == 1


def test_leftover_and_occ_abandoned_are_unserved(tmp_path):
    metric = tmp_path / "metric"
    tape = [
        {"id": "a", "time_s": "10000"},
        {"id": "b", "time_s": "20000"},
        {"id": "c", "time_s": "30000"},
    ]
    _write_family(
        metric,
        served=[
            {"client_id": "a", "served_time": "80000"},
            {"client_id": "b", "served_time": "90000"},
            {"client_id": "c", "served_time": "100000"},
        ],
        dynamic=[
            {"client_id": "a", "request_time": "10000", "outcome": "leftover"},
            {"client_id": "b", "request_time": "20000", "outcome": "occ_abandoned"},
            {"client_id": "c", "request_time": "30000", "outcome": "inserted"},
        ],
        drives=[{"drive_distance": "1"}],
    )
    row = cell_metrics(metric, tape_events=tape)
    assert row["extras_served"] == 1
    assert row["wait_s"] == 70000
    assert row["unserved_rate"] == pytest.approx(2 / 3)
    assert row["f2_leftover"] == 1
    assert row["f2_occ_abandoned"] == 1
    assert row["f2_inserted"] == 1


def test_inserted_without_serve_is_unserved(tmp_path):
    metric = tmp_path / "metric"
    _write_family(
        metric,
        served=[],
        dynamic=[{"client_id": "a", "request_time": "10000", "outcome": "inserted"}],
        drives=[{"drive_distance": "10"}],
    )
    row = cell_metrics(metric, tape_events=[{"id": "a", "time_s": "10000"}])
    assert row["extras_served"] == 0
    assert row["wait_s"] == ""
    assert row["unserved_rate"] == pytest.approx(1.0)


def test_same_id_serves_claimed_once(tmp_path):
    metric = tmp_path / "metric"
    tape = [
        {"id": "a", "time_s": "1000"},
        {"id": "a", "time_s": "5000"},
    ]
    _write_family(
        metric,
        served=[
            {"client_id": "a", "served_time": "2000"},
            {"client_id": "a", "served_time": "8000"},
        ],
        dynamic=[
            {"client_id": "a", "request_time": "1000", "outcome": "inserted"},
            {"client_id": "a", "request_time": "5000", "outcome": "inserted"},
        ],
        drives=[{"drive_distance": "1"}],
    )
    row = cell_metrics(metric, tape_events=tape)
    assert row["extras_served"] == 2
    assert row["wait_s"] == 2000  # (1000 + 3000) / 2


def test_summarize_and_paired_deltas():
    cells = [
        {"n": 10, "rep": 0, "policy": "cheapest_detour", "wait_s": 10, "drive_distance_m": 100, "unserved_rate": 0.2, "extras_served": 8, "extras_n": 10},
        {"n": 10, "rep": 1, "policy": "cheapest_detour", "wait_s": 30, "drive_distance_m": 300, "unserved_rate": 0.4, "extras_served": 6, "extras_n": 10},
        {"n": 10, "rep": 0, "policy": "next_stop", "wait_s": 4, "drive_distance_m": 200, "unserved_rate": 0.1, "extras_served": 9, "extras_n": 10},
        {"n": 10, "rep": 1, "policy": "next_stop", "wait_s": 8, "drive_distance_m": 400, "unserved_rate": 0.3, "extras_served": 7, "extras_n": 10},
    ]
    means = summarize(cells)
    cheap = next(row for row in means if row["policy"] == "cheapest_detour")
    nxt = next(row for row in means if row["policy"] == "next_stop")
    assert cheap["wait_s"] == 20
    assert nxt["drive_distance_m"] == 300
    deltas = paired_deltas(cells)
    assert len(deltas) == 2
    assert deltas[0]["wait_s"] == -6
    mean_row = paired_deltas(cells, include_mean=True)[-1]
    assert mean_row["rep"] == "mean"
    assert mean_row["n"] == 10
    assert mean_row["wait_s"] == -14
    assert "n" in PANEL_FIELDS


def test_paired_deltas_mean_row_per_n():
    cells = [
        {"n": 10, "rep": 0, "policy": "cheapest_detour", "wait_s": 10, "drive_distance_m": 100, "unserved_rate": 0.2},
        {"n": 10, "rep": 0, "policy": "next_stop", "wait_s": 4, "drive_distance_m": 200, "unserved_rate": 0.1},
        {"n": 30, "rep": 0, "policy": "cheapest_detour", "wait_s": 20, "drive_distance_m": 300, "unserved_rate": 0.4},
        {"n": 30, "rep": 0, "policy": "next_stop", "wait_s": 8, "drive_distance_m": 400, "unserved_rate": 0.2},
    ]
    deltas = paired_deltas(cells, include_mean=True)
    means = [row for row in deltas if row["rep"] == "mean"]
    assert [row["n"] for row in means] == [10, 30]
    assert means[0]["wait_s"] == -6
    assert means[1]["wait_s"] == -12


def test_paired_deltas_missing_policy_raises():
    cells = [
        {"n": 10, "rep": 0, "policy": "cheapest_detour", "wait_s": 10, "drive_distance_m": 100, "unserved_rate": 0.2},
    ]
    with pytest.raises(ValueError, match="missing next_stop"):
        paired_deltas(cells)


def test_summarize_blanks_wait_if_any_rep_blank():
    cells = [
        {"n": 10, "rep": 0, "policy": "cheapest_detour", "wait_s": 10, "drive_distance_m": 100, "unserved_rate": 0.2, "extras_served": 8, "extras_n": 10},
        {"n": 10, "rep": 1, "policy": "cheapest_detour", "wait_s": "", "drive_distance_m": 300, "unserved_rate": 1.0, "extras_served": 0, "extras_n": 10},
    ]
    cheap = summarize(cells)[0]
    assert cheap["wait_s"] == ""
    assert cheap["drive_distance_m"] == 200


def test_paired_deltas_blank_wait_from_pandas_nan():
    cells = [
        {"n": 10, "rep": 0, "policy": "cheapest_detour", "wait_s": float("nan"), "drive_distance_m": 100, "unserved_rate": 1.0},
        {"n": 10, "rep": 0, "policy": "next_stop", "wait_s": "", "drive_distance_m": 200, "unserved_rate": 1.0},
    ]
    deltas = paired_deltas(cells, include_mean=True)
    assert deltas[0]["wait_s"] == ""
    assert deltas[0]["drive_distance_m"] == 100
    assert deltas[-1]["rep"] == "mean"
    assert deltas[-1]["wait_s"] == ""


def test_missing_csv_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="family CSV"):
        cell_metrics(tmp_path / "missing", tape_events=TAPE, planned_km_m=0)


def _mix_tape(n: int) -> list[dict[str, str]]:
    return [{"id": chr(ord("a") + i), "time_s": str(10_000 * (i + 1))} for i in range(n)]


def test_mix_ae1_cheapest_inserted_without_serve(tmp_path):
    metric = tmp_path / "metric"
    tape = _mix_tape(10)
    dynamic = (
        [{"client_id": chr(ord("a") + i), "request_time": str(10_000 * (i + 1)), "outcome": "inserted"} for i in range(7)]
    )
    served = [
        {"client_id": "a", "served_time": "20000"},
        {"client_id": "b", "served_time": "30000"},
        {"client_id": "c", "served_time": "40000"},
    ]
    _write_family(metric, served=served, dynamic=dynamic, drives=[{"drive_distance": "370000"}])
    row = cell_metrics(metric, tape_events=tape, planned_km_m=2_000_000)
    assert row["mix_served"] == 3
    assert row["mix_inserted_without_serve"] == 4
    assert row["mix_no_request"] == 3
    assert row["mix_planner_ignored"] == 0
    assert row["mix_leftover"] == 0
    assert row["mix_occ_abandoned"] == 0
    assert row["planned_km_m"] == 2_000_000
    assert row["remainder_m"] == 370000 - 2_000_000


def test_mix_ae2_next_stop_no_request(tmp_path):
    metric = tmp_path / "metric"
    tape = _mix_tape(10)
    dynamic = [
        {"client_id": "a", "request_time": "10000", "outcome": "inserted"},
        {"client_id": "b", "request_time": "20000", "outcome": "inserted"},
    ]
    served = [
        {"client_id": "a", "served_time": "15000"},
        {"client_id": "b", "served_time": "25000"},
    ]
    _write_family(metric, served=served, dynamic=dynamic, drives=[{"drive_distance": "2150000"}])
    row = cell_metrics(metric, tape_events=tape, planned_km_m=2_000_000)
    assert row["mix_served"] == 2
    assert row["mix_inserted_without_serve"] == 0
    assert row["mix_no_request"] == 8
    assert row["remainder_m"] == 150_000


def test_shared_planned_km_signed_remainder(tmp_path):
    planned = 2_000_000
    cheap = tmp_path / "cheap"
    nxt = tmp_path / "next"
    tape = [{"id": "a", "time_s": "10000"}]
    _write_family(
        cheap,
        served=[{"client_id": "a", "served_time": "20000"}],
        dynamic=[{"client_id": "a", "request_time": "10000", "outcome": "inserted"}],
        drives=[{"drive_distance": "370000"}],
    )
    _write_family(
        nxt,
        served=[{"client_id": "a", "served_time": "20000"}],
        dynamic=[{"client_id": "a", "request_time": "10000", "outcome": "inserted"}],
        drives=[{"drive_distance": "2150000"}],
    )
    cheap_row = cell_metrics(cheap, tape_events=tape, planned_km_m=planned)
    next_row = cell_metrics(nxt, tape_events=tape, planned_km_m=planned)
    assert cheap_row["planned_km_m"] == next_row["planned_km_m"] == planned
    assert cheap_row["remainder_m"] < 0
    assert next_row["remainder_m"] > cheap_row["remainder_m"]


def test_summarize_keeps_mix_and_remainder():
    cells = [
        {
            "n": 10,
            "rep": 0,
            "policy": "cheapest_detour",
            "wait_s": 10,
            "drive_distance_m": 100,
            "unserved_rate": 0.2,
            "extras_served": 3,
            "extras_n": 10,
            "mix_served": 3,
            "mix_inserted_without_serve": 4,
            "mix_no_request": 3,
            "mix_planner_ignored": 0,
            "mix_leftover": 0,
            "mix_occ_abandoned": 0,
            "planned_km_m": 2000,
            "remainder_m": -1900,
        },
        {
            "n": 10,
            "rep": 1,
            "policy": "cheapest_detour",
            "wait_s": 30,
            "drive_distance_m": 300,
            "unserved_rate": 0.4,
            "extras_served": 5,
            "extras_n": 10,
            "mix_served": 5,
            "mix_inserted_without_serve": 2,
            "mix_no_request": 3,
            "mix_planner_ignored": 0,
            "mix_leftover": 0,
            "mix_occ_abandoned": 0,
            "planned_km_m": 2000,
            "remainder_m": -1700,
        },
    ]
    cheap = summarize(cells)[0]
    assert cheap["wait_s"] == 20
    assert cheap["mix_served"] == pytest.approx(4.0)
    assert cheap["mix_inserted_without_serve"] == pytest.approx(3.0)
    assert cheap["mix_no_request"] == pytest.approx(3.0)
    assert cheap["mix_planner_ignored"] == 0
    assert cheap["planned_km_m"] == 2000
    assert cheap["remainder_m"] == -1800
    assert cheap["wait_s"] != ""


def test_planned_week_metres_from_batch_metric(tmp_path):
    path = tmp_path / "metric_drive_routes.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["drive_distance"])
        writer.writeheader()
        writer.writerows([{"drive_distance": "100"}, {"drive_distance": "250"}])
    assert planned_week_metres(batch_metric=path) == 350


def test_planned_week_metres_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="planned-week"):
        planned_week_metres(
            batch_metric=tmp_path / "missing.csv",
            batch_routes=tmp_path / "no_routes.txt",
            route_states=tmp_path / "no_states.csv",
        )


def test_require_panel_stale_missing_mix(tmp_path):
    path = tmp_path / "panel.csv"
    path.write_text(
        "n,rep,policy,wait_s,drive_distance_m,unserved_rate\n10,0,cheapest_detour,1,1,0.5\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="stale panel.csv"):
        require_panel(path)


def test_require_panel_missing_raises_rebuild(tmp_path):
    with pytest.raises(SystemExit, match="build_tapes.py") as exc:
        require_panel(tmp_path / "panel.csv")
    assert "run_ensemble.py" in str(exc.value)


def test_require_panel_stale_overflow_columns(tmp_path):
    path = tmp_path / "panel.csv"
    path.write_text("n,rep,policy,extras_served,f1_floor\n10,0,cheapest_detour,1,1\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="stale panel.csv"):
        require_panel(path)


def test_collect_panel_missing_cells_exits(tmp_path):
    from experiments.simulate_kyiv_pechersk.run_ensemble import collect_panel

    with pytest.raises(SystemExit, match="missing"):
        collect_panel(tmp_path)


def test_archive_metric_replaces_without_leaving_tmp(tmp_path):
    from experiments.simulate_kyiv_pechersk.run_ensemble import archive_metric

    src = tmp_path / "cell"
    (src / "metric").mkdir(parents=True)
    (src / "metric" / "metric_client_served.csv").write_text("ok\n", encoding="utf-8")
    dest = tmp_path / "results" / "metric"
    dest.mkdir(parents=True)
    (dest / "old.csv").write_text("stale\n", encoding="utf-8")
    archive_metric(src, dest)
    assert (dest / "metric_client_served.csv").is_file()
    assert not (dest / "old.csv").exists()
    assert not dest.with_name("metric.tmp").exists()




def test_archive_only_refuses_missing_tapes(tmp_path, monkeypatch):
    from experiments.simulate_kyiv_pechersk import run_ensemble as re

    wrote: list[int] = []
    monkeypatch.setattr(re, "write_all_tapes", lambda *_a, **_k: wrote.append(1))
    monkeypatch.setattr(re, "tape_path", lambda *_a, **_k: tmp_path / "missing_tape.json")
    with pytest.raises(SystemExit, match="archive-only"):
        re.main(
            [
                "--archive-only",
                "--cells",
                str(tmp_path / "cells"),
                "--results",
                str(tmp_path / "results"),
            ]
        )
    assert wrote == []


def test_skip_sim_does_not_rematerialize(tmp_path, monkeypatch):
    from experiments.simulate_kyiv_pechersk import run_ensemble as re

    called: list[int] = []
    monkeypatch.setattr(re, "rematerialize_pair", lambda *_a, **_k: called.append(1) or {})
    monkeypatch.setattr(re, "write_all_tapes", lambda *_a, **_k: None)
    with pytest.raises(SystemExit, match="missing"):
        re.main(
            [
                "--skip-sim",
                "--cells",
                str(tmp_path / "cells"),
                "--results",
                str(tmp_path / "results"),
            ]
        )
    assert called == []
