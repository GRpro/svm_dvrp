"""Project metric family rows from domain OCEL objects/events, and export CSVs.

Ignores ``METRIC_*`` object types so the same projector works before and after
metric collector places are removed. ``project_all_metrics`` returns an in-memory
dict of family row lists. ``python -m metric.ocel_project`` writes the matching
family CSVs under a run root's ``metric/`` directory.
"""

from __future__ import annotations

import argparse
import ast
import csv
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from swmdcvrptw.mtdvrptw import (
    DEFAULT_CLIENT_CAP_FULL,
    DEFAULT_CLIENT_CAP_OVERFLOW,
    DEFAULT_VEHICLE_CAP_MAX,
)
from swmdcvrptw.sim_user import update_client_states
from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]

# Family → on-disk filename under ``<root>/metric/``.
FAMILY_CSV_FILES: Dict[str, str] = {
    "drive_routes": "metric_drive_routes.csv",
    "vehicle_unloads": "metric_vehicle_unloads.csv",
    "client_states": "metric_client_states.csv",
    "vehicle_states": "metric_vehicle_states.csv",
    "client_served": "metric_client_served.csv",
    "dynamic_requests": "metric_dynamic_requests.csv",
}

_FAMILY_ORDER = tuple(FAMILY_CSV_FILES.keys())

# Ordered (csv_column, row_key) pairs — matches analysis-script headers.
FAMILY_CSV_COLUMNS: Dict[str, List[Tuple[str, str]]] = {
    "drive_routes": [
        ("vehicle_id", "v_id"),
        ("start_loc", "s_loc"),
        ("end_loc", "e_loc"),
        ("start_time", "s_time"),
        ("end_time", "e_time"),
        ("drive_time", "drive_time"),
        ("drive_distance", "drive_distance"),
    ],
    "vehicle_unloads": [
        ("vehicle_id", "v_id"),
        ("dist_traveled", "dist_trvl"),
        ("unload_time", "u_time"),
        ("capacity", "cap"),
    ],
    "client_states": [
        ("client_id", "c_id"),
        ("start_time", "s_time"),
        ("capacity", "cap"),
        ("full", "full"),
        ("overflow", "overflow"),
    ],
    "vehicle_states": [
        ("vehicle_id", "v_id"),
        ("location", "loc"),
        ("event", "event"),
        ("time", "e_time"),
    ],
    "client_served": [
        ("vehicle_id", "v_id"),
        ("client_id", "c_id"),
        ("cap", "cap"),
        ("overflow", "overflow"),
        ("done", "done"),
        ("served_time", "s_time"),
    ],
    "dynamic_requests": [
        ("client_id", "c_id"),
        ("request_time", "r_time"),
        ("overflow", "overflow"),
        ("outcome", "outcome"),
        ("attempts", "attempts"),
        ("accept_time", "accept_time"),
        ("outcome_time", "outcome_time"),
        ("latency", "latency"),
        ("fail_reason", "fail_reason"),
        ("freeze_seconds", "freeze_seconds"),
    ],
}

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
        if text.isidentifier() or not text[:1] in "{[(":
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
    ) -> Iterator[Dict[str, Any]]:
        frame = self._run_frame()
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

    def _horizon_complete_eids(self) -> List[Tuple[int, str]]:
        rows = self.events[self.events["ocel:activity"] == "scheduler.CompleteHorizon"]
        return [(int(r["_eid_n"]), str(r["ocel:eid"])) for _, r in rows.iterrows()]

    def _run_frame(self):
        """Events before the first CompleteHorizon, or the full log if none."""
        boundaries = self._horizon_complete_eids()
        if not boundaries:
            return self.events
        end_n = boundaries[0][0]
        return self.events[self.events["_eid_n"] < end_n]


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


