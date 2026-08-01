"""Project WriteMetrics CSV row payloads from domain OCEL objects/events.

Ignores ``METRIC_*`` object types so the same projector works before and after
metric places are removed. Pair OCEL + WriteMetrics goldens from the same seed::

    python run_sim_ocel.py --seed 0
    # keep simulate/metric/metric_*_1.csv from WriteMetrics
    python sim_ocel_metrics.py --ocel simulate/ocel/week1.jsonocel
    # projected CSVs land in simulate/ocel/ (not simulate/metric/)
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from swmdcvrptw.sim_user import (
    client_cap_full,
    client_cap_overflow,
    update_client_states,
    vehicle_cap_max,
)

# Activity → vehicle_state ``event`` (mtdvrptw action append sites).
VEHICLE_STATE_EVENT_BY_ACTIVITY = {
    "execute_route.Serve": "finished_drive",
    "execute_route.Park": "finished_drive",
    "execute_route.Unload": "finished_drive",
    "execute_route.Drive": "finished_wait",
    "execute_route.WaitAtClient": "serve",
    "execute_route.WaitAtUnload": "unload",
    "execute_route.WaitAtDepot": "depot",
}


class OcelProjectError(ValueError):
    """Raised when OCEL domain reconstruction cannot produce a metric row."""


def parse_token_id(oid: Any) -> Any:
    """Parse an OCEL object id that is a Python ``repr`` of a dict/list/token.

    Bare identifiers (e.g. client id ``c3``) are returned as strings.
    """
    if not isinstance(oid, str):
        return oid
    text = oid.strip()
    try:
        return ast.literal_eval(text)
    except (SyntaxError, ValueError) as exc:
        if text.isidentifier():
            return text
        raise OcelProjectError(f"malformed OCEL object id: {text[:120]!r}") from exc


def _is_metric_type(obj_type: Any) -> bool:
    return str(obj_type).startswith("METRIC")


@dataclass
class OcelIndex:
    """Event/object index over a pm4py OCEL2 log (domain objects only)."""

    events: Any  # pandas DataFrame
    relations: Any
    _eid_order: List[str]

    @classmethod
    def from_path(cls, path: Path | str) -> "OcelIndex":
        try:
            import pm4py
        except ImportError as exc:  # pragma: no cover - env
            raise ImportError(
                "metric.ocel_project requires pm4py (pm4py.read_ocel2)"
            ) from exc
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"OCEL file not found: {path}")
        ocel = pm4py.read_ocel2(str(path))
        return cls.from_ocel(ocel)

    @classmethod
    def from_ocel(cls, ocel: Any) -> "OcelIndex":
        events = ocel.events.copy()
        events["_eid_n"] = (
            events["ocel:eid"].astype(str).str.replace("e_", "", regex=False).astype(int)
        )
        events = events.sort_values("_eid_n", kind="mergesort")
        return cls(
            events=events,
            relations=ocel.relations,
            _eid_order=list(events["ocel:eid"].astype(str)),
        )

    def objects_for_event(self, eid: str, obj_type: Optional[str] = None) -> List[Any]:
        rel = self.relations[self.relations["ocel:eid"] == eid]
        out: List[Any] = []
        for _, row in rel.iterrows():
            if _is_metric_type(row["ocel:type"]):
                continue
            if obj_type is not None and row["ocel:type"] != obj_type:
                continue
            out.append(parse_token_id(row["ocel:oid"]))
        return out

    def domain_objects_by_type(self, eid: str) -> Dict[str, List[Any]]:
        rel = self.relations[self.relations["ocel:eid"] == eid]
        out: Dict[str, List[Any]] = {}
        for _, row in rel.iterrows():
            otype = str(row["ocel:type"])
            if _is_metric_type(otype):
                continue
            out.setdefault(otype, []).append(parse_token_id(row["ocel:oid"]))
        return out

    def iter_events(
        self,
        activity: Optional[str] = None,
        *,
        period: Optional[int] = None,
    ) -> Iterator[Dict[str, Any]]:
        frame = self.events
        if period is not None:
            frame = self._period_frame(period)
        if activity is not None:
            frame = frame[frame["ocel:activity"] == activity]
        for _, row in frame.iterrows():
            sim_time = _event_sim_time(row)
            yield {
                "eid": str(row["ocel:eid"]),
                "activity": row["ocel:activity"],
                "timestamp": row["ocel:timestamp"],
                "n": int(row["_eid_n"]),
                "sim_time": sim_time,
            }

    def _write_metrics_eids(self) -> List[Tuple[int, str]]:
        rows = self.events[self.events["ocel:activity"] == "scheduler.WriteMetrics"]
        return [(int(r["_eid_n"]), str(r["ocel:eid"])) for _, r in rows.iterrows()]

    def _period_frame(self, period: int):
        if period < 1:
            raise OcelProjectError(f"period must be >= 1, got {period}")
        boundaries = self._write_metrics_eids()
        if not boundaries:
            # No WriteMetrics (post place-removal OCEL): entire log is one period.
            if period == 1:
                return self.events
            raise OcelProjectError(
                f"period {period} requested but OCEL has no scheduler.WriteMetrics"
            )
        if period > len(boundaries):
            raise OcelProjectError(
                f"period {period} not found; OCEL has {len(boundaries)} WriteMetrics"
            )
        end_n = boundaries[period - 1][0]
        start_n = boundaries[period - 2][0] if period > 1 else -1
        return self.events[
            (self.events["_eid_n"] > start_n) & (self.events["_eid_n"] < end_n)
        ]


def _event_sim_time(row: Any) -> int:
    """Integer CPN clock from standard ``ocel:timestamp`` (UTC seconds since epoch).

    ``simulate_cpn_to_ocel`` encodes ``marking.global_clock`` as the timestamp
    base (plus a sub-second tie-break). Flooring to whole seconds recovers that
    clock without a nonstandard event attribute.
    """
    try:
        has_ts = "ocel:timestamp" in row.index
    except AttributeError:
        has_ts = "ocel:timestamp" in row
    if not has_ts:
        raise OcelProjectError("OCEL event missing ocel:timestamp")
    val = row["ocel:timestamp"]
    try:
        import pandas as pd

        if pd.isna(val):
            raise OcelProjectError("OCEL event missing ocel:timestamp")
        ts = pd.Timestamp(val)
    except (TypeError, ValueError) as exc:
        raise OcelProjectError(
            f"OCEL event has unusable ocel:timestamp: {val!r}"
        ) from exc
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return int(ts.timestamp())


def _vehicle_from_route(vr: Any) -> Dict[str, Any]:
    if isinstance(vr, dict):
        return vr["_$1"]
    return vr[0]


def _locs_from_route(vr: Any) -> List[Any]:
    if isinstance(vr, dict):
        return vr["_$2"]
    return vr[1]


def _find_route(routes: Sequence[Dict[str, Any]], from_loc: str, to_loc: str) -> Dict[str, Any]:
    for r in routes:
        if r["from"] == from_loc and r["to"] == to_loc:
            return r
    raise OcelProjectError(f"no ROUTE from={from_loc!r} to={to_loc!r}")


def _drive_before_after(vehicle_routes: Sequence[Any]) -> Tuple[Any, Any]:
    by_id: Dict[str, List[Any]] = {}
    for vr in vehicle_routes:
        by_id.setdefault(_vehicle_from_route(vr)["id"], []).append(vr)
    if len(by_id) != 1:
        raise OcelProjectError(
            f"Drive event expected one vehicle's VEHICLE_ROUTE pair, got {list(by_id)}"
        )
    pair = next(iter(by_id.values()))
    if len(pair) != 2:
        raise OcelProjectError(
            f"Drive event expected 2 VEHICLE_ROUTE tokens, got {len(pair)}"
        )
    before, after = sorted(
        pair,
        key=lambda vr: (_vehicle_from_route(vr)["dist_trvl"], len(_locs_from_route(vr))),
    )
    if _vehicle_from_route(before)["dist_trvl"] == _vehicle_from_route(after)["dist_trvl"]:
        before, after = sorted(pair, key=lambda vr: -len(_locs_from_route(vr)))
    return before, after


def project_drive_routes(index: OcelIndex, *, period: int = 1) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.Drive", period=period):
        objs = index.domain_objects_by_type(ev["eid"])
        before, after = _drive_before_after(objs.get("VEHICLE_ROUTE", []))
        s_loc = _vehicle_from_route(before)["loc"]["id"]
        e_loc = _vehicle_from_route(after)["loc"]["id"]
        routes_lists = objs.get("ROUTES", [])
        if not routes_lists:
            raise OcelProjectError(f"Drive {ev['eid']}: missing ROUTES object")
        route = _find_route(routes_lists[0], s_loc, e_loc)
        t0 = ev["sim_time"]
        rows.append(
            {
                "v_id": _vehicle_from_route(before)["id"],
                "s_loc": s_loc,
                "e_loc": e_loc,
                "s_time": t0,
                "e_time": t0 + route["e_time"],
                "drive_time": route["e_time"],
                "drive_distance": route["e_dist"],
            }
        )
    return rows


def _vehicle_for_state_event(activity: str, objs: Dict[str, List[Any]]) -> Dict[str, Any]:
    vrs = objs.get("VEHICLE_ROUTE", [])
    if not vrs:
        raise OcelProjectError(f"{activity}: missing VEHICLE_ROUTE")
    if activity == "execute_route.Drive":
        before, _after = _drive_before_after(vrs)
        return _vehicle_from_route(before)
    if activity == "execute_route.Unload":
        # Before unload: remaining capacity is lower than vehicle_cap_max.
        return _vehicle_from_route(min(vrs, key=lambda vr: _vehicle_from_route(vr)["cap"]))
    return _vehicle_from_route(vrs[0])


def project_vehicle_states(index: OcelIndex, *, period: int = 1) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events(period=period):
        activity = ev["activity"]
        event_name = VEHICLE_STATE_EVENT_BY_ACTIVITY.get(activity)
        if event_name is None:
            continue
        objs = index.domain_objects_by_type(ev["eid"])
        vehicle = _vehicle_for_state_event(activity, objs)
        rows.append(
            {
                "v_id": vehicle["id"],
                "loc": vehicle["loc"]["id"],
                "event": event_name,
                "e_time": ev["sim_time"],
            }
        )
    return rows


def project_client_states(
    index: OcelIndex,
    *,
    period: int = 1,
    client_cap_full: int = client_cap_full,
    client_cap_overflow: int = client_cap_overflow,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("main.SetState", period=period):
        objs = index.domain_objects_by_type(ev["eid"])
        c_states = objs.get("CLIENT_STATE", [])
        c_lists = objs.get("CLIENT_STATES", [])
        if not c_states or not c_lists:
            raise OcelProjectError(f"SetState {ev['eid']}: need CLIENT_STATE and CLIENT_STATES")
        c_st = c_states[0]
        updated: Optional[Dict[str, Any]] = None
        for before in c_lists:
            _new, cand = update_client_states(c_st, before)
            # Prefer the before-list whose update matches another CLIENT_STATES snapshot.
            if len(c_lists) == 1:
                updated = cand
                break
            for other in c_lists:
                if other is before:
                    continue
                match = next((s for s in other if s["id"] == cand["id"]), None)
                if match is not None and match.get("cap") == cand["cap"]:
                    updated = cand
                    break
            if updated is not None:
                break
        if updated is None:
            _new, updated = update_client_states(c_st, c_lists[0])
        rows.append(
            {
                "c_id": updated["id"],
                "s_time": ev["sim_time"],
                "cap": updated["cap"],
                "full": updated["cap"] >= client_cap_full,
                "overflow": updated["cap"] >= client_cap_overflow,
            }
        )
    return rows


def project_client_served(index: OcelIndex, *, period: int = 1) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.SaveClientServed", period=period):
        objs = index.domain_objects_by_type(ev["eid"])
        served = objs.get("SERVED_CLIENT", [])
        if not served:
            raise OcelProjectError(f"SaveClientServed {ev['eid']}: missing SERVED_CLIENT")
        sc = served[0]
        rows.append(
            {
                "v_id": sc["v_id"],
                "c_id": sc["c_id"],
                "cap": sc["cap"],
                "overflow": sc["overflow"],
                "done": sc["done"],
                "s_time": ev["sim_time"],
            }
        )
    return rows


def project_vehicle_unloads(
    index: OcelIndex,
    *,
    period: int = 1,
    vehicle_cap_max: int = vehicle_cap_max,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.SaveVehicleUnload", period=period):
        objs = index.domain_objects_by_type(ev["eid"])
        vrs = objs.get("VEHICLE_ROUTE", [])
        if not vrs:
            raise OcelProjectError(f"SaveVehicleUnload {ev['eid']}: missing VEHICLE_ROUTE")
        vehicle = _vehicle_from_route(vrs[0])
        rows.append(
            {
                "v_id": vehicle["id"],
                "dist_trvl": vehicle["dist_trvl"],
                "u_time": ev["sim_time"],
                "cap": vehicle_cap_max - vehicle["cap"],
            }
        )
    return rows


def project_all_metrics(
    index: OcelIndex,
    *,
    period: int = 1,
    vehicle_cap_max: int = vehicle_cap_max,
    client_cap_full: int = client_cap_full,
    client_cap_overflow: int = client_cap_overflow,
) -> Dict[str, List[Dict[str, Any]]]:
    return {
        "drive_routes": project_drive_routes(index, period=period),
        "vehicle_unloads": project_vehicle_unloads(
            index, period=period, vehicle_cap_max=vehicle_cap_max
        ),
        "client_states": project_client_states(
            index,
            period=period,
            client_cap_full=client_cap_full,
            client_cap_overflow=client_cap_overflow,
        ),
        "vehicle_states": project_vehicle_states(index, period=period),
        "client_served": project_client_served(index, period=period),
    }


def write_projected_metrics(
    metrics: Dict[str, List[Dict[str, Any]]],
    out_dir: Path | str,
    *,
    period: int = 1,
) -> Dict[str, Path]:
    """Write the five CSV families via shared MetricBundle writers; return paths."""
    from metric.bundle import write_metric_bundle

    return write_metric_bundle(metrics, out_dir, day=period)
