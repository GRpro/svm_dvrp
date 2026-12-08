# test_two_stage_mtcvrptw.py
import pytest

from batch.defaults import SERVICE_SECONDS

# Skip if OR-Tools is not installed
pytest.importorskip("ortools")

from common.datatype import (
    Map, RouteKey, RouteMetadata, Location
)

from batch.routes_batch import (
    create_batch_weekly_routes,
    InfeasiblePlanError,
    ClientContractWindow, ClientContract, VehicleContract, ScheduledRoute, _interp_meta)

# ----------------------- helpers -----------------------

def full_connectivity_map(nodes, time_sec=120, dist=1) -> Map:
    """Create a Map snapshot fully connecting every pair of nodes (except self)."""
    routes = {}
    for a in nodes:
        for b in nodes:
            if a == b:
                continue
            routes[RouteKey(a, b)] = RouteMetadata(distance=dist, time=time_sec)
    return Map(routes)

def time_series(nodes, snapshots):
    """
    Build Dict[int, Map] from list of (timestamp, travel_time, distance).
    All arcs use the same (time, distance) for simplicity.
    """
    return {ts: full_connectivity_map(nodes, tsec, dist) for ts, tsec, dist in snapshots}

def split_working_periods(locations):
    """
    Split a vehicle's locations into working periods delimited by
    depot -> ... -> depot (must include at least one non-depot in between).
    Returns: list[list[Location]]
    """
    periods, cur = [], []
    in_period = False
    for L in locations:
        if L.id == "depot" and not in_period:
            # starting a period
            cur = [L]
            in_period = True
            continue
        if in_period:
            cur.append(L)
            if L.id == "depot" and len(cur) > 1:
                periods.append(cur)
                in_period = False
    return periods

def count_clients(period):
    return sum(1 for l in period if l.id not in ("depot", "unload"))

def extract_client_sequence(period):
    return [l.id for l in period if l.id not in ("depot", "unload")]

def segment_demands_between_unloads(period, demand_by_client):
    """
    Return a list of segment loads where a segment is:
      (depot or unload) -> [clients ...] -> unload
    The final segment ends at the last unload before depot.
    """
    segments, cur = [], 0
    in_clients = False
    for i in range(len(period)):
        node = period[i].id
        if node in ("depot", "unload"):
            if in_clients:
                segments.append(cur)
                cur = 0
                in_clients = False
        else:
            cur += demand_by_client[node]
            in_clients = True
    return segments

# ----------------------- fixtures -----------------------

@pytest.fixture
def maps_night_day():
    """
    Two snapshots: night fast (t=0s), day slower (t=20000s).
    """
    nodes = ["depot", "unload", "c1", "c2", "c3", "c4", "c5", "c6"]
    return time_series(nodes, [(0, 120, 1), (20_000, 300, 1)])

# ----------------------- tests -----------------------

def test_per_period_cap_and_multi_periods(maps_night_day):
    """
    One vehicle, 5 tasks, per-period cap=3 -> expect >=2 working periods.
    Check:
      - each period has <= cap collections,
      - final sequence ends at depot,
      - times are non-decreasing,
      - final unload precedes depot in each period.
    """
    maps = maps_night_day

    cc = [
        ClientContract("c1", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c2", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c3", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c4", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c5", [ClientContractWindow(0, 100_000, 1)], 100),
    ]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=250,                         # enough for some clients per trip
            max_working_time=8_000,
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=3
        )
    ]

    routes = create_batch_weekly_routes(cc, vc, maps)
    assert len(routes) == 1
    r = routes[0]
    # non-decreasing times
    assert all(r.locations[i].leave_at <= r.locations[i+1].leave_at for i in range(len(r.locations)-1))

    periods = split_working_periods(r.locations)
    assert len(periods) >= 2, "Expected multiple working periods due to per-period cap"

    for p in periods:
        # last hop must be depot, with unload immediately before
        assert p[-1].id == "depot"
        assert p[-2].id == "unload"
        # per-period cap
        assert count_clients(p) <= vc[0].max_collections_per_working_period