def load_route_lookup(path: Path | str) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Map (from, to) → {from, to, e_dist, e_time} from ``route_states.csv``."""
    lookup: Dict[Tuple[str, str], Dict[str, Any]] = {}
    with Path(path).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            lookup[(row["from"], row["to"])] = {
                "from": row["from"],
                "to": row["to"],
                "e_dist": int(row["distance_m"]),
                "e_time": int(row["duration_traffic_s"]),
            }
    return lookup


def _route_for_drive(
    s_loc: str,
    e_loc: str,
    routes_lists: Sequence[Any],
    route_lookup: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]],
    eid: str,
) -> Mapping[str, Any]:
    if routes_lists:
        return _find_route(routes_lists[0], s_loc, e_loc)
    if route_lookup is not None:
        hit = route_lookup.get((s_loc, e_loc))
        if hit is None:
            raise OcelProjectError(f"no ROUTE from={s_loc!r} to={e_loc!r}")
        return hit
    raise OcelProjectError(f"Drive {eid}: missing ROUTES object")


def _vehicle_route_tokens(objs: Mapping[str, List[Any]]) -> List[Any]:
    """Drive before/after from VEHICLE_ROUTE, or CurrentRoutes snapshots.

    The first Drive after a dynamic insert can still hold the pre-insert
    100+ stop token on Waiting. A size cap used to drop that oid; CurrentRoutes
    (VEHICLE_ROUTES) still has both snapshots.
    """
    tokens = list(objs.get("VEHICLE_ROUTE") or [])
    if len(tokens) >= 2:
        return tokens
    extra: List[Any] = []
    for item in objs.get("VEHICLE_ROUTES") or []:
        if isinstance(item, list):
            extra.extend(item)
        else:
            extra.append(item)
    if len(extra) >= 2:
        return extra
    merged = list(tokens)
    for tok in extra:
        if tok not in merged:
            merged.append(tok)
    return merged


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


def project_drive_routes(
    index: OcelIndex,
    route_lookup: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.Drive"):
        objs = index.domain_objects_by_type(ev["eid"])
        before, after = _drive_before_after(_vehicle_route_tokens(objs))
        s_loc = _vehicle_from_route(before)["loc"]["id"]
        e_loc = _vehicle_from_route(after)["loc"]["id"]
        route = _route_for_drive(
            s_loc, e_loc, objs.get("ROUTES", []), route_lookup, ev["eid"]
        )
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
    vrs = _vehicle_route_tokens(objs)
    if not vrs:
        raise OcelProjectError(f"{activity}: missing VEHICLE_ROUTE")
    if activity == "execute_route.Drive":
        before, _after = _drive_before_after(vrs)
        return _vehicle_from_route(before)
    if activity == "execute_route.Unload":
        # Before unload: remaining capacity is lower than vehicle_cap_max.
        return _vehicle_from_route(min(vrs, key=lambda vr: _vehicle_from_route(vr)["cap"]))
    return _vehicle_from_route(vrs[0])


def project_vehicle_states(index: OcelIndex) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events():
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
    client_cap_full: int = DEFAULT_CLIENT_CAP_FULL,
    client_cap_overflow: int = DEFAULT_CLIENT_CAP_OVERFLOW,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("main.SetState"):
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


def project_client_served(index: OcelIndex) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.Serve"):
        objs = index.domain_objects_by_type(ev["eid"])
        served = objs.get("SERVED_CLIENT", [])
        if not served:
            raise OcelProjectError(f"Serve {ev['eid']}: missing SERVED_CLIENT")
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
    vehicle_cap_max: int = DEFAULT_VEHICLE_CAP_MAX,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for ev in index.iter_events("execute_route.Unload"):
        objs = index.domain_objects_by_type(ev["eid"])
        vrs = objs.get("VEHICLE_ROUTE", [])
        if not vrs:
            raise OcelProjectError(f"Unload {ev['eid']}: missing VEHICLE_ROUTE")
        # Before unload: remaining capacity is lower than after refill.
        vehicle = _vehicle_from_route(
            min(vrs, key=lambda vr: _vehicle_from_route(vr)["cap"])
        )
        rows.append(
            {
                "v_id": vehicle["id"],
                "dist_trvl": vehicle["dist_trvl"],
                "u_time": ev["sim_time"],
                "cap": vehicle_cap_max - vehicle["cap"],
            }
        )
    return rows


def _dcr_parts(tok: Any) -> Tuple[str, int, bool, int]:
    """Unpack DYNAMIC_CLIENT_REQUEST product → (c_id, r_time, overflow, attempt)."""
    if isinstance(tok, dict) and "_$1" in tok:
        cr, attempt = tok["_$1"], tok["_$2"]
    else:
        cr, attempt = tok[0], tok[1]
    return str(cr["c_id"]), int(cr["r_time"]), bool(cr.get("overflow", False)), int(attempt)


def _cr_parts(tok: Any) -> Tuple[str, int, bool]:
    """Unpack CLIENT_REQUEST record → (c_id, r_time, overflow)."""
    return str(tok["c_id"]), int(tok["r_time"]), bool(tok.get("overflow", False))


def _apply_reject_parts(tok: Any) -> Tuple[str, int, bool, int, str]:
    return (
        str(tok["c_id"]),
        int(tok["r_time"]),
        bool(tok.get("overflow", False)),
        int(tok["attempt"]),
        str(tok.get("reason") or ""),
    )


def project_dynamic_requests(index: OcelIndex) -> List[Dict[str, Any]]:
    """One row per Accept'ed dynamic request with terminal/leftover outcome."""
    by_key: Dict[Tuple[str, int], Dict[str, Any]] = {}

    for ev in index.iter_events("dynamic_algorithm.Accept"):
        objs = index.domain_objects_by_type(ev["eid"])
        for cr in objs.get("CLIENT_REQUEST", []):
            c_id, r_time, overflow = _cr_parts(cr)
            key = (c_id, r_time)
            by_key.setdefault(
                key,
                {
                    "c_id": c_id,
                    "r_time": r_time,
                    "overflow": overflow,
                    "outcome": "leftover",
                    "attempts": 1,
                    "accept_time": ev["sim_time"],
                    "outcome_time": "",
                    "latency": "",
                    "fail_reason": "",
                    "freeze_seconds": 0,
                },
            )

    # freeze_seconds: Handle fire → Apply fire elapsed (planning wait), not list mutex occupancy.
    pending_freeze: Dict[Tuple[str, int], int] = {}
    for ev in index.iter_events("dynamic_algorithm.DynamicRequestHandle"):
        objs = index.domain_objects_by_type(ev["eid"])
        rugs = objs.get("ROUTE_UPDATE_GROUP", [])
        dcrs = objs.get("DYNAMIC_CLIENT_REQUEST", [])
        if rugs:
            for dcr in dcrs:
                c_id, r_time, _ov, attempt = _dcr_parts(dcr)
                key = (c_id, r_time)
                if key in by_key:
                    by_key[key]["attempts"] = max(by_key[key]["attempts"], attempt)
                    pending_freeze[key] = ev["sim_time"]
        else:
            for dcr in dcrs:
                c_id, r_time, overflow, attempt = _dcr_parts(dcr)
                key = (c_id, r_time)
                row = by_key.setdefault(
                    key,
                    {
                        "c_id": c_id,
                        "r_time": r_time,
                        "overflow": overflow,
                        "outcome": "leftover",
                        "attempts": attempt,
                        "accept_time": "",
                        "outcome_time": "",
                        "latency": "",
                        "fail_reason": "",
                        "freeze_seconds": 0,
                    },
                )
                row["attempts"] = max(int(row["attempts"]), attempt)
                row["outcome"] = "planner_ignored"
                row["outcome_time"] = ev["sim_time"]
                if row["accept_time"] != "":
                    row["latency"] = int(ev["sim_time"]) - int(row["accept_time"])

    for ev in index.iter_events("dynamic_algorithm.ApplyRouteUpdate"):
        objs = index.domain_objects_by_type(ev["eid"])
        rejects = objs.get("APPLY_REJECT", [])
        reject_keys = set()
        for rej in rejects:
            c_id, r_time, overflow, attempt, reason = _apply_reject_parts(rej)
            key = (c_id, r_time)
            reject_keys.add(key)
            row = by_key.setdefault(
                key,
                {
                    "c_id": c_id,
                    "r_time": r_time,
                    "overflow": overflow,
                    "outcome": "leftover",
                    "attempts": attempt,
                    "accept_time": "",
                    "outcome_time": "",
                    "latency": "",
                    "fail_reason": "",
                    "freeze_seconds": 0,
                },
            )
            row["attempts"] = max(int(row["attempts"]), attempt)
            row["fail_reason"] = reason
            if key in pending_freeze:
                row["freeze_seconds"] = int(row["freeze_seconds"]) + (
                    int(ev["sim_time"]) - int(pending_freeze.pop(key))
                )
        # Apply OCEL links ROUTE_UPDATE_GROUP (related_requests nested), not bare DCRs.
        success_dcrs = list(objs.get("DYNAMIC_CLIENT_REQUEST", []))
        for rug in objs.get("ROUTE_UPDATE_GROUP", []):
            success_dcrs.extend(rug.get("related_requests") or [])
        for dcr in success_dcrs:
            c_id, r_time, overflow, attempt = _dcr_parts(dcr)
            key = (c_id, r_time)
            if key in reject_keys:
                continue
            row = by_key.setdefault(
                key,
                {
                    "c_id": c_id,
                    "r_time": r_time,
                    "overflow": overflow,
                    "outcome": "leftover",
                    "attempts": attempt,
                    "accept_time": "",
                    "outcome_time": "",
                    "latency": "",
                    "fail_reason": "",
                    "freeze_seconds": 0,
                },
            )
            if row["outcome"] == "leftover":
                row["outcome"] = "inserted"
                row["outcome_time"] = ev["sim_time"]
                row["attempts"] = max(int(row["attempts"]), attempt)
                if row["accept_time"] != "":
                    row["latency"] = int(ev["sim_time"]) - int(row["accept_time"])
                if key in pending_freeze:
                    row["freeze_seconds"] = int(row["freeze_seconds"]) + (
                        int(ev["sim_time"]) - int(pending_freeze.pop(key))
                    )

    for ev in index.iter_events("dynamic_algorithm.Skip"):
        objs = index.domain_objects_by_type(ev["eid"])
        for dcr in objs.get("DYNAMIC_CLIENT_REQUEST", []):
            c_id, r_time, overflow, attempt = _dcr_parts(dcr)
            key = (c_id, r_time)
            row = by_key.setdefault(
                key,
                {
                    "c_id": c_id,
                    "r_time": r_time,
                    "overflow": overflow,
                    "outcome": "leftover",
                    "attempts": attempt,
                    "accept_time": "",
                    "outcome_time": "",
                    "latency": "",
                    "fail_reason": "",
                    "freeze_seconds": 0,
                },
            )
            row["outcome"] = "occ_abandoned"
            row["outcome_time"] = ev["sim_time"]
            row["attempts"] = max(int(row["attempts"]), attempt)
            if row["accept_time"] != "":
                row["latency"] = int(ev["sim_time"]) - int(row["accept_time"])

    return sorted(
        by_key.values(),
        key=lambda r: (r["accept_time"] if r["accept_time"] != "" else 0, r["c_id"], r["r_time"]),
    )


