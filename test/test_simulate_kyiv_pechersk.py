from __future__ import annotations

import csv
import sys
from io import StringIO
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.datatype import (
    ClientContract,
    ClientContractWindow,
    ClientContracts,
    Map,
    RouteKey,
    RouteMetadata,
)
from experiments.simulate_kyiv_pechersk.materialize import write_dynamic_map
from experiments.simulate_kyiv_pechersk.train_sf import greedy_night_route
from experiments.simulate_kyiv_pechersk.write_route_states import write_route_states
from experiments.simulate_kyiv_pechersk.derive_contracts import (
    DAY_SECONDS,
    NIGHT_SECONDS,
    WASTE_SF,
    WASTE_TPV,
    build_streams,
    derive,
    extract_slots,
    fill_rows_99pct_before_collection,
    is_weekly_frequency,
    yard_address,
)

MIXED = {
    "uid": "4820",
    "wasteType": "ТПВ; СФ",
    "cansCountType": "1; 1",
    "cansVolume": "1100.0; 1100.0",
    "mondaySchedule": "0; 1",
    "tuesdaySchedule": "0; 0",
    "wednesdaySchedule": "0; 1",
    "thursdaySchedule": "0; 0",
    "fridaySchedule": "0; 0",
    "saturdaySchedule": "1; 1",
    "sundaySchedule": "0; 0",
    "cleaningFrequency": "на тиждень; на тиждень",
    "addressThoroughfare": "узвіз Печерський",
    "addressLocatorDesignator": "19",
    "addressLocatorBuilding": "null",
    "lat": "50.436325",
    "lon": "30.539023",
    "CATUTTC": "UA80000000000624772",
}


def test_weekly_frequency_filters():
    assert is_weekly_frequency("на тиждень")
    assert not is_weekly_frequency("по накопиченню")
    assert not is_weekly_frequency("1 та 3 тжд")
    assert not is_weekly_frequency("2 та 4 тижд.")


def test_mixed_yard_splits_only_matching_slot():
    tpv = extract_slots(MIXED, WASTE_TPV)
    sf = extract_slots(MIXED, WASTE_SF)
    assert len(tpv) == 1 and len(sf) == 1
    assert tpv[0].days == [0, 0, 0, 0, 0, 1, 0]
    assert sf[0].days == [1, 0, 1, 0, 0, 1, 0]
    assert tpv[0].volume_l == 1100
    assert yard_address(MIXED) == "узвіз Печерський 19"


def test_same_address_different_coords_get_suffix():
    a = dict(MIXED, uid="1", lat="50.408955", lon="30.534383")
    b = dict(MIXED, uid="2", lat="50.408829", lon="30.536396")
    streams = build_streams([a, b], WASTE_TPV)
    ids = {s.client_id for s in streams}
    assert "узвіз Печерський 19" in ids
    assert "узвіз Печерський 19 #2" in ids


def test_same_address_same_coords_different_volume_not_merged():
    a = dict(MIXED, uid="1", cansVolume="1100.0; 1100.0")
    b = dict(MIXED, uid="2", cansVolume="200.0; 200.0")
    streams = build_streams([a, b], WASTE_TPV)
    assert len(streams) == 2
    assert {s.volume_l for s in streams} == {1100, 200}


def test_same_address_same_coords_merge():
    a = dict(MIXED, uid="1")
    b = dict(MIXED, uid="2")
    streams = build_streams([a, b], WASTE_TPV)
    assert len(streams) == 1
    assert streams[0].uids == ["1", "2"]
    assert streams[0].days[5] == 2
    assert streams[0].client_id == "узвіз Печерський 19"


def test_contract_window_and_roundtrip():
    stream = build_streams([MIXED], WASTE_TPV)[0]
    contract = stream.to_contract()
    assert contract.capacity_per_collection == 1100
    assert contract.collection_windows == [
        ClientContractWindow(5 * DAY_SECONDS, 6 * DAY_SECONDS, 1)
    ]
    buf = StringIO()
    ClientContracts([contract]).to_csv_fd(buf)
    buf.seek(0)
    loaded = ClientContracts.from_csv_fd(buf)
    assert loaded.contracts[0].client_id == "узвіз Печерський 19"
    assert loaded.contracts[0].collection_windows[0].num_collections == 1


def test_saturday_tpv_maps_to_saturday_night():
    stream = build_streams([MIXED], WASTE_TPV)[0]
    night = stream.to_night_contract()
    assert night.collection_windows[0].start_time == 6 * DAY_SECONDS
    assert night.collection_windows[0].end_time == 6 * DAY_SECONDS + NIGHT_SECONDS
    assert night.collection_windows[0].num_collections == 1


def test_sf_civil_days_shift_to_following_nights():
    stream = build_streams([MIXED], WASTE_SF)[0]
    night = stream.to_night_contract()
    starts = [w.start_time for w in night.collection_windows]
    assert starts == [DAY_SECONDS, 3 * DAY_SECONDS, 6 * DAY_SECONDS]


