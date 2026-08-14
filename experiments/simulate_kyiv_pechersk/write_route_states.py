#!/usr/bin/env python3
"""Build a single-partition Euclidean night map for the Pechersk СФ run.

Writes ``route_states.csv``, ``route_states_0.txt``, and
``route_states_partitions.txt`` (one snapshot at t=0). Travel is static, so
seven nightly copies are unnecessary.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from input.route_states_partition import remove_files_by_prefix

NIGHT_SPEED_M_S = 50_000 / 3_600  # 50 km/h night traffic


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def load_locations(path: Path) -> dict[str, tuple[float, float]]:
    coords: dict[str, tuple[float, float]] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            coords[row["name"]] = (float(row["lat"]), float(row["lon"]))
    return coords


def edge_rows(coords: dict[str, tuple[float, float]], *, time_s: int = 0) -> list[dict[str, str | int]]:
    names = list(coords)
    rows: list[dict[str, str | int]] = []
    for a in names:
        for b in names:
            if a == b:
                dist, dur = 0, 0
            else:
                lat1, lon1 = coords[a]
                lat2, lon2 = coords[b]
                dist = int(round(haversine_m(lat1, lon1, lat2, lon2)))
                dur = max(1, int(round(dist / NIGHT_SPEED_M_S)))
            rows.append(
                {
                    "time_s": time_s,
                    "from": a,
                    "to": b,
                    "distance_m": dist,
                    "duration_traffic_s": dur,
                }
            )
    return rows


def write_route_states_csv(path: Path, rows: list[dict[str, str | int]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["time_s", "from", "to", "distance_m", "duration_traffic_s"],
        )
        writer.writeheader()
        writer.writerows(rows)


def write_cpn_partition(path: Path, rows: list[dict[str, str | int]]) -> None:
    path.write_text(
        "\n".join(
            f'1`{{from="{r["from"]}",to="{r["to"]}",'
            f'e_dist={r["distance_m"]},e_time={r["duration_traffic_s"]}}}'
            f'@{r["time_s"]}'
            for r in rows
        )
        + "\n",
        encoding="utf-8",
    )


def write_route_states(locations_path: Path, output_dir: Path) -> int:
    coords = load_locations(locations_path)
    rows = edge_rows(coords, time_s=0)
    output_dir.mkdir(parents=True, exist_ok=True)
    remove_files_by_prefix(str(output_dir), "route_states_")
    write_route_states_csv(output_dir / "route_states.csv", rows)
    write_cpn_partition(output_dir / "route_states_0.txt", rows)
    (output_dir / "route_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
    return len(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locations", default=str(_HERE / "locations.csv"))
    parser.add_argument("--output-dir", default=str(_HERE))
    args = parser.parse_args(argv)
    n = write_route_states(Path(args.locations), Path(args.output_dir))
    print(f"Wrote 1 partition (t=0) with {n} hops → {args.output_dir}")


if __name__ == "__main__":
    main()