def project_all_metrics(
    index: OcelIndex,
    *,
    vehicle_cap_max: int = DEFAULT_VEHICLE_CAP_MAX,
    client_cap_full: int = DEFAULT_CLIENT_CAP_FULL,
    client_cap_overflow: int = DEFAULT_CLIENT_CAP_OVERFLOW,
    route_lookup: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    return {
        "drive_routes": project_drive_routes(index, route_lookup=route_lookup),
        "vehicle_unloads": project_vehicle_unloads(
            index, vehicle_cap_max=vehicle_cap_max
        ),
        "client_states": project_client_states(
            index,
            client_cap_full=client_cap_full,
            client_cap_overflow=client_cap_overflow,
        ),
        "vehicle_states": project_vehicle_states(index),
        "client_served": project_client_served(index),
        "dynamic_requests": project_dynamic_requests(index),
    }


def _csv_cell(value: Any) -> Any:
    if isinstance(value, bool):
        return str(value)
    return value


def write_family_csvs(
    metrics: Mapping[str, Sequence[Mapping[str, Any]]],
    metric_dir: Path | str,
) -> Dict[str, Path]:
    """Write each projected family to its standard CSV under ``metric_dir``."""
    out_dir = Path(metric_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: Dict[str, Path] = {}
    for family in _FAMILY_ORDER:
        filename = FAMILY_CSV_FILES[family]
        columns = FAMILY_CSV_COLUMNS[family]
        path = out_dir / filename
        fieldnames = [csv_name for csv_name, _ in columns]
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in metrics.get(family, []):
                writer.writerow(
                    {
                        csv_name: _csv_cell(row[row_key])
                        for csv_name, row_key in columns
                    }
                )
        written[family] = path
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Project OCEL to MetricBundle family CSVs under --metric-dir"
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root (default: <repo>/simulate; blank → default)",
    )
    parser.add_argument(
        "--ocel",
        type=Path,
        default=None,
        help="OCEL path (default: <root>/metric/run.jsonocel)",
    )
    parser.add_argument(
        "--metric-dir",
        type=Path,
        default=None,
        help="Directory for family CSV outputs (default: <root>/metric)",
    )
    args = parser.parse_args(argv)

    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    ocel_path = Path(args.ocel) if args.ocel is not None else paths.ocel_path()
    metric_dir = Path(args.metric_dir) if args.metric_dir is not None else paths.metric_dir
    if not ocel_path.is_file():
        print(f"error: OCEL not found: {ocel_path}", file=sys.stderr)
        return 1

    from swmdcvrptw.run_config import load_build_config

    config = load_build_config(paths)
    route_csv = paths.root / "route_states.csv"
    route_lookup = load_route_lookup(route_csv) if route_csv.is_file() else None
    metrics = project_all_metrics(
        OcelIndex.from_path(ocel_path),
        vehicle_cap_max=config.vehicle_cap_max,
        client_cap_full=config.client_cap_full,
        client_cap_overflow=config.client_cap_overflow,
        route_lookup=route_lookup,
    )
    written = write_family_csvs(metrics, metric_dir)
    for name, rows in metrics.items():
        print(f"{name}: {len(rows)} rows → {written[name]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
