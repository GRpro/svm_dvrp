"""Tests for OCEL → metric CSV projection (domain objects only)."""

from __future__ import annotations

import pytest

from metric.ocel_project import (
    OcelIndex,
    OcelProjectError,
    load_route_lookup,
    parse_token_id,
    project_drive_routes,
    project_vehicle_states,
)

# ---------------------------------------------------------------------------
# U1 — parse / index
# ---------------------------------------------------------------------------


def test_parse_token_id_route_and_vehicle_route():
    route = parse_token_id("{'from': 'depot', 'to': 'c1', 'e_dist': 10, 'e_time': 5}")
    assert route["from"] == "depot"
    assert route["e_time"] == 5

    vr = parse_token_id(
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 0, "
        "'loc': {'id': 'depot', 'leave_at': 0}}, '_$2': [], '_$3': 1}"
    )
    assert vr["_$1"]["id"] == "v1"
    assert vr["_$2"] == []


def test_parse_token_id_bare_identifier():
    assert parse_token_id("c3") == "c3"
    assert parse_token_id("вул. Басейна 17") == "вул. Басейна 17"


def test_parse_token_id_malformed_raises():
    with pytest.raises(OcelProjectError, match="malformed"):
        parse_token_id("{not: valid")


def test_objects_for_event_skips_metric_types_and_empty():
    class _FakeOcel:
        pass

    import pandas as pd

    ocel = _FakeOcel()
    ocel.events = pd.DataFrame(
        [
            {"ocel:eid": "e_1", "ocel:activity": "execute_route.Drive", "ocel:timestamp": 0},
        ]
    )
    ocel.relations = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": 0,
                "ocel:oid": "{'from': 'a', 'to': 'b', 'e_dist': 1, 'e_time': 2}",
                "ocel:type": "ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": 0,
                "ocel:oid": "[{'v_id': 'v1'}]",
                "ocel:type": "METRIC_DRIVE_ROUTE",
                "ocel:qualifier": "",
            },
        ]
    )
    index = OcelIndex.from_ocel(ocel)
    assert index.objects_for_event("e_1", "ROUTE") == [
        {"from": "a", "to": "b", "e_dist": 1, "e_time": 2}
    ]
    assert index.objects_for_event("e_1", "METRIC_DRIVE_ROUTE") == []
    assert index.objects_for_event("e_missing") == []
    domain = index.domain_objects_by_type("e_1")
    assert "METRIC_DRIVE_ROUTE" not in domain
    assert "ROUTE" in domain


# ---------------------------------------------------------------------------
# U2 — synthetic projectors
# ---------------------------------------------------------------------------


def _synthetic_drive_ocel():
    import pandas as pd

    before = (
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 0, "
        "'loc': {'id': 'depot', 'leave_at': 0}}, "
        "'_$2': [{'id': 'c1', 'leave_at': 10}], '_$3': 1}"
    )
    after = (
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 100, "
        "'loc': {'id': 'c1', 'leave_at': 10}}, "
        "'_$2': [], '_$3': 1}"
    )
    routes = "[{'from': 'depot', 'to': 'c1', 'e_dist': 100, 'e_time': 7}]"
    ts_drive = pd.Timestamp(1000, unit="s", tz="UTC") + pd.to_timedelta(1, unit="us")
    ts_wm = pd.Timestamp(2000, unit="s", tz="UTC") + pd.to_timedelta(2, unit="us")

    class _Fake:
        pass

    ocel = _Fake()
    ocel.events = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts_drive,
            },
            {
                "ocel:eid": "e_2",
                "ocel:activity": "scheduler.CompleteHorizon",
                "ocel:timestamp": ts_wm,
            },
        ]
    )
    ocel.relations = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts_drive,
                "ocel:oid": before,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts_drive,
                "ocel:oid": after,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts_drive,
                "ocel:oid": routes,
                "ocel:type": "ROUTES",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts_drive,
                "ocel:oid": "[]",
                "ocel:type": "METRIC_DRIVE_ROUTE",
                "ocel:qualifier": "",
            },
        ]
    )
    return ocel


def test_synthetic_drive_and_vehicle_state_rows():
    index = OcelIndex.from_ocel(_synthetic_drive_ocel())
    drives = project_drive_routes(index)
    assert drives == [
        {
            "v_id": "v1",
            "s_loc": "depot",
            "e_loc": "c1",
            "s_time": 1000,
            "e_time": 1007,
            "drive_time": 7,
            "drive_distance": 100,
        }
    ]
    vstates = project_vehicle_states(index)
    assert vstates == [
        {"v_id": "v1", "loc": "depot", "event": "finished_wait", "e_time": 1000}
    ]


def test_drive_routes_recovers_pair_from_current_routes():
    ocel = _synthetic_drive_ocel()
    before = (
        "{'_$1': {'id': 'v1', 'cap': 20000, 'dist_trvl': 0, "
        "'loc': {'id': 'depot', 'leave_at': 0}}, "
        "'_$2': [{'id': 'c1', 'leave_at': 10}], '_$3': 1}"
    )
    after = (
        "{'_$1': {'id': 'v1', 'cap': 20000, 'dist_trvl': 100, "
        "'loc': {'id': 'c1', 'leave_at': 10}}, "
        "'_$2': [], '_$3': 1}"
    )
    rel = ocel.relations
    rel = rel[rel["ocel:type"] != "VEHICLE_ROUTE"]
    extra = rel.iloc[0:0].copy()
    import pandas as pd

    ts = ocel.events.iloc[0]["ocel:timestamp"]
    extra = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": after,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": f"[{before}]",
                "ocel:type": "VEHICLE_ROUTES",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": f"[{after}]",
                "ocel:type": "VEHICLE_ROUTES",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": "[{'from': 'depot', 'to': 'c1', 'e_dist': 100, 'e_time': 7}]",
                "ocel:type": "ROUTES",
                "ocel:qualifier": "",
            },
        ]
    )
    ocel.relations = extra
    drives = project_drive_routes(OcelIndex.from_ocel(ocel))
    assert drives[0]["s_loc"] == "depot"
    assert drives[0]["e_loc"] == "c1"


