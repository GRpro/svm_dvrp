# test_two_stage_mtcvrptw.py
import math
import pytest

# Skip if OR-Tools is not installed
pytest.importorskip("ortools")

from datatype import (
    Map, RouteKey, RouteMetadata, Location
)

from routes_batch import (
    create_batch_weekly_routes,
    InfeasiblePlanError,
    ClientContractWindow, ClientContract, VehicleContract, ScheduledRoute, _interp_meta)

# ----------------------- helpers -----------------------

SVC_CLIENT = 8 * 60          # must match solver (480 s)
UNLOAD_OPERATION = 12 * 60   # must match solver (720 s)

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
    assert (leave_times["c1"] - SVC_CLIENT) >= 1_000 and leave_times["c1"] <= 5_000
    assert (leave_times["c2"] - SVC_CLIENT) >= 2_000 and leave_times["c2"] <= 6_000
    assert (leave_times["c3"] - SVC_CLIENT) >= 3_000 and leave_times["c3"] <= 7_000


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


def test_many_containers_force_expected_unloads():
    """
    Many containers in one wide window.
    Expect exactly ceil(total_demand / vehicle_capacity) unloads,
    and each segment (between unloads) to respect capacity.
    """
    # Build a fresh time-series map for many clients (night fast, day slower)
    nodes = ["depot", "unload"] + [f"c{i}" for i in range(1, 16)]  # 15 clients
    def full_connectivity(nodes, tsec, dist=1):
        routes = {}
        for a in nodes:
            for b in nodes:
                if a == b: continue
                routes[RouteKey(a,b)] = RouteMetadata(distance=dist, time=tsec)
        return Map(routes)
    maps = {
        0: full_connectivity(nodes, 90),        # fast (night)
        20_000: full_connectivity(nodes, 180),  # slower (day)
    }

    # 15 tasks, each demand 80 => total demand = 1200
    # Vehicle capacity Q = 240 => expected unloads = ceil(1200/240) = 5
    demand_per = 80
    total_tasks = 15
    expected_unloads = math.ceil(total_tasks * demand_per / 240)

    cc = [ClientContract(f"c{i}", [ClientContractWindow(0, 200_000, 1)], demand_per) for i in range(1, total_tasks + 1)]
    vc = [
        VehicleContract(
            vehicle_id="v1",
            capacity=240,                          # trunk size
            max_working_time=40_000,               # plenty to allow minimal # of unloads
            min_rest_time_between_working_periods=0,
            max_collections_per_working_period=100 # all in one period
        )
    ]

    routes = create_batch_weekly_routes(cc, vc, maps)
    assert len(routes) == 1
    r = routes[0]

    # Split into working periods (we expect exactly 1)
    periods = split_working_periods(r.locations)
    assert len(periods) == 1, "All tasks should fit in a single working period by count/time"
    period = periods[0]

    # 1) Unloads count check (every trip ends at unload; final unload precedes depot)
    unload_count = sum(1 for l in period if l.id == "unload")
    assert unload_count == expected_unloads, f"Expected {expected_unloads} unloads, got {unload_count}"
    assert period[-2].id == "unload" and period[-1].id == "depot"

    # 2) Capacity check between unloads
    demand_by_client = {f"c{i}": demand_per for i in range(1, total_tasks+1)}
    segment_loads = segment_demands_between_unloads(period, demand_by_client)
    assert len(segment_loads) == expected_unloads, "Segments should match number of unloads"
    for seg in segment_loads:
        assert seg <= vc[0].capacity, f"Segment load {seg} exceeds capacity {vc[0].capacity}"


