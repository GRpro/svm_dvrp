"""Clone the batch week and overlay extra fill events on existing СФ ids."""

from __future__ import annotations

import csv
import re
import shutil
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from experiments.simulate_kyiv_pechersk.derive_contracts import DAY_SECONDS
from experiments.simulate_kyiv_pechersk.write_route_states import (
    NIGHT_SPEED_M_S,
    haversine_m,
    write_cpn_partition,
    write_route_states_csv,
)
from input.client_states_partition import split_client_states
from input.route_states_partition import remove_files_by_prefix

_EDGE_RE = re.compile(r'from="([^"]+)",to="([^"]+)",e_dist=(\d+),e_time=(\d+)')
_ID_RE = re.compile(r'id="([^"]+)"')
_COPY_NAMES = (
    "vehicles.txt",
    "vehicle_contracts_sf.csv",
    "collection_windows.csv",
    "client_contracts_sf_night.csv",
)


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def require_baseline(baseline: Path) -> None:
    required = (
        baseline / "model" / "result_batch_routes.txt",
        baseline / "client_states.csv",
        baseline / "clients.txt",
        baseline / "locations.csv",
        baseline / "route_states_0.txt",
        baseline / "vehicles.txt",
    )
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise SystemExit(
            "Baseline run is incomplete. Generate it first:\n"
            "  python experiments/simulate_kyiv_pechersk/build_sf_run.py\n"
            "  python experiments/simulate_kyiv_pechersk/train_sf.py\n"
            f"Missing: {', '.join(str(path) for path in missing)}"
        )


def route_stop_ids(routes_path: Path) -> set[str]:
    return set(_ID_RE.findall(routes_path.read_text(encoding="utf-8")))


def _parse_slim_edges(path: Path) -> list[dict[str, str | int]]:
    rows: list[dict[str, str | int]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _EDGE_RE.search(line)
        if not match:
            continue
        rows.append(
            {
                "time_s": 0,
                "from": match.group(1),
                "to": match.group(2),
                "distance_m": int(match.group(3)),
                "duration_traffic_s": int(match.group(4)),
            }
        )
    return rows


def _edge(coords: dict[str, tuple[float, float]], a: str, b: str) -> dict[str, str | int]:
    if a == b:
        dist, dur = 0, 0
    else:
        lat1, lon1 = coords[a]
        lat2, lon2 = coords[b]
        dist = int(round(haversine_m(lat1, lon1, lat2, lon2)))
        dur = max(1, int(round(dist / NIGHT_SPEED_M_S)))
    return {
        "time_s": 0,
        "from": a,
        "to": b,
        "distance_m": dist,
        "duration_traffic_s": dur,
    }


def write_dynamic_map(
    baseline_slim: Path,
    locations: dict[str, tuple[float, float]],
    extra_ids: list[str],
    stop_ids: set[str],
    output_dir: Path,
) -> int:
    rows = _parse_slim_edges(baseline_slim)
    seen = {(str(row["from"]), str(row["to"])) for row in rows}
    attach = {"depot", "unload", *extra_ids, *stop_ids}
    extra_set = set(extra_ids)
    for a in attach:
        if a not in locations:
            continue
        for b in attach:
            if b not in locations or (a, b) in seen:
                continue
            if a in extra_set or b in extra_set:
                rows.append(_edge(locations, a, b))
                seen.add((a, b))
    write_route_states_csv(output_dir / "route_states.csv", rows)
    write_cpn_partition(output_dir / "route_states_0.txt", rows)
    (output_dir / "route_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
    return len(rows)


def materialize_extras(
    baseline: Path,
    output_dir: Path,
    events: list[dict[str, str]],
) -> dict[str, int]:
    require_baseline(baseline)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in _COPY_NAMES:
        src = baseline / name
        if src.is_file():
            _copy_file(src, output_dir / name)
    _copy_file(
        baseline / "model" / "result_batch_routes.txt",
        output_dir / "model" / "result_batch_routes.txt",
    )
    expected = baseline / "model" / "metric_vehicle_states_expected.csv"
    if expected.is_file():
        _copy_file(expected, output_dir / "model" / "metric_vehicle_states_expected.csv")
    _copy_file(baseline / "clients.txt", output_dir / "clients.txt")
    _copy_file(baseline / "vehicles.txt", output_dir / "vehicles.txt")

    locations = {
        row["name"]: (float(row["lat"]), float(row["lon"]))
        for row in csv.DictReader((baseline / "locations.csv").open(encoding="utf-8"))
    }
    loc_rows = list(csv.DictReader((baseline / "locations.csv").open(encoding="utf-8")))
    known = set(locations)
    extra_ids: list[str] = []
    for event in events:
        client_id = event["id"]
        extra_ids.append(client_id)
        if client_id in known:
            continue
        lat, lon = float(event["lat"]), float(event["lon"])
        locations[client_id] = (lat, lon)
        loc_rows.append({"name": client_id, "lat": f"{lat:.7f}", "lon": f"{lon:.7f}"})
        known.add(client_id)
        text = (output_dir / "clients.txt").read_text(encoding="utf-8")
        (output_dir / "clients.txt").write_text(
            text + f'1`"{client_id}"@0\n', encoding="utf-8"
        )

    with (output_dir / "locations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "lat", "lon"])
        writer.writeheader()
        writer.writerows(loc_rows)

    fill_rows = list(csv.DictReader((baseline / "client_states.csv").open(encoding="utf-8")))
    fill_rows.extend(
        {"id": event["id"], "cap": str(event["cap"]), "time_s": str(event["time_s"])}
        for event in events
    )
    with (output_dir / "client_states.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "cap", "time_s"])
        writer.writeheader()
        writer.writerows(fill_rows)

    with (output_dir / "new_client_events.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "lat", "lon", "cap", "time_s"])
        writer.writeheader()
        writer.writerows(events)

    hops = write_dynamic_map(
        baseline / "route_states_0.txt",
        locations,
        extra_ids,
        route_stop_ids(output_dir / "model" / "result_batch_routes.txt"),
        output_dir,
    )
    remove_files_by_prefix(str(output_dir), "client_states_")
    split_client_states(
        output_dir / "client_states.csv",
        output_dir=output_dir,
        output_prefix="client_states_",
        partition_seconds=DAY_SECONDS,
    )
    (output_dir / "metric").mkdir(exist_ok=True)
    return {"extras": len(events), "map_hops": hops, "fill_events": len(fill_rows)}