def test_time_windows_respected(maps_night_day):
    """
    Verify client service respects windows:
      arrival >= start and completion <= end.
    """
    maps = maps_night_day
    cc = [
        ClientContract("c1", [ClientContractWindow(1_000, 5_000, 1)], 80),
        ClientContract("c2", [ClientContractWindow(2_000, 6_000, 1)], 80),
        ClientContract("c3", [ClientContractWindow(3_000, 7_000, 1)], 80),
    ]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=500,
            max_working_time=20_000,
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=5,
        )
    ]
    routes = create_batch_weekly_routes(cc, vc, maps)
    r = routes[0]
    # collect client leave_at times
    leave_times = {l.id: l.leave_at for l in r.locations if l.id.startswith("c")}
    assert set(leave_times.keys()) == {"c1", "c2", "c3"}

    # arrival = leave_at - service
    assert (leave_times["c1"] - SERVICE_SECONDS) >= 1_000 and leave_times["c1"] <= 5_000
    assert (leave_times["c2"] - SERVICE_SECONDS) >= 2_000 and leave_times["c2"] <= 6_000
    assert (leave_times["c3"] - SERVICE_SECONDS) >= 3_000 and leave_times["c3"] <= 7_000


def test_min_rest_between_periods_enforced(maps_night_day):
    """
    With cap=2 and 4 tasks -> must be 2 periods.
    Ensure start(period2) >= start(period1) + max_working_time + min_rest.
    """
    maps = maps_night_day
    cc = [
        ClientContract("c1", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c2", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c3", [ClientContractWindow(0, 100_000, 1)], 100),
        ClientContract("c4", [ClientContractWindow(0, 100_000, 1)], 100),
    ]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=500,
            max_working_time=7_200,                  # 2 hours
            min_rest_time_between_working_periods=1_800,  # 30 min
            max_collections_per_working_period=2,
        )
    ]
    routes = create_batch_weekly_routes(cc, vc, maps)
    r = routes[0]
    periods = split_working_periods(r.locations)
    assert len(periods) == 2

    start1 = periods[0][0].leave_at
    start2 = periods[1][0].leave_at
    assert start2 >= start1 + vc[0].max_working_time + vc[0].min_rest_time_between_working_periods


def test_infeasible_baseline_raises(maps_night_day):
    """
    Make max_working_time too small to complete depot->unload->depot.
    Should raise InfeasiblePlanError.
    """
    # derive a tighter map where d->u + op + u->d > max_working_time
    nodes = ["depot", "unload", "c1"]
    # depot->unload = 400s, unload->depot = 400s, unload_op = 720s -> 1520s total
    maps = time_series(nodes, [(0, 400, 1)])
    cc = [ClientContract("c1", [ClientContractWindow(0, 10_000, 1)], 100)]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=200,
            max_working_time=1_000,  # less than 1520s baseline
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=5,
        )
    ]
    with pytest.raises(InfeasiblePlanError):
        create_batch_weekly_routes(cc, vc, maps)


def test_capacity_enforced_with_multiple_unloads(maps_night_day):
    """
    One period, small vehicle capacity -> solver must insert multiple unloads.
    Check segments between unloads never exceed capacity.
    """
    maps = maps_night_day

    # 6 clients, each demand 90; vehicle capacity 150 -> need unloads
    clients = [f"c{i}" for i in range(1, 7)]
    cc = [ClientContract(cid, [ClientContractWindow(0, 100_000, 1)], 90) for cid in clients]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=150,                 # tight -> multiple unloads
            max_working_time=20_000,
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=10,
        )
    ]

    routes = create_batch_weekly_routes(cc, vc, maps)
    r = routes[0]
    periods = split_working_periods(r.locations)
    assert len(periods) == 1, "All tasks should fit in one working period by count"

    period = periods[0]
    # Must contain at least one unload before the final depot (and the final unload)
    unload_count = sum(1 for l in period if l.id == "unload")
    assert unload_count >= 1, "Expected at least one unload within the period"

    # Validate capacity between unloads
    demand_by_client = {cid: 90 for cid in clients}
    segment_loads = segment_demands_between_unloads(period, demand_by_client)
    assert segment_loads, "No client segments found between unloads"
    for seg in segment_loads:
        assert seg <= vc[0].capacity, f"Segment load {seg} exceeds vehicle capacity {vc[0].capacity}"


