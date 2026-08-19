"""Score wait / km / unserved for the Pechersk wait-vs-km ensemble."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from batch.defaults import SERVICE_SECONDS
from common.datatype import VehicleRoute

_HERE = Path(__file__).resolve().parent
_ID_RE = re.compile(r'id="([^"]+)"')

SKIP_YARDS = frozenset({"depot", "unload"})
UNSERVED_OUTCOMES = ("planner_ignored", "leftover", "occ_abandoned")
MIX_FIELDS = (
    "mix_served",
    "mix_inserted_without_serve",
    "mix_no_request",
    "mix_planner_ignored",
    "mix_leftover",
    "mix_occ_abandoned",
)
STRATUM_FIELDS = (
    "wait_a_s",
    "wait_b_s",
    "unserved_rate_a",
    "unserved_rate_b",
    "extras_n_a",
    "extras_n_b",
    "extras_served_a",
    "extras_served_b",
    "mix_plan_absorbed",
)
PANEL_FIELDS = (
    "n",
    "rep",
    "policy",
    "wait_s",
    "drive_distance_m",
    "unserved_rate",
    "extras_served",
    "extras_n",
    "f2_inserted",
    "f2_planner_ignored",
    "f2_leftover",
    "f2_occ_abandoned",
    *MIX_FIELDS,
    *STRATUM_FIELDS,
    "planned_km_m",
    "remainder_m",
)
NOTEBOOK_REQUIRED = {
    "n",
    "rep",
    "policy",
    "wait_s",
    "drive_distance_m",
    "unserved_rate",
    *MIX_FIELDS,
    *STRATUM_FIELDS,
    "planned_km_m",
    "remainder_m",
}
PANEL_REBUILD = (
    "  python experiments/simulate_kyiv_pechersk/run_ensemble.py --archive-only"
)
DELTA_INT_FIELDS = ("wait_s", "wait_a_s", "wait_b_s", "drive_distance_m")
DELTA_FLOAT_FIELDS = ("unserved_rate", "unserved_rate_a", "unserved_rate_b")


def _require_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"missing family CSV: {path}")
    return list(csv.DictReader(path.open(encoding="utf-8")))


def require_panel(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise SystemExit(f"missing panel.csv; rebuild:\n{PANEL_REBUILD}")
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    missing = NOTEBOOK_REQUIRED - set(fieldnames)
    if missing:
        raise SystemExit(
            f"stale panel.csv (missing {sorted(missing)}); rebuild with "
            "run_ensemble.py --archive-only"
        )
    return rows


def first_accepts(
    rows: list[dict[str, str]],
    tape_events: list[dict[str, str]],
) -> list[dict[str, str]]:
    """First sensor request for each extra at or after the fill (not exact tape time).

    Measure only emits ClientRequest on sensor ticks (0, 86400, …). A same-id
    1100 L fill does not create a request at ``time_s``.
    """
    return [row for row in _tape_accepts(rows, tape_events) if row is not None]


def _tape_accepts(
    rows: list[dict[str, str]],
    tape_events: list[dict[str, str]],
) -> list[dict[str, str] | None]:
    out: list[dict[str, str] | None] = []
    used: set[int] = set()
    for event in tape_events:
        client_id = event["id"]
        fill_at = int(event["time_s"])
        hit: dict[str, str] | None = None
        hit_i = -1
        hit_time = None
        for index, row in enumerate(rows):
            if index in used or row.get("client_id", "") != client_id:
                continue
            request_time = int(row.get("request_time") or 0)
            if request_time < fill_at:
                continue
            if hit_time is None or request_time < hit_time:
                hit, hit_i, hit_time = row, index, request_time
        if hit is not None:
            used.add(hit_i)
        out.append(hit)
    return out


def _sum_drive_distance(rows: list[dict[str, str]]) -> int:
    return sum(
        int(row["drive_distance"])
        for row in rows
        if str(row.get("drive_distance", "")).strip() != ""
    )


def _hop_walk_metres(batch_routes: Path, route_states: Path) -> int:
    ids = _ID_RE.findall(batch_routes.read_text(encoding="utf-8"))
    stops = ids[1:]
    lookup: dict[tuple[str, str], int] = {}
    for row in csv.DictReader(route_states.open(encoding="utf-8")):
        lookup[(row["from"], row["to"])] = int(row["distance_m"])
    total = 0
    missing: list[str] = []
    for start, end in zip(stops, stops[1:]):
        if start == end:
            continue
        dist = lookup.get((start, end))
        if dist is None:
            missing.append(f"{start}->{end}")
            continue
        total += dist
    if missing:
        raise FileNotFoundError(
            f"planned-week hop lookup missing {len(missing)} edge(s): {missing[0]}"
        )
    return total


def planned_week_metres(
    batch_metric: Path | None = None,
    *,
    batch_routes: Path | None = None,
    route_states: Path | None = None,
) -> int:
    """Shared planned-week metres from the archived batch metric, else hop-walk."""
    metric = batch_metric if batch_metric is not None else _HERE / "metric" / "metric_drive_routes.csv"
    if metric.is_file():
        return _sum_drive_distance(_require_csv(metric))
    routes = batch_routes if batch_routes is not None else _HERE / "model" / "result_batch_routes.txt"
    states = route_states if route_states is not None else _HERE / "route_states.csv"
    if routes.is_file() and states.is_file():
        return _hop_walk_metres(routes, states)
    raise FileNotFoundError(
        f"planned-week km: missing batch metric {metric} and hop-walk sources"
    )


def load_planned_leave_ats(batch_routes: Path | None = None) -> dict[str, tuple[int, ...]]:
    """Client-stop leave_at times from the merged batch tour (depot/unload omitted)."""
    path = batch_routes if batch_routes is not None else _HERE / "model" / "result_batch_routes.txt"
    line = path.read_text(encoding="utf-8").splitlines()[0]
    route = VehicleRoute.from_cpn_ms(line)
    by_id: dict[str, list[int]] = {}
    for loc in (route.loc(), *route.future_locs()):
        if loc.id in SKIP_YARDS:
            continue
        by_id.setdefault(loc.id, []).append(int(loc.leave_at))
    return {key: tuple(sorted(times)) for key, times in by_id.items()}


def next_planned_leave_at(
    client_id: str,
    fill_at: int,
    planned_leave_ats: dict[str, tuple[int, ...]],
) -> int | None:
    if client_id in SKIP_YARDS:
        return None
    for leave_at in planned_leave_ats.get(client_id, ()):
        if leave_at > fill_at:
            return leave_at
    return None


def extra_stratum(
    client_id: str,
    fill_at: int,
    planned_leave_ats: dict[str, tuple[int, ...]],
) -> str:
    return "a" if next_planned_leave_at(client_id, fill_at, planned_leave_ats) is not None else "b"


def is_plan_absorbed(
    *,
    stratum: str,
    served_time: int | None,
    next_leave: int | None,
    service_s: int = SERVICE_SECONDS,
) -> bool:
    if stratum != "a" or served_time is None or next_leave is None:
        return False
    return next_leave - service_s <= served_time <= next_leave


def extra_waits(
    served: list[dict[str, str]],
    accepts: list[dict[str, str]],
) -> list[int]:
    """Wait from the first post-fill inserted request until the first later Serve."""
    remaining = [
        (index, int(row["served_time"]))
        for index, row in enumerate(served)
        if str(row.get("served_time", "")).strip() != ""
    ]
    remaining.sort(key=lambda item: item[1])
    waits: list[int] = []
    claimed: set[int] = set()
    for row in accepts:
        if row.get("outcome", "") != "inserted":
            continue
        client_id = row.get("client_id", "")
        request_time = int(row.get("request_time") or 0)
        hit = next(
            (
                (index, served_time)
                for index, served_time in remaining
                if index not in claimed
                and served[index].get("client_id") == client_id
                and served_time >= request_time
            ),
            None,
        )
        if hit is None:
            continue
        index, served_time = hit
        claimed.add(index)
        waits.append(served_time - request_time)
    return waits


def _mean_wait(waits: list[int]) -> int | str:
    if not waits:
        return ""
    return int(round(sum(waits) / len(waits)))


def extra_records(
    served: list[dict[str, str]],
    dynamic: list[dict[str, str]],
    tape_events: list[dict[str, str]],
    planned_leave_ats: dict[str, tuple[int, ...]],
    *,
    service_s: int = SERVICE_SECONDS,
) -> list[dict]:
    remaining = [
        (index, int(row["served_time"]))
        for index, row in enumerate(served)
        if str(row.get("served_time", "")).strip() != ""
    ]
    remaining.sort(key=lambda item: item[1])
    claimed: set[int] = set()
    records: list[dict] = []
    for event, accept in zip(tape_events, _tape_accepts(dynamic, tape_events), strict=True):
        fill_at = int(event["time_s"])
        client_id = event["id"]
        next_leave = next_planned_leave_at(client_id, fill_at, planned_leave_ats)
        stratum = "a" if next_leave is not None else "b"
        wait: int | None = None
        served_time: int | None = None
        if accept is None:
            mix = "no_request"
        else:
            outcome = accept.get("outcome", "")
            if outcome != "inserted":
                mix = outcome if outcome in UNSERVED_OUTCOMES else outcome
            else:
                request_time = int(accept.get("request_time") or 0)
                hit = next(
                    (
                        (index, time)
                        for index, time in remaining
                        if index not in claimed
                        and served[index].get("client_id") == client_id
                        and time >= request_time
                    ),
                    None,
                )
                if hit is None:
                    mix = "inserted_without_serve"
                else:
                    index, served_time = hit
                    claimed.add(index)
                    wait = served_time - request_time
                    mix = "served"
        records.append(
            {
                "stratum": stratum,
                "wait": wait,
                "mix": mix,
                "plan_absorbed": is_plan_absorbed(
                    stratum=stratum,
                    served_time=served_time,
                    next_leave=next_leave,
                    service_s=service_s,
                ),
            }
        )
    return records


def cell_metrics(
    metric_dir: Path,
    *,
    tape_events: list[dict[str, str]],
    planned_km_m: int | None = None,
    planned_leave_ats: dict[str, tuple[int, ...]] | None = None,
    service_s: int = SERVICE_SECONDS,
) -> dict[str, float | int | str]:
    served = _require_csv(metric_dir / "metric_client_served.csv")
    dynamic = _require_csv(metric_dir / "metric_dynamic_requests.csv")
    n = len(tape_events)
    if planned_leave_ats is None:
        planned_leave_ats = load_planned_leave_ats()
    records = extra_records(
        served, dynamic, tape_events, planned_leave_ats, service_s=service_s
    )
    accepts = first_accepts(dynamic, tape_events)
    waits = extra_waits(served, accepts)
    extras_served = len(waits)
    unserved = n - extras_served
    drives = _require_csv(metric_dir / "metric_drive_routes.csv")
    drive_m = _sum_drive_distance(drives)
    counts = {name: 0 for name in ("inserted",) + UNSERVED_OUTCOMES}
    for row in accepts:
        outcome = row.get("outcome", "")
        if outcome in counts:
            counts[outcome] += 1
    if planned_km_m is None:
        planned_km_m = planned_week_metres()
    named = (
        counts["inserted"]
        + counts["planner_ignored"]
        + counts["leftover"]
        + counts["occ_abandoned"]
    )
    waits_a = [int(rec["wait"]) for rec in records if rec["stratum"] == "a" and rec["wait"] is not None]
    waits_b = [int(rec["wait"]) for rec in records if rec["stratum"] == "b" and rec["wait"] is not None]
    n_a = sum(1 for rec in records if rec["stratum"] == "a")
    n_b = sum(1 for rec in records if rec["stratum"] == "b")
    served_a = len(waits_a)
    served_b = len(waits_b)
    return {
        "wait_s": _mean_wait(waits),
        "drive_distance_m": drive_m,
        "unserved_rate": (unserved / n) if n else 1.0,
        "extras_served": extras_served,
        "extras_n": n,
        "f2_inserted": counts["inserted"],
        "f2_planner_ignored": counts["planner_ignored"],
        "f2_leftover": counts["leftover"],
        "f2_occ_abandoned": counts["occ_abandoned"],
        "mix_served": extras_served,
        "mix_inserted_without_serve": counts["inserted"] - extras_served,
        "mix_no_request": n - named,
        "mix_planner_ignored": counts["planner_ignored"],
        "mix_leftover": counts["leftover"],
        "mix_occ_abandoned": counts["occ_abandoned"],
        "wait_a_s": _mean_wait(waits_a),
        "wait_b_s": _mean_wait(waits_b),
        "unserved_rate_a": (1 - served_a / n_a) if n_a else "",
        "unserved_rate_b": (1 - served_b / n_b) if n_b else "",
        "extras_n_a": n_a,
        "extras_n_b": n_b,
        "extras_served_a": served_a,
        "extras_served_b": served_b,
        "mix_plan_absorbed": sum(1 for rec in records if rec["plan_absorbed"]),
        "planned_km_m": planned_km_m,
        "remainder_m": drive_m - planned_km_m,
    }


def _missing_number(value: object) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    return text == "" or text.lower() == "nan"


def summarize(cells: list[dict]) -> list[dict]:
    groups: dict[tuple[int, str], list[dict]] = {}
    for row in cells:
        groups.setdefault((int(row["n"]), str(row["policy"])), []).append(row)
    out = []
    for (n, policy), rows in sorted(groups.items()):
        wait_missing = any(_missing_number(row.get("wait_s")) for row in rows)
        waits = [int(float(row["wait_s"])) for row in rows if not _missing_number(row.get("wait_s"))]

        def _avg(field: str) -> float:
            return sum(float(row[field]) for row in rows) / len(rows)

        def _blank_mean(field: str, *, as_int: bool) -> float | int | str:
            missing = any(_missing_number(row.get(field)) for row in rows)
            vals = [
                float(row[field])
                for row in rows
                if not _missing_number(row.get(field))
            ]
            if missing or not vals:
                return ""
            mean = sum(vals) / len(vals)
            return int(round(mean)) if as_int else mean

        planned_vals = [
            int(float(row["planned_km_m"]))
            for row in rows
            if not _missing_number(row.get("planned_km_m"))
        ]
        remainder_vals = [
            int(float(row["remainder_m"]))
            for row in rows
            if not _missing_number(row.get("remainder_m"))
        ]
        mix = {}
        for field in MIX_FIELDS:
            if all(not _missing_number(row.get(field)) for row in rows):
                mix[field] = _avg(field)
            else:
                mix[field] = 0
        mix_plan = (
            _avg("mix_plan_absorbed")
            if all(not _missing_number(row.get("mix_plan_absorbed")) for row in rows)
            else 0
        )
        out.append(
            {
                "n": n,
                "rep": "mean",
                "policy": policy,
                "wait_s": ""
                if wait_missing or not waits
                else int(round(sum(waits) / len(waits))),
                "drive_distance_m": int(
                    round(sum(int(row["drive_distance_m"]) for row in rows) / len(rows))
                ),
                "unserved_rate": sum(float(row["unserved_rate"]) for row in rows) / len(rows),
                "extras_served": sum(int(row["extras_served"]) for row in rows) / len(rows),
                "extras_n": int(rows[0]["extras_n"]) if rows else 0,
                **mix,
                "wait_a_s": _blank_mean("wait_a_s", as_int=True),
                "wait_b_s": _blank_mean("wait_b_s", as_int=True),
                "unserved_rate_a": _blank_mean("unserved_rate_a", as_int=False),
                "unserved_rate_b": _blank_mean("unserved_rate_b", as_int=False),
                "extras_n_a": _avg("extras_n_a")
                if all(not _missing_number(row.get("extras_n_a")) for row in rows)
                else "",
                "extras_n_b": _avg("extras_n_b")
                if all(not _missing_number(row.get("extras_n_b")) for row in rows)
                else "",
                "extras_served_a": _avg("extras_served_a")
                if all(not _missing_number(row.get("extras_served_a")) for row in rows)
                else "",
                "extras_served_b": _avg("extras_served_b")
                if all(not _missing_number(row.get("extras_served_b")) for row in rows)
                else "",
                "mix_plan_absorbed": mix_plan,
                "planned_km_m": planned_vals[0] if planned_vals else "",
                "remainder_m": int(round(sum(remainder_vals) / len(remainder_vals)))
                if remainder_vals
                else "",
            }
        )
    return out


def paired_deltas(cells: list[dict], include_mean: bool = False) -> list[dict]:
    by_key: dict[tuple[int, int], dict[str, dict]] = {}
    for row in cells:
        by_key.setdefault((int(row["n"]), int(row["rep"])), {})[str(row["policy"])] = row
    deltas = []
    for (n, rep), policies in sorted(by_key.items()):
        cheap = policies.get("cheapest_detour")
        nxt = policies.get("next_stop")
        if cheap is None:
            raise ValueError(f"missing cheapest_detour for n={n} rep={rep}")
        if nxt is None:
            raise ValueError(f"missing next_stop for n={n} rep={rep}")

        def _sub(field: str) -> float | int | str:
            left, right = nxt.get(field, ""), cheap.get(field, "")
            if _missing_number(left) or _missing_number(right):
                return ""
            if field in DELTA_FLOAT_FIELDS:
                return float(left) - float(right)
            return int(float(left)) - int(float(right))

        deltas.append(
            {
                "n": n,
                "rep": rep,
                "policy": "next_stop_minus_cheapest_detour",
                **{field: _sub(field) for field in (*DELTA_INT_FIELDS, *DELTA_FLOAT_FIELDS)},
            }
        )
    if include_mean and deltas:
        by_n: dict[int, list[dict]] = {}
        for row in deltas:
            by_n.setdefault(int(row["n"]), []).append(row)
        for n, group in sorted(by_n.items()):
            waits = [int(float(row["wait_s"])) for row in group if not _missing_number(row["wait_s"])]
            kms = [
                int(float(row["drive_distance_m"]))
                for row in group
                if not _missing_number(row["drive_distance_m"])
            ]
            uns = [float(row["unserved_rate"]) for row in group]
            wait_missing = any(_missing_number(row["wait_s"]) for row in group)
            mean_row = {
                "n": n,
                "rep": "mean",
                "policy": "next_stop_minus_cheapest_detour",
                "wait_s": ""
                if wait_missing or not waits
                else int(round(sum(waits) / len(waits))),
                "drive_distance_m": int(round(sum(kms) / len(kms))) if kms else "",
                "unserved_rate": sum(uns) / len(uns) if uns else "",
            }
            for field in ("wait_a_s", "wait_b_s"):
                missing = any(_missing_number(row.get(field)) for row in group)
                vals = [
                    int(float(row[field]))
                    for row in group
                    if not _missing_number(row.get(field))
                ]
                mean_row[field] = (
                    "" if missing or not vals else int(round(sum(vals) / len(vals)))
                )
            for field in ("unserved_rate_a", "unserved_rate_b"):
                missing = any(_missing_number(row.get(field)) for row in group)
                vals = [
                    float(row[field])
                    for row in group
                    if not _missing_number(row.get(field))
                ]
                mean_row[field] = "" if missing or not vals else sum(vals) / len(vals)
            deltas.append(mean_row)
    return deltas


def write_panel(rows: list[dict], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(PANEL_FIELDS),
            extrasaction="ignore",
            restval="",
        )
        writer.writeheader()
        writer.writerows(rows)


