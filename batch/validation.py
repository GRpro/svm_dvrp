from collections import defaultdict
from typing import List, Dict, Tuple, Optional, DefaultDict

from common.datatype import ClientContract, VehicleContract, Location, CollectionWindow
from batch.routes_batch import ScheduledRoute


class RouteValidationError(Exception):
    def __init__(self, errors: List[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def validate_routes(
        routes: List[ScheduledRoute],
        client_contracts: List[ClientContract],
        vehicle_contracts: List[VehicleContract],
        service_client_sec: int,
        unload_op_sec: int,
        min_load_ratio_at_unload: float = 0.0,
        time_tolerance_sec: int = 0,
        scheduling_windows: Optional[List[CollectionWindow]] = None,
) -> None:
    """
    Validates routes against:
      - non-decreasing timestamps per vehicle,
      - each working period is 'depot ... unload depot',
      - per-period max_working_time,
      - min rest between periods for each vehicle,
      - per-period max_collections_per_working_period,
      - capacity between unloads and 'no empty unloads' (+ optional min load ratio),
      - client time windows via matching to required window-slots,
      - OPTIONAL: each working period lies inside at least one scheduling window,
      - NEW: per-leg service-time floors:
            if next node is a client    => Δt >= service_client_sec
            if next node is an unload   => Δt >= unload_op_sec
    Raises RouteValidationError with detailed messages if anything fails.
    """

    veh_map: Dict[str, VehicleContract] = {v.vehicle_id: v for v in vehicle_contracts}
    client_map: Dict[str, ClientContract] = {c.client_id: c for c in client_contracts}
    allowed_ids = {"depot", "unload"} | set(client_map.keys())
    demand_by_client = {c.client_id: c.capacity_per_collection for c in client_contracts}

    # Expected visit counts and window-slots per client
    expected_total_by_client: Dict[str, int] = {}
    win_slots_by_client: Dict[str, List[Tuple[int, int, int, int]]] = {}
    for c in client_contracts:
        total = sum(w.num_collections for w in c.collection_windows)
        expected_total_by_client[c.client_id] = total
        sid = 0
        slots: List[Tuple[int, int, int, int]] = []
        for wi, w in enumerate(c.collection_windows):
            for _ in range(max(0, w.num_collections)):
                slots.append((sid, w.start_time, w.end_time, wi))
                sid += 1
        win_slots_by_client[c.client_id] = slots

    # Optional scheduling windows
    sched_windows: List[Tuple[int, int]] = []
    if scheduling_windows is not None:
        sched_windows = [(w.start_time, w.end_time) for w in scheduling_windows]

    def split_periods(locs: List[Location]) -> List[List[Location]]:
        out: List[List[Location]] = []
        cur: List[Location] = []
        on = False
        for L in locs:
            if L.id == "depot" and not on:
                cur = [L];
                on = True;
                continue
            if on:
                cur.append(L)
                if L.id == "depot" and len(cur) > 1:
                    out.append(cur);
                    on = False
        return out

    def count_clients(period: List[Location]) -> int:
        return sum(1 for L in period if L.id not in ("depot", "unload"))

    def segment_loads(period: List[Location]) -> List[int]:
        """Loads for each (depot|unload -> ...clients... -> unload) segment."""
        segs, cur = [], 0
        in_clients = False
        for L in period:
            if L.id in ("depot", "unload"):
                if in_clients:
                    segs.append(cur)
                    cur = 0
                    in_clients = False
            else:
                cur += demand_by_client[L.id]
                in_clients = True
        return segs

    def can_assign_visits_to_windows(visit_finishes: List[int], slots: List[Tuple[int, int, int, int]]) -> bool:
        """Assign each visit finish to one required window-slot; arrival=finish-service_client_sec."""
        adj: Dict[int, List[int]] = {}
        for i, fin in enumerate(visit_finishes):
            arr = fin - service_client_sec
            hits = [sid for (sid, s, e, _wi) in slots if
                    (arr >= s - time_tolerance_sec and fin <= e + time_tolerance_sec)]
            adj[i] = sorted(hits)

        match_slot_to_visit: Dict[int, int] = {}

        def dfs(u: int, seen: set) -> bool:
            for sid in adj[u]:
                if sid in seen: continue
                seen.add(sid)
                if sid not in match_slot_to_visit or dfs(match_slot_to_visit[sid], seen):
                    match_slot_to_visit[sid] = u
                    return True
            return False

        return all(dfs(i, set()) for i in range(len(visit_finishes)))

    def period_fits_any_sched_window(start_t: int, end_t: int) -> bool:
        if not sched_windows:
            return True
        for (s, e) in sched_windows:
            if start_t >= s - time_tolerance_sec and end_t <= e + time_tolerance_sec:
                return True
        return False

    errors: List[str] = []
    visit_times_by_client: DefaultDict[str, List[int]] = defaultdict(list)

    # ---- per-vehicle checks ----
    for r in routes:
        if r.vehicle_id not in veh_map:
            errors.append(f"[{r.vehicle_id}] unknown vehicle.")
            continue
        vconf = veh_map[r.vehicle_id]

        # Known IDs & monotone timestamps
        for L in r.locations:
            if L.id not in allowed_ids:
                errors.append(f"[{r.vehicle_id}] unknown node id '{L.id}'.")
        if any(r.locations[i].leave_at > r.locations[i + 1].leave_at for i in range(len(r.locations) - 1)):
            errors.append(f"[{r.vehicle_id}] timestamps are not non-decreasing.")

        # NEW: per-arc service-time floors (travel >= 0 so these must hold)
        for i in range(1, len(r.locations)):
            prev, cur = r.locations[i - 1], r.locations[i]
            dt = cur.leave_at - prev.leave_at
            if cur.id == "unload":
                if dt < unload_op_sec - time_tolerance_sec:
                    errors.append(
                        f"[{r.vehicle_id}] unload service too short between {prev.id}@{prev.leave_at} → "
                        f"unload@{cur.leave_at}; Δt={dt}s < unload_op_sec={unload_op_sec}s."
                    )
            elif cur.id not in ("depot", "unload"):  # client
                if dt < service_client_sec - time_tolerance_sec:
                    errors.append(
                        f"[{r.vehicle_id}] client service too short between {prev.id}@{prev.leave_at} → "
                        f"{cur.id}@{cur.leave_at}; Δt={dt}s < service_client_sec={service_client_sec}s."
                    )
            # depot as destination has no fixed service-time floor

        periods = split_periods(r.locations)

        # Min rest between periods
        starts = sorted(p[0].leave_at for p in periods)
        for i in range(len(starts) - 1):
            req = vconf.max_working_time + vconf.min_rest_time_between_working_periods
            if starts[i + 1] < starts[i] + req - time_tolerance_sec:
                errors.append(f"[{r.vehicle_id}] min rest violated: start {starts[i]} → {starts[i + 1]} (need {req}).")

        # Period-level checks
        for idx_p, p in enumerate(periods):
            if p[-1].id != "depot":
                errors.append(f"[{r.vehicle_id}] period #{idx_p} does not end at depot.")
            if len(p) < 2 or p[-2].id != "unload":
                errors.append(f"[{r.vehicle_id}] period #{idx_p} missing final unload before depot.")

            start_t = p[0].leave_at
            end_t = p[-1].leave_at
            duration = end_t - start_t
            if duration > vconf.max_working_time + time_tolerance_sec:
                errors.append(
                    f"[{r.vehicle_id}] period #{idx_p} duration {duration}s > max_working_time {vconf.max_working_time}s."
                )

            # Optional: scheduling windows
            if not period_fits_any_sched_window(start_t, end_t):
                if sched_windows:
                    errors.append(
                        f"[{r.vehicle_id}] period #{idx_p} [{start_t},{end_t}] outside all scheduling windows."
                    )

            # Per-period collection cap
            n_clients = sum(1 for L in p if L.id not in ("depot", "unload"))
            if n_clients > vconf.max_collections_per_working_period:
                errors.append(
                    f"[{r.vehicle_id}] period #{idx_p} collections {n_clients} exceed cap "
                    f"{vconf.max_collections_per_working_period}."
                )

            # Capacity checks between unloads (+ no empty unloads + optional min-load ratio)
            segs = segment_loads(p)
            if not segs:
                errors.append(f"[{r.vehicle_id}] period #{idx_p}: no (clients→unload) segment found.")
            else:
                for load in segs:
                    if load <= 0:
                        errors.append(f"[{r.vehicle_id}] period #{idx_p}: empty unload encountered.")
                    if load > vconf.capacity:
                        errors.append(
                            f"[{r.vehicle_id}] period #{idx_p}: segment load {load} > capacity {vconf.capacity}."
                        )
                    if min_load_ratio_at_unload > 0.0:
                        min_load = int(vconf.capacity * float(min_load_ratio_at_unload) + 0.9999)
                        if load < min_load:
                            errors.append(
                                f"[{r.vehicle_id}] period #{idx_p}: unload with low load {load} < min {min_load} "
                                f"(ratio={min_load_ratio_at_unload})."
                            )

            # Collect client visit finish times
            for L in p:
                if L.id not in ("depot", "unload"):
                    visit_times_by_client[L.id].append(L.leave_at)

    # Client-level counts & windows
    for cid, contract in client_map.items():
        observed = len(visit_times_by_client[cid])
        expected = expected_total_by_client[cid]
        if observed != expected:
            errors.append(f"[client {cid}] visits {observed} != expected {expected}.")

        # Assign visits to required window-slots (only if counts match)
        if observed == expected and expected > 0:
            times = sorted(visit_times_by_client[cid])
            if not can_assign_visits_to_windows(times, win_slots_by_client[cid]):
                errors.append(f"[client {cid}] visits cannot be assigned to required windows.")

        # Each visit must lie in at least one declared window
        wins = contract.collection_windows
        for tfin in visit_times_by_client[cid]:
            tarr = tfin - service_client_sec
            if not any((tarr >= w.start_time - time_tolerance_sec and tfin <= w.end_time + time_tolerance_sec)
                       for w in wins):
                errors.append(f"[client {cid}] visit at {tfin} outside all windows.")

    if errors:
        raise RouteValidationError(errors)
    # Valid → return None
