from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.simulate_kyiv_pechersk.build_tapes import (
    EXTRA_LITRES,
    HORIZON_SECONDS,
    LOADS,
    draw_tape,
    parse_loads,
    write_all_tapes,
    write_tape,
)
from experiments.simulate_kyiv_pechersk.materialize import materialize_extras
from experiments.simulate_kyiv_pechersk.run_ensemble import rematerialize_pair, write_cell_config

_YARDS = [
    {"id": f"yard {i}", "lat": 50.4 + i * 0.001, "lon": 30.5 + i * 0.001}
    for i in range(60)
]


def test_seeded_draw_is_n_distinct_existing_ids():
    rows = draw_tape(_YARDS, n=10, rep=0, seed=0)
    assert len(rows) == 10
    ids = [row["id"] for row in rows]
    assert len(set(ids)) == 10
    assert set(ids) <= {yard["id"] for yard in _YARDS}
    for row in rows:
        assert int(row["cap"]) == EXTRA_LITRES
        assert 0 <= int(row["time_s"]) < HORIZON_SECONDS
    assert draw_tape(_YARDS, n=10, rep=0, seed=0) == rows
    assert draw_tape(_YARDS, n=10, rep=1, seed=0) != rows


def test_n_50_fits_weekly_pool():
    rows = draw_tape(_YARDS, n=50, rep=0, seed=1)
    assert len(rows) == 50
    assert len({row["id"] for row in rows}) == 50


def test_n_exceeds_pool_raises():
    with pytest.raises(ValueError, match="distinct"):
        draw_tape(_YARDS[:5], n=10, rep=0, seed=0)


def test_write_tape_roundtrip(tmp_path):
    dest = tmp_path / "tapes" / "n_10" / "rep_0.csv"
    rows = write_tape(_YARDS, dest, n=10, rep=0, seed=0)
    loaded = list(csv.DictReader(dest.open(encoding="utf-8")))
    assert [row["id"] for row in loaded] == [row["id"] for row in rows]
    assert LOADS == (10, 20, 30, 40, 50)


def test_parse_loads_subset_and_rejects_unknown():
    assert parse_loads(None) == LOADS
    assert parse_loads("20,40") == (20, 40)
    with pytest.raises(ValueError, match="unknown"):
        parse_loads("15")


def test_write_all_tapes_respects_loads_subset(tmp_path):
    baseline = tmp_path / "batch"
    (baseline / "model").mkdir(parents=True)
    clients = "\n".join(f'1`"yard {i}"@0' for i in range(60)) + "\n"
    (baseline / "clients.txt").write_text(clients, encoding="utf-8")
    with (baseline / "locations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "lat", "lon"])
        writer.writeheader()
        writer.writerow({"name": "depot", "lat": "50.5", "lon": "30.4"})
        for i in range(60):
            writer.writerow(
                {
                    "name": f"yard {i}",
                    "lat": f"{50.4 + i * 0.001:.7f}",
                    "lon": f"{30.5 + i * 0.001:.7f}",
                }
            )
    root = tmp_path / "exp"
    old = root / "tapes" / "n_10" / "rep_0.csv"
    old.parent.mkdir(parents=True)
    old.write_text("id,lat,lon,cap,time_s\nold,0,0,1100,1\n", encoding="utf-8")
    written = write_all_tapes(baseline, root, seed=0, loads=(20, 40))
    assert len(written) == 10
    assert "old" in old.read_text(encoding="utf-8")
    assert (root / "tapes" / "n_20" / "rep_0.csv").is_file()
    assert (root / "tapes" / "n_40" / "rep_0.csv").is_file()
    assert not (root / "tapes" / "n_30").exists()


def _mini_baseline(tmp_path: Path) -> Path:
    root = tmp_path / "batch"
    (root / "model").mkdir(parents=True)
    (root / "clients.txt").write_text('1`"c1"@0\n', encoding="utf-8")
    (root / "vehicles.txt").write_text('1`"v1"@0\n', encoding="utf-8")
    with (root / "locations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "lat", "lon"])
        writer.writeheader()
        writer.writerows(
            [
                {"name": "depot", "lat": "50.50", "lon": "30.40"},
                {"name": "unload", "lat": "50.22", "lon": "30.51"},
                {"name": "c1", "lat": "50.40", "lon": "30.50"},
            ]
        )
    with (root / "client_states.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "cap", "time_s"])
        writer.writeheader()
        writer.writerow({"id": "c1", "cap": "990", "time_s": "0"})
    (root / "model" / "result_batch_routes.txt").write_text(
        '1`{id="v1",current={id="depot",lat=50.5,lon=30.4},'
        "locs=[],dur=0,dist=0,cap=0,tw={s=0,e=36000},meta={}}@0\n",
        encoding="utf-8",
    )
    (root / "route_states_0.txt").write_text(
        '1`{from="depot",to="c1",e_dist=100,e_time=10}@0\n',
        encoding="utf-8",
    )
    return root


def test_materialize_existing_id_does_not_clone_client(tmp_path):
    baseline = _mini_baseline(tmp_path)
    events = [
        {
            "id": "c1",
            "lat": "50.4000000",
            "lon": "30.5000000",
            "cap": "1100",
            "time_s": "1000",
        }
    ]
    out = tmp_path / "cell"
    materialize_extras(baseline, out, events)
    tokens = (out / "clients.txt").read_text(encoding="utf-8").splitlines()
    assert tokens == ['1`"c1"@0']
    loc_names = [row["name"] for row in csv.DictReader((out / "locations.csv").open())]
    assert loc_names.count("c1") == 1
    fills = list(csv.DictReader((out / "client_states.csv").open()))
    assert {"id": "c1", "cap": "1100", "time_s": "1000"} in fills
    extras = list(csv.DictReader((out / "new_client_events.csv").open()))
    assert extras == events
    assert "c1" in (out / "route_states_0.txt").read_text(encoding="utf-8")


def test_pair_shares_events_and_cheapest_config(tmp_path):
    baseline = _mini_baseline(tmp_path)
    events = [
        {
            "id": "c1",
            "lat": "50.4000000",
            "lon": "30.5000000",
            "cap": "1100",
            "time_s": "1000",
        }
    ]
    built = rematerialize_pair(baseline, tmp_path / "cells", events, n=10, rep=0)
    cheap = built["cheapest_detour"] / "new_client_events.csv"
    nxt = built["next_stop"] / "new_client_events.csv"
    assert cheap.read_bytes() == nxt.read_bytes()
    write_cell_config(built["cheapest_detour"], "cheapest_detour")
    text = (built["cheapest_detour"] / "config.py").read_text(encoding="utf-8")
    assert "DefaultDynamicAlgorithm" in text
    assert "dynamic_enabled=True" in text
    assert "SENSOR_PERIOD = 7_200" in text