def test_fill_is_capped_at_full_threshold():
    stream = build_streams([MIXED], WASTE_TPV)[0]
    rows = fill_rows_99pct_before_collection([stream.to_night_contract()])
    assert rows == [
        {"id": "узвіз Печерський 19", "cap": 990, "time_s": 6 * DAY_SECONDS}
    ]
    assert rows[0]["cap"] < 1100


def test_fill_caps_multi_can_night_at_990():
    contract = ClientContract(
        client_id="multi",
        collection_windows=[
            ClientContractWindow(
                start_time=DAY_SECONDS,
                end_time=DAY_SECONDS + NIGHT_SECONDS,
                num_collections=6,
            )
        ],
        capacity_per_collection=1100,
    )
    rows = fill_rows_99pct_before_collection([contract])
    assert rows == [{"id": "multi", "cap": 990, "time_s": DAY_SECONDS}]


def test_derive_writes_pechersk_outputs(tmp_path):
    header = [
        "uid",
        "wasteType",
        "cansCountType",
        "cansVolume",
        "mondaySchedule",
        "tuesdaySchedule",
        "wednesdaySchedule",
        "thursdaySchedule",
        "fridaySchedule",
        "saturdaySchedule",
        "sundaySchedule",
        "cleaningFrequency",
        "addressThoroughfare",
        "addressLocatorDesignator",
        "addressLocatorBuilding",
        "lat",
        "lon",
        "CATUTTC",
    ]
    other = dict(MIXED, uid="9", CATUTTC="UA80000000000336424")
    path = tmp_path / "containers.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerow({k: MIXED[k] for k in header})
        writer.writerow({k: other[k] for k in header})
    out = tmp_path / "out"
    counts = derive(path, out, tpv_vehicles=5, sf_vehicles=1)
    assert counts == {"sf": 1}
    assert not (out / "pechersky_tpv_client_contracts.csv").is_file()
    assert Path(out / "locations_sf.csv").is_file()
    tpv_out = tmp_path / "both"
    both = derive(path, tpv_out, include_tpv=True, tpv_vehicles=5, sf_vehicles=1)
    assert both == {"tpv": 1, "sf": 1}
    tpv_c = (tpv_out / "pechersky_tpv_client_contracts.csv").read_text(encoding="utf-8")
    assert "узвіз Печерський 19" in tpv_c
    vehicles = list(csv.DictReader((tpv_out / "vehicle_contracts_tpv.csv").open(encoding="utf-8")))
    assert [v["vehicle_id"] for v in vehicles] == ["v1", "v2", "v3", "v4", "v5"]


def test_greedy_night_visits_each_yard_once():
    names = ["depot", "unload", "a", "b"]
    routes = {}
    for i, src in enumerate(names):
        for j, dst in enumerate(names):
            delta = abs(i - j)
            routes[RouteKey(src, dst)] = RouteMetadata(
                distance=100 * delta,
                time=0 if src == dst else 10 * max(1, delta),
            )
    maps = {0: Map(routes=routes)}
    contracts = [
        ClientContract("a", [ClientContractWindow(0, NIGHT_SECONDS, 1)], 1000),
        ClientContract("b", [ClientContractWindow(0, NIGHT_SECONDS, 1)], 1000),
    ]
    route = greedy_night_route(contracts, maps, "v1", 0, 20000, 180, 360)
    ids = [loc.id for loc in route.locations]
    assert ids[0] == "depot" and ids[-1] == "depot"
    assert ids.count("a") == 1 and ids.count("b") == 1
    assert "unload" in ids


def test_write_route_states_single_partition(tmp_path):
    locations = tmp_path / "locations.csv"
    locations.write_text(
        "name,lat,lon\ndepot,50.5,30.4\nunload,50.2,30.5\nc1,50.4,30.5\n",
        encoding="utf-8",
    )
    n = write_route_states(locations, tmp_path)
    assert n == 9
    times = {row["time_s"] for row in csv.DictReader((tmp_path / "route_states.csv").open())}
    assert times == {"0"}
    assert (tmp_path / "route_states_0.txt").is_file()
    assert (tmp_path / "route_states_partitions.txt").read_text(encoding="utf-8") == "1`0@0\n"
    assert not (tmp_path / "route_states_86400.txt").exists()


def test_prefix_map_omits_excluded_newcomer_edges(tmp_path):
    slim = tmp_path / "route_states_0.txt"
    slim.write_text(
        '1`{from="depot",to="c1",e_dist=100,e_time=10}@0\n',
        encoding="utf-8",
    )
    locations = {
        "depot": (50.5, 30.4),
        "c1": (50.4, 30.5),
        "new_a": (50.41, 30.51),
        "new_b": (50.42, 30.52),
    }
    hops = write_dynamic_map(slim, locations, ["new_a"], {"c1", "depot"}, tmp_path)
    assert hops >= 1
    text = (tmp_path / "route_states_0.txt").read_text(encoding="utf-8")
    assert "new_a" in text
    assert "new_b" not in text