def test_week_light_5v_50c_night_only():
    """
    Lighter weekly scenario:
      - 5 vehicles
      - 50 clients
      - Each client collected twice (60 tasks total)
      - Night-only working periods (22:00–06:00), travel frozen at 02:00 snapshot
      - Per-period collection cap = 12, vehicle capacity = 400

    Validates constraints and PRINTS resulting routes.
    """
    from collections import defaultdict

    SVC_CLIENT = 8 * 60
    UNLOAD_OPERATION = 12 * 60

    # ---- Build weekly time-series map (night/midday/rush snapshots) ----
    def full_map(nodes, tsec, dist=1):
        return Map({RouteKey(a, b): RouteMetadata(dist, tsec)
                    for a in nodes for b in nodes if a != b})

    def weekly_snapshots(nodes):
        day = 24 * 3600
        snaps = {}
        per_day = [
            ( 2*3600, 120),  # 02:00 - night (fastest)
            (13*3600, 180),  # 13:00 - midday
            ( 8*3600, 300),  # 08:00 - rush
        ]
        for d in range(7):
            base = d * day
            for off, travel in per_day:
                snaps[base + off] = full_map(nodes, travel, 1)
        return snaps

    clients = [f"c{i}" for i in range(1, 51)]  # 50 clients
    nodes = ["depot", "unload"] + clients
    maps = weekly_snapshots(nodes)

    # ---- Contracts: 2 wide windows across the week ----
    week = 7 * 24 * 3600
    HALF = week // 2
    demand_per_collection = 40
    client_contracts = [
        ClientContract(
            client_id=cid,
            collection_windows=[ClientContractWindow(0, HALF, 1), ClientContractWindow(HALF, week, 1)],
            capacity_per_collection=demand_per_collection,
        )
        for cid in clients
    ]

    # ---- Vehicles (5 identical) ----
    vehicles = [
        VehicleContract(
            vehicle_id=f"v{k}",
            capacity=400,
            max_working_time=8*3600,
            min_rest_time_between_working_periods=2*3600,
            max_collections_per_working_period=6,
        )
        for k in range(1, 6)
    ]

    # ---- Night-only working periods (22:00–06:00); freeze travel at 02:00 ----
    day = 24 * 3600
    night_windows = []
    for d in range(7):
        start = d * day + 22 * 3600
        end = (d + 1) * day + 6 * 3600
        night_windows.append((start, end))

    routes = create_batch_weekly_routes(
        client_contracts, vehicles, maps,
        time_grid_step_sec=2 * 3600,
        scheduling_windows=night_windows,
        fixed_snapshot_time=2 * 3600,
        max_periods_per_vehicle=10,
        max_unload_copies_per_period=3,
        min_load_ratio_at_unload=0.3,
        max_time_sec=120,
        num_workers=8,
        log_search=True,
    )

    # ---- PRINT the routes ----
    for r in routes:
        print(f"\n=== Vehicle {r.vehicle_id} ===")
        for L in r.locations:
            print(f"{L.leave_at:8d}  {L.id}")

    # ---- Helpers ----
    def split_working_periods(locs):
        """Return list of [depot ... depot] segments, each a working period."""
        periods, cur, on = [], [], False
        for L in locs:
            if L.id == "depot" and not on:
                cur = [L]; on = True
                continue
            if on:
                cur.append(L)
                if L.id == "depot" and len(cur) > 1:
                    periods.append(cur); on = False
        return periods

    def count_clients(period):
        return sum(1 for L in period if L.id not in ("depot", "unload"))

    def segment_demands_between_unloads(period, demand_by_client):
        """Loads for each (depot|unload -> ...clients... -> unload) segment."""
        segments, cur = [], 0
        in_clients = False
        for L in period:
            if L.id in ("depot", "unload"):
                if in_clients:
                    segments.append(cur)
                    cur = 0
                    in_clients = False
            else:
                cur += demand_by_client[L.id]
                in_clients = True
        return segments

    # ---- 1) Every client collected exactly twice ----
    seen = defaultdict(int)
    for r in routes:
        for L in r.locations:
            if L.id.startswith("c"):
                seen[L.id] += 1
    assert set(seen.keys()) == set(clients), "Some clients were never visited"
    for cid in clients:
        assert seen[cid] == 2, f"{cid} visited {seen[cid]} times (expected 2)"

    # ---- 2) Non-decreasing timestamps globally ----
    for r in routes:
        assert all(r.locations[i].leave_at <= r.locations[i+1].leave_at
                   for i in range(len(r.locations)-1)), f"Timestamps not non-decreasing for {r.vehicle_id}"

    # ---- 3) Per-period checks ----
    win_lookup = {cid: [(0, HALF), (HALF, week)] for cid in clients}
    dem_lookup = {cid: demand_per_collection for cid in clients}
    veh_map = {v.vehicle_id: v for v in vehicles}

    per_vehicle_period_starts = defaultdict(list)

    for r in routes:
        vconf = veh_map[r.vehicle_id]
        periods = split_working_periods(r.locations)

        for p in periods:
            per_vehicle_period_starts[r.vehicle_id].append(p[0].leave_at)

            # Must end at depot & have unload right before depot
            assert p[-1].id == "depot"
            assert p[-2].id == "unload"

            # Duration <= max_working_time
            duration = p[-1].leave_at - p[0].leave_at
            assert duration <= vconf.max_working_time + 1

            # Collections per period <= cap
            assert count_clients(p) <= vconf.max_collections_per_working_period

            # Capacity between unloads
            seg_loads = segment_demands_between_unloads(p, dem_lookup)
            assert seg_loads
            for load in seg_loads:
                assert load <= vconf.capacity

            # Time windows respected
            for L in p:
                if not L.id.startswith("c"):  # only clients
                    continue
                finish_t = L.leave_at
                start_t = finish_t - SVC_CLIENT
                w1, w2 = win_lookup[L.id]
                in_w1 = (start_t >= w1[0]) and (finish_t <= w1[1])
                in_w2 = (start_t >= w2[0]) and (finish_t <= w2[1])
                assert in_w1 or in_w2, f"{L.id} served outside its windows"

    # ---- 4) Min rest between periods on each vehicle ----
    for vid, starts in per_vehicle_period_starts.items():
        vconf = veh_map[vid]
        starts.sort()
        for i in range(len(starts)-1):
            assert starts[i+1] >= starts[i] + vconf.max_working_time + vconf.min_rest_time_between_working_periods, \
                f"Min rest not respected for {vid}: {starts[i]} -> {starts[i+1]}"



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