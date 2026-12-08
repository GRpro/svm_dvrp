"""CLI path args for input partition helpers."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from input.route_states_partition import main as route_partition_main
from input.route_states_partition import split_csv_to_cpn_partitions


def _write_route_states_csv(path: Path) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "from",
                "to",
                "distance_m",
                "duration_s",
                "duration_traffic_s",
                "time_s",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "from": "depot",
                "to": "c1",
                "distance_m": 100,
                "duration_s": 10,
                "duration_traffic_s": 12,
                "time_s": 0,
            }
        )
        writer.writerow(
            {
                "from": "c1",
                "to": "depot",
                "distance_m": 100,
                "duration_s": 10,
                "duration_traffic_s": 12,
                "time_s": 10800,
            }
        )


def test_split_csv_to_cpn_partitions_writes_under_output_dir(tmp_path: Path) -> None:
    csv_path = tmp_path / "route_states.csv"
    out_dir = tmp_path / "out"
    _write_route_states_csv(csv_path)

    split_csv_to_cpn_partitions(str(csv_path), output_dir=str(out_dir))

    assert (out_dir / "route_states_0.txt").is_file()
    assert (out_dir / "route_states_10800.txt").is_file()
    assert (out_dir / "route_states_partitions.txt").is_file()


def test_route_states_partition_main_missing_input(tmp_path: Path) -> None:
    missing = tmp_path / "missing.csv"
    with pytest.raises(SystemExit, match="Input not found"):
        route_partition_main(
            ["--input", str(missing), "--output-dir", str(tmp_path / "out")]
        )


def test_route_states_partition_requires_output_dir(tmp_path: Path) -> None:
    csv_path = tmp_path / "route_states.csv"
    _write_route_states_csv(csv_path)
    with pytest.raises(SystemExit):
        route_partition_main(["--input", str(csv_path)])


def test_client_states_generate_requires_contracts(tmp_path: Path) -> None:
    from input.client_states_generate import main as generate_main

    locs = tmp_path / "locations.csv"
    locs.write_text("name,lat,lon\nc1,0,0\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        generate_main(["--locations", str(locs), "--output", str(tmp_path / "out.csv")])