def test_period_deadline_respected(maps_night_day):
    """
    Ensure each working period finishes (final depot) by its deadline (max_working_time).
    """
    maps = maps_night_day
    # Make a modest workload
    cc = [
        ClientContract("c1", [ClientContractWindow(0, 12_000, 1)], 80),
        ClientContract("c2", [ClientContractWindow(0, 12_000, 1)], 80),
        ClientContract("c3", [ClientContractWindow(0, 12_000, 1)], 80),
    ]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=250,
            max_working_time=6_000,  # period length
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=5,
        )
    ]

    routes = create_batch_weekly_routes(cc, vc, maps)
    r = routes[0]
    periods = split_working_periods(r.locations)
    assert len(periods) == 1

    start = periods[0][0].leave_at
    end   = periods[0][-1].leave_at
    assert end - start <= vc[0].max_working_time + 1, "Working period exceeded max_working_time"


def _map_with(arcs):
    """Helper to build a Map from { (a,b): (dist, time), ... }."""
    routes = {RouteKey(a, b): RouteMetadata(dist, t) for (a, b), (dist, t) in arcs.items()}
    return Map(routes)

def test_empty_ts_returns_fallback():
    meta = _interp_meta([], {}, t=123, a="A", b="B")
    assert meta.distance == 1_000_000
    assert meta.time == 1_000_000

def test_before_first_snapshot_uses_first_map():
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (20, 200)}),
    }
    ts_sorted = [0, 100]
    meta = _interp_meta(ts_sorted, maps, t=-50, a="A", b="B")
    assert (meta.distance, meta.time) == (10, 100)

def test_after_last_snapshot_uses_last_map():
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (20, 200)}),
    }
    ts_sorted = [0, 100]
    meta = _interp_meta(ts_sorted, maps, t=150, a="A", b="B")
    assert (meta.distance, meta.time) == (20, 200)

def test_exact_snapshot_returns_that_snapshot():
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (20, 200)}),
    }
    ts_sorted = [0, 100]
    assert ( _interp_meta(ts_sorted, maps, t=0, a="A", b="B").time == 100 )
    assert ( _interp_meta(ts_sorted, maps, t=100, a="A", b="B").time == 200 )

def test_linear_interpolation_midpoint():
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (20, 200)}),
    }
    ts_sorted = [0, 100]
    # t=50 => alpha=0.5, expect average
    meta = _interp_meta(ts_sorted, maps, t=50, a="A", b="B")
    assert (meta.distance, meta.time) == (15, 150)

def test_linear_interpolation_with_rounding_bankers_rule():
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (11, 101)}),
    }
    ts_sorted = [0, 100]
    # t=50 => 10.5 and 100.5; Python round uses bankers rounding -> 10 and 100
    meta = _interp_meta(ts_sorted, maps, t=50, a="A", b="B")
    assert meta.distance == 10
    assert meta.time == 100

def test_missing_hi_arc_falls_back_to_lo_arc():
    # hi snapshot has no arc; should use lo values
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({}),  # missing A->B
    }
    ts_sorted = [0, 100]
    meta = _interp_meta(ts_sorted, maps, t=50, a="A", b="B")
    assert (meta.distance, meta.time) == (10, 100)

def test_missing_lo_and_hi_arc_uses_fallbacks():
    maps = {0: _map_with({}), 100: _map_with({})}
    ts_sorted = [0, 100]
    meta = _interp_meta(ts_sorted, maps, t=50, a="A", b="B")
    assert meta.distance == 1_000_000
    assert meta.time == 1_000_000

def test_interpolate_non_midpoint_ratio():
    # 0 -> (10,100), 100 -> (20,200); t=20 => alpha=0.2 => (12,120)
    maps = {
        0: _map_with({("A","B"): (10, 100)}),
        100: _map_with({("A","B"): (20, 200)}),
    }
    ts_sorted = [0, 100]
    meta = _interp_meta(ts_sorted, maps, t=20, a="A", b="B")
    assert (meta.distance, meta.time) == (12, 120)

def test_hi_equals_lo_branch():
    # Construct a scenario where highs list ends up empty (t equals last ts),
    # but we avoid the early return by giving ts_sorted with single element and t inside branch.
    maps = {50: _map_with({("A","B"): (13, 130)})}
    ts_sorted = [50]
    # For t strictly within boundaries, code falls back to lo/hi equal and returns m0.
    meta = _interp_meta(ts_sorted, maps, t=50, a="A", b="B")
    assert (meta.distance, meta.time) == (13, 130)