def test_drive_routes_from_route_states_csv_when_ocel_omits_map(tmp_path):
    ocel = _synthetic_drive_ocel()
    ocel.relations = ocel.relations[ocel.relations["ocel:type"] != "ROUTES"]
    csv_path = tmp_path / "route_states.csv"
    csv_path.write_text(
        "time_s,from,to,distance_m,duration_traffic_s\n0,depot,c1,100,7\n",
        encoding="utf-8",
    )
    drives = project_drive_routes(
        OcelIndex.from_ocel(ocel), route_lookup=load_route_lookup(csv_path)
    )
    assert drives[0]["drive_distance"] == 100
    assert drives[0]["drive_time"] == 7


def _synthetic_serve_unload_ocel():
    import pandas as pd

    served = (
        "{'v_id': 'v1', 'c_id': 'c3', 'cap': 50, 'overflow': False, 'done': True}"
    )
    before_unload = (
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 1000, "
        "'loc': {'id': 'unload', 'leave_at': 100}}, "
        "'_$2': [{'id': 'depot', 'leave_at': 200}], '_$3': 1}"
    )
    after_unload = (
        "{'_$1': {'id': 'v1', 'cap': 20000, 'dist_trvl': 1000, "
        "'loc': {'id': 'unload', 'leave_at': 100}}, "
        "'_$2': [{'id': 'depot', 'leave_at': 200}], '_$3': 1}"
    )
    ts_serve = pd.Timestamp(500, unit="s", tz="UTC") + pd.to_timedelta(1, unit="us")
    ts_unload = pd.Timestamp(900, unit="s", tz="UTC") + pd.to_timedelta(2, unit="us")

    class _Fake:
        pass

    ocel = _Fake()
    ocel.events = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Serve",
                "ocel:timestamp": ts_serve,
            },
            {
                "ocel:eid": "e_2",
                "ocel:activity": "execute_route.Unload",
                "ocel:timestamp": ts_unload,
            },
        ]
    )
    ocel.relations = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Serve",
                "ocel:timestamp": ts_serve,
                "ocel:oid": served,
                "ocel:type": "SERVED_CLIENT",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_2",
                "ocel:activity": "execute_route.Unload",
                "ocel:timestamp": ts_unload,
                "ocel:oid": before_unload,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_2",
                "ocel:activity": "execute_route.Unload",
                "ocel:timestamp": ts_unload,
                "ocel:oid": after_unload,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
        ]
    )
    return ocel


def test_synthetic_serve_and_unload_rows():
    from metric.ocel_project import project_client_served, project_vehicle_unloads

    index = OcelIndex.from_ocel(_synthetic_serve_unload_ocel())
    assert project_client_served(index) == [
        {
            "v_id": "v1",
            "c_id": "c3",
            "cap": 50,
            "overflow": False,
            "done": True,
            "s_time": 500,
        }
    ]
    assert project_vehicle_unloads(index) == [
        {
            "v_id": "v1",
            "dist_trvl": 1000,
            "u_time": 900,
            "cap": 20000,
        }
    ]


def test_missing_timestamp_raises():
    import pandas as pd

    class _Fake:
        pass

    ocel = _Fake()
    ocel.events = pd.DataFrame(
        [
            {"ocel:eid": "e_1", "ocel:activity": "execute_route.Drive"},
            {"ocel:eid": "e_2", "ocel:activity": "scheduler.CompleteHorizon"},
        ]
    )
    ocel.relations = pd.DataFrame([])
    index = OcelIndex.from_ocel(ocel)
    with pytest.raises(OcelProjectError, match="ocel:timestamp"):
        list(index.iter_events())


def test_drive_without_matching_route_raises():
    import pandas as pd

    class _Fake:
        pass

    before = (
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 0, "
        "'loc': {'id': 'depot', 'leave_at': 0}}, '_$2': [{'id': 'c9', 'leave_at': 1}], '_$3': 1}"
    )
    after = (
        "{'_$1': {'id': 'v1', 'cap': 0, 'dist_trvl': 1, "
        "'loc': {'id': 'c9', 'leave_at': 1}}, '_$2': [], '_$3': 1}"
    )
    ts = pd.Timestamp(0, unit="s", tz="UTC")
    ocel = _Fake()
    ocel.events = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
            },
            {
                "ocel:eid": "e_2",
                "ocel:activity": "scheduler.CompleteHorizon",
                "ocel:timestamp": ts,
            },
        ]
    )
    ocel.relations = pd.DataFrame(
        [
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": before,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": after,
                "ocel:type": "VEHICLE_ROUTE",
                "ocel:qualifier": "",
            },
            {
                "ocel:eid": "e_1",
                "ocel:activity": "execute_route.Drive",
                "ocel:timestamp": ts,
                "ocel:oid": "[{'from': 'depot', 'to': 'c1', 'e_dist': 1, 'e_time': 1}]",
                "ocel:type": "ROUTES",
                "ocel:qualifier": "",
            },
        ]
    )
    index = OcelIndex.from_ocel(ocel)
    with pytest.raises(OcelProjectError, match="no ROUTE"):
        project_drive_routes(index)
