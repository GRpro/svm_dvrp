from common.datatype import Location, Map, RouteMetadata, RouteKey, \
    ClientContract, ClientContractWindow, VehicleContract, VehicleRoute, VehicleState, Locations
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional
import math
from ortools.sat.python import cp_model

from batch.defaults import UNLOAD_SECONDS, SERVICE_SECONDS

@dataclass
class ScheduledRoute:
    vehicle_id: str
    locations: List[Location]  # depot ... tasks/unloads ... depot

    def to_vehicle_route(self) -> VehicleRoute:
        """
        Collapse consecutive 'depot' locations:
          [..., 'unload', 'depot', 'depot', ...]  ->  [..., 'unload', 'depot', ...]
        keeping the *last* depot in each consecutive block so that the 'end-of-period' depot
        is dropped and only the 'start-of-next-period' depot remains.
        """
        if not self.locations:
            raise ValueError("ScheduledRoute has no locations")

        cleaned: List[Location] = []
        for loc in self.locations:
            if loc.id == "depot" and cleaned and cleaned[-1].id == "depot":
                # Replace the previous depot with the newer one (later timestamp).
                cleaned[-1] = loc
            else:
                cleaned.append(loc)

        # Build VehicleRoute: first location is current state, the rest are future stops
        start_location = cleaned[0]
        future_locations = cleaned[1:]

        return VehicleRoute(
            state=VehicleState(
                vehicle_id=self.vehicle_id,
                capacity=0,
                distance_travelled=0,
                current_location=Location(
                    id=start_location.id,
                    leave_at=start_location.leave_at
                ),
            ),
            locations=Locations(
                locations=[Location(id=l.id, leave_at=l.leave_at) for l in future_locations]
            ),
            timestamp=start_location.leave_at,
            version=1,
        )


class InfeasiblePlanError(Exception):
    """Raised when contracts + traffic + limits cannot be satisfied together."""


@dataclass(frozen=True)
class _Task:
    idx: int
    task_id: str
    client_id: str
    tw_start: int
    tw_end: int
    demand: int

def _expand_tasks(contracts: List[ClientContract]) -> List[_Task]:
    out: List[_Task] = []
    c = 0
    for cc in contracts:
        for wi, w in enumerate(cc.collection_windows):
            for k in range(w.num_collections):
                out.append(_Task(
                    idx=c,
                    task_id=f"{cc.client_id}#w{wi}#{k}",
                    client_id=cc.client_id,
                    tw_start=w.start_time,
                    tw_end=w.end_time,
                    demand=cc.capacity_per_collection
                ))
                c += 1
    return out

def _interp_meta(ts_sorted: List[int], maps: Dict[int, Map], t: int,
                 a: str, b: str,
                 fallback_time=1_000_000, fallback_dist=1_000_000) -> RouteMetadata:
    """Linear interpolation of travel at time t over the map time series."""
    if not ts_sorted:
        return RouteMetadata(fallback_dist, fallback_time)
    if t <= ts_sorted[0]:
        m = maps[ts_sorted[0]].lookup(a, b)
        return m or RouteMetadata(fallback_dist, fallback_time)
    if t >= ts_sorted[-1]:
        m = maps[ts_sorted[-1]].lookup(a, b)
        return m or RouteMetadata(fallback_dist, fallback_time)
    lo = max(k for k in ts_sorted if k <= t)
    highs = [k for k in ts_sorted if k >= t and k != lo]
    hi = highs[0] if highs else lo
    m0 = maps[lo].lookup(a, b) or RouteMetadata(fallback_dist, fallback_time)
    m1 = maps[hi].lookup(a, b) or m0
    if hi == lo: return m0
    alpha = (t - lo) / float(hi - lo)
    return RouteMetadata(
        distance=int(round(m0.distance + alpha * (m1.distance - m0.distance))),
        time=int(round(m0.time + alpha * (m1.time - m0.time))),
    )


# =============================================================================
# MODEL NOTE — CP-SAT formulation for PD-VRPTW with per-period “clones”, unloads,
# and time-varying travel sampled at the period start (or a fixed snapshot).
#
# Problem sketch
# --------------
# We plan waste collections over a horizon with:
#   • Clients as pickups (each task adds a fixed demand q_i).
#   • A unique UNLOAD location that resets the vehicle load to 0.
#   • Trips start at DEPOT, may visit clients and (multiple) UNLOAD(s),
#     and must finish UNLOAD → DEPOT within a vehicle “working period”.
#   • A vehicle can have multiple non-overlapping working periods, separated by
#     a minimum rest. Each period also caps the number of collections served.
#
# Sets & indices
# --------------
# I          := set of “atomic” collection tasks (expanded from contracts)
# P          := set of candidate working periods (“clones”); each p ∈ P belongs
#               to exactly one physical vehicle v(p), with window [slot_p, end_p],
#               capacity Q_p, and per-period collection cap Ccap_p.
# I_p        := subset of tasks feasible in period p by quick envelope test
# U_p        := {1,…,K_p} possible unload copies inside period p (K_p is a small
#               bound computed from capacity/time heuristics)
#
# Parameters
# ----------
# q_i                demand (units) for task i
# [a_i, b_i]         service time window for task i (service must finish ≤ b_i)
# s_c                service duration at a client (service_client_sec)
# s_u                unload operation time at UNLOAD (unload_op_sec)
# t^p(a,b)           travel time between locations a→b, sampled at the start
#                    of period p (or at a fixed snapshot if provided)
# slot_p, end_p      start and end times of period p (slot is fixed, end is upper bound)
# Q_p                capacity for period p (vehicle capacity)
# Ccap_p             max number of client collections allowed in period p
# rest(v)            min rest between successive periods of the same vehicle v
# M_p                big-M for period p; in code: end_p − slot_p
# ρ ∈ [0,1]          optional min-load ratio at unload (min_load_ratio_at_unload)
#
# Decision variables
# ------------------
# Period activation & time:
#   z_p            ∈ {0,1}   period p is used
#   T_s_p          fixed     start time of period p (= slot_p)
#   T_e_p          ∈ ℤ       end time of period p (≤ end_p)
#   T_U_{d,p}      ∈ ℤ       time when unload copy d in period p finishes
#
# Task assignment & visit times (only defined for i ∈ I_p):
#   y_{i,p}        ∈ {0,1}   task i is served in period p
#   T_C_{i,p}      ∈ ℤ       time when service at client i starts/finishes* in p
#   L_C_{i,p}      ∈ ℤ       vehicle load *after serving* client i in p
#
# Arc/flow variables within a period p:
#   X_sC_{i,p}     ∈ {0,1}   DEPOT → client i is the first move
#   X_CC_{i,j,p}   ∈ {0,1}   client i → client j (i ≠ j)
#   X_CU_{i,d,p}   ∈ {0,1}   client i → UNLOAD copy d
#   X_UC_{d,i,p}   ∈ {0,1}   UNLOAD copy d → client i
#   X_UE_{d,p}     ∈ {0,1}   UNLOAD copy d → DEPOT (the unique final unload)
#
# (We do not keep a load variable on unload nodes; the “reset to 0” is enforced
# structurally: after any unload, the next client’s load starts from its demand.)
#
# Constraints
# -----------
# (1) Period start/end and activation
#     T_s_p = slot_p
#     T_e_p ≤ end_p
#
# (2) Start outdegree (exactly one first client if period is used)
#     Σ_{i∈I_p} X_sC_{i,p} = z_p
#
# (3) Unload balance and unique final unload
#     For each unload copy d∈U_p:
#         Σ_{i∈I_p} X_CU_{i,d,p} = Σ_{i∈I_p} X_UC_{d,i,p} + X_UE_{d,p}
#     Σ_{d∈U_p} X_UE_{d,p} = z_p
#
# (4) Client degree conservation and linking to assignment
#     For each i∈I_p:
#       (in-degree)  [X_sC_{i,p} + Σ_{j≠i} X_CC_{j,i,p} + Σ_{d} X_UC_{d,i,p}] = y_{i,p}
#       (out-degree) [Σ_{j≠i} X_CC_{i,j,p} + Σ_{d} X_CU_{i,d,p}]              = y_{i,p}
#
# (5) Per-period collection cap
#     Σ_{i∈I_p} y_{i,p} ≤ Ccap_p
#
# (6) Each task exactly once (across all periods)
#     Σ_{p ∈ P s.t. i∈I_p} y_{i,p} = 1,   ∀i∈I
#
# (7) Min rest & max periods per physical vehicle
#     For the same vehicle v, for any two periods p,q with overlapping windows
#     (or starting too close): z_p + z_q ≤ 1
#     Optionally: Σ_{p: v(p)=v} z_p ≤ MaxPeriods(v)  (if parameter given)
#
# (8) Time precedence and windows (big-M linearization)
#     If X_sC_{i,p}=1:
#        T_C_{i,p} ≥ T_s_p + t^p(DEPOT,i)
#     If X_CC_{i,j,p}=1:
#        T_C_{j,p} ≥ T_C_{i,p} + s_c + t^p(i,j) − M_p (1 − X_CC_{i,j,p})
#     If X_CU_{i,d,p}=1:
#        T_U_{d,p} ≥ T_C_{i,p} + s_c + t^p(i,UNLOAD) + s_u − M_p (1 − X_CU_{i,d,p})
#     If X_UC_{d,i,p}=1:
#        T_C_{i,p} ≥ T_U_{d,p} + t^p(UNLOAD,i) − M_p (1 − X_UC_{d,i,p})
#     If X_UE_{d,p}=1:
#        T_e_p ≥ T_U_{d,p} + t^p(UNLOAD,DEPOT) − M_p (1 − X_UE_{d,p})
#     Client time windows (enforced only if y_{i,p}=1):
#        T_C_{i,p}            ≥ a_i
#        T_C_{i,p} + s_c      ≤ b_i
#
#     (Note) Because all travel/service times are strictly non-negative, the cycle
#     of client→client precedence constraints kills subtours: a pure client cycle
#     would require T_C_i ≥ T_C_i + positive, which is infeasible unless some arc
#     is turned off. Thus no extra subtour cuts are needed.
#
# (9) Capacity with reset at unload
#     Bounds: 0 ≤ L_C_{i,p} ≤ Q_p
#     First client j after start or unload must fit:
#        L_C_{j,p} ≥ q_j − Q_p (1 − X_sC_{j,p})
#        L_C_{j,p} ≥ q_j − Q_p (1 − X_UC_{d,j,p})   ∀d
#     Client→client accumulation:
#        L_C_{j,p} ≥ L_C_{i,p} + q_j − Q_p (1 − X_CC_{i,j,p})
#     (Optional) Minimum load at unload to avoid near-empty unloads:
#        For any i,d:  if X_CU_{i,d,p}=1 then L_C_{i,p} ≥ ceil(ρ · Q_p)
#
# (10) Link usage to activation
#     y_{i,p} ≤ z_p
#
# Objective
# ---------
# Minimize total time-based travel (plus optional fixed cost per final unload):
#
#   min  Σ_p [ Σ_{i∈I_p}    t^p(DEPOT,i)   X_sC_{i,p}
#            + Σ_{i≠j∈I_p} t^p(i,j)       X_CC_{i,j,p}
#            + Σ_{i∈I_p,d} t^p(i,UNLOAD)  X_CU_{i,d,p}
#            + Σ_{d, i∈I_p} t^p(UNLOAD,i) X_UC_{d,i,p}
#            + Σ_{d}        t^p(UNLOAD,DEPOT) X_UE_{d,p}
#            + (optional) unload_fixed_penalty · Σ_d X_UE_{d,p} ]
#
# Travel times t^p(·,·) come from the time-series map via linear interpolation at
# the period’s start time slot_p (or a user-specified fixed snapshot). Service
# time s_c and unload time s_u are included in the time precedence constraints.
#
# Remarks
# -------
# • “Working periods” are the clones P; selecting z_p=1 chooses when a vehicle
#   is active. Rest and per-vehicle caps keep periods non-overlapping and bounded.
# • K_p unload copies give multiple opportunities to reset capacity; their number
#   is pre-bounded by simple capacity/time heuristics to keep the model compact.
# • The UNLOAD→DEPOT final arc X_UE forces the vehicle to finish empty at DEPOT.
# • The model is solved by CP-SAT (integer programming with SAT-style propagation),
#   using multiple CPU threads (num_workers). No GPU is used by CP-SAT.
# =============================================================================
def create_batch_weekly_routes(
    client_contracts: List[ClientContract],
    vehicle_contracts: List[VehicleContract],
    maps: Dict[int, Map],              # time→Map (arcs among {"depot","unload"}∪clients)
    service_client_sec: int = SERVICE_SECONDS,
    unload_sec: int = UNLOAD_SECONDS,
    time_grid_step_sec: int = 3600,    # candidate period start grid
    max_unload_copies_per_period: int = 8,
    unload_fixed_penalty: int = 0,     # optional small cost to discourage extra unloads/periods
    min_load_ratio_at_unload: float = 0.0,  # 0.0 to disable; try 0.3–0.6 to avoid near-empty unloads
    # model size & speed knobs
    scheduling_windows: Optional[List[Tuple[int, int]]] = None,  # allowed start windows for working periods
    fixed_snapshot_time: Optional[int] = None,                   # if set, freeze travel at this snapshot
    max_periods_per_vehicle: Optional[int] = None,               # cap number of clones per vehicle (now enforced IN MODEL)
    # solver knobs
    max_time_sec: float = 300.0,
    num_workers: int = 8,
    log_search: bool = True,
) -> List[ScheduledRoute]:

    """
    CP-SAT one-shot PD-VRPTW with per-vehicle working periods (“clones”), explicit UNLOAD nodes,
    end-of-period UNLOAD→DEPOT, capacity reset at unloads, and min rest between periods.

    NOTE: Unlike the earlier version, we DO NOT truncate candidate periods greedily.
    We build *all* feasible period candidates and then cap the number selected PER VEHICLE
    with a constraint:  sum_{p in vehicle v} z[p] ≤ max_periods_per_vehicle.
    """
    from ortools.sat.python import cp_model
    import math

    if not client_contracts or not vehicle_contracts:
        raise InfeasiblePlanError("Missing clients or vehicles.")
    ts_sorted = sorted(maps.keys())
    if not ts_sorted:
        raise InfeasiblePlanError("Empty time-series map.")
    DEPOT, UNLOAD = "depot", "unload"

    # ---------- Expand atomic pickups ----------
    tasks = _expand_tasks(client_contracts)
    I = len(tasks)
    if I == 0:
        return [ScheduledRoute(v.vehicle_id, [Location(DEPOT, 0), Location(DEPOT, 0)]) for v in vehicle_contracts]

    # ---------- Planning horizon ----------
    min_tw = min(t.tw_start for t in tasks)
    max_tw = max(t.tw_end   for t in tasks)
    max_T  = max(v.max_working_time for v in vehicle_contracts)
    horizon_start = max(0, min(min_tw, ts_sorted[0]) - max_T // 2)
    horizon_end   = max(max_tw, ts_sorted[-1]) + max_T // 2

    # ---------- Candidate start slots ----------
    def iter_slots_in_windows(grid_step: int) -> List[int]:
        if not scheduling_windows:
            grid_slots = range(horizon_start, horizon_end + 1, max(1, grid_step))
            return sorted(set(grid_slots) | set(ts_sorted))
        out = set()
        for (ws, we) in scheduling_windows:
            if we <= ws:
                continue
            # align grid inside [ws, we]
            start = ((ws + grid_step - 1) // grid_step) * grid_step
            for t in range(start, we + 1, grid_step):
                if ws <= t <= we:
                    out.add(t)
            # include snapshots that fall inside the window
            for snap in ts_sorted:
                if ws <= snap <= we:
                    out.add(snap)
        return sorted(out)

    candidate_slots_all = iter_slots_in_windows(time_grid_step_sec)

    @dataclass
    class _Period:
        pid: int
        vehicle_id: str
        slot: int
        end: int
        cap_cols: int
        Q: int

    # ---------- Build ALL feasible periods (no greedy early break) ----------
    periods: List[_Period] = []
    for v in vehicle_contracts:
        cap_cols = v.max_collections_per_working_period if v.max_collections_per_working_period > 0 else I
        for slot in candidate_slots_all:
            # must be able to finish at least UNLOAD(op)→DEPOT at the tail
            t_ud = _interp_meta(ts_sorted, maps, fixed_snapshot_time or slot, UNLOAD, DEPOT).time
            if v.max_working_time < t_ud + unload_sec:
                continue
            if scheduling_windows:
                # enforce the whole period fits in some scheduling window
                inside_any = any(ws <= slot and slot + v.max_working_time <= we
                                 for (ws, we) in scheduling_windows)
                if not inside_any:
                    continue
            periods.append(_Period(
                pid=len(periods),
                vehicle_id=v.vehicle_id,
                slot=slot,
                end=slot + v.max_working_time,
                cap_cols=cap_cols,
                Q=v.capacity,
            ))

    P = len(periods)
    if P == 0:
        raise InfeasiblePlanError("No feasible periods (check windows vs working time).")

    # ---------- Travel cache ----------
    travel_time: Dict[Tuple[int, str, str, int], int] = {}
    def TT(p: int, a: str, b: str) -> int:
        # If fixed_snapshot_time is provided, freeze at that time; else at the period slot
        t = fixed_snapshot_time or periods[p].slot
        key = (p, a, b, t)
        if key not in travel_time:
            travel_time[key] = _interp_meta(ts_sorted, maps, t, a, b).time
        return travel_time[key]

    # ---------- Period-task feasibility ----------
    period_tasks: List[List[int]] = [[] for _ in range(P)]
    feasible = [[False] * P for _ in range(I)]
    for p in range(P):
        slot, end = periods[p].slot, periods[p].end
        t_ud = TT(p, UNLOAD, DEPOT)
        for i, tsk in enumerate(tasks):
            t_sc = TT(p, DEPOT, tsk.client_id)
            earliest_arrive = slot + t_sc
            if earliest_arrive > (tsk.tw_end - service_client_sec):
                continue
            svc_start = max(earliest_arrive, tsk.tw_start)
            t_cu = TT(p, tsk.client_id, UNLOAD)
            finish = svc_start + service_client_sec + t_cu + unload_sec + t_ud
            if finish <= end:
                feasible[i][p] = True
                period_tasks[p].append(i)

    impossible = [i for i in range(I) if not any(feasible[i][p] for p in range(P))]
    if impossible:
        raise InfeasiblePlanError(
            f"{len(impossible)} collection(s) have no feasible working period. "
            f"Try adding windows that overlap client windows, denser grid, longer working time, "
            f"or increasing max_periods_per_vehicle."
        )

    # ---------- Bound unload copies per period ----------
    def bound_unloads(p: int) -> int:
        Q = periods[p].Q
        vol = sum(tasks[i].demand for i in period_tasks[p])
        need_vol = max(0, math.ceil(vol / max(1, Q)) - 1)
        # time-based conservative bound
        if period_tasks[p]:
            min_sc = min(TT(p, DEPOT, tasks[i].client_id) for i in period_tasks[p])
            min_cu = min(TT(p, tasks[i].client_id, UNLOAD) for i in period_tasks[p])
            min_uc = min(TT(p, UNLOAD, tasks[i].client_id) for i in period_tasks[p])
        else:
            min_sc = min_cu = min_uc = 0
        tail = TT(p, UNLOAD, DEPOT)
        extra = max(0, periods[p].end - periods[p].slot - (min_sc + service_client_sec + min_cu + unload_sec + tail))
        need_time = extra // max(1, (min_uc + service_client_sec + min_cu + unload_sec))
        return max(0, min(max_unload_copies_per_period, max(need_vol, need_time)))
    Kp = [bound_unloads(p) for p in range(P)]

    # ---------- Build CP-SAT model ----------
    m = cp_model.CpModel()
    def _sum_vars(arr): return sum(v for v in arr if v is not None)

    # Period activation & timing
    z  = [m.NewBoolVar(f"z_p{p}") for p in range(P)]
    T_s = [m.NewIntVar(periods[p].slot, periods[p].slot, f"T_s_p{p}") for p in range(P)]
    T_e = [m.NewIntVar(0, periods[p].end, f"T_e_p{p}") for p in range(P)]
    T_U = [[m.NewIntVar(0, periods[p].end, f"T_U{d}_p{p}") for d in range(Kp[p])] for p in range(P)]

    # Client usage, times, loads (only for tasks feasible in p)
    y   = [[None for _ in range(P)] for _ in range(I)]
    T_C = [[None for _ in range(P)] for _ in range(I)]
    L_C = [[None for _ in range(P)] for _ in range(I)]
    for p in range(P):
        for i in period_tasks[p]:
            y[i][p]   = m.NewBoolVar(f"y_i{i}_p{p}")
            T_C[i][p] = m.NewIntVar(0, periods[p].end, f"T_C_i{i}_p{p}")
            L_C[i][p] = m.NewIntVar(0, periods[p].Q,  f"L_C_i{i}_p{p}")

    # Feasible arcs (create ONLY when potentially useful)
    X_sC = [[None for _ in range(P)] for _ in range(I)]
    X_CC = [[[None for _ in range(P)] for __ in range(I)] for ___ in range(I)]
    X_CU = [[[] for _ in range(P)] for _ in range(I)]
    X_UC = [[[] for _ in range(P)] for _ in range(max(Kp) if Kp else 1)]
    X_UE = [[None for _ in range(P)] for _ in range(max(Kp) if Kp else 1)]

    for p in range(P):
        slot, end = periods[p].slot, periods[p].end
        M = end - slot  # tight Big-M

        # Depot→Client feasible?
        for i in period_tasks[p]:
            ea = slot + TT(p, DEPOT, tasks[i].client_id)
            if ea <= (tasks[i].tw_end - service_client_sec):
                svc_start = max(ea, tasks[i].tw_start)
                finish = svc_start + service_client_sec + TT(p, tasks[i].client_id, UNLOAD) + unload_sec + TT(p, UNLOAD, DEPOT)
                if finish <= end:
                    X_sC[i][p] = m.NewBoolVar(f"X_sC_i{i}_p{p}")

        # Client→Client (conservative necessary prefilter)
        for i in period_tasks[p]:
            tail = TT(p, tasks[i].client_id, UNLOAD) + unload_sec + TT(p, UNLOAD, DEPOT)
            latest_service_i = end - (service_client_sec + tail)
            if latest_service_i < tasks[i].tw_start:
                continue
            for j in period_tasks[p]:
                if i == j: continue
                min_arrive_j = latest_service_i + service_client_sec + TT(p, tasks[i].client_id, tasks[j].client_id)
                if min_arrive_j <= (tasks[j].tw_end - service_client_sec):
                    X_CC[i][j][p] = m.NewBoolVar(f"X_CC_i{i}_j{j}_p{p}")

        # C→U_d, U_d→C, U_d→E
        for i in period_tasks[p]:
            for d in range(Kp[p]):
                X_CU[i][p].append(m.NewBoolVar(f"X_CU_i{i}_U{d}_p{p}"))
        for d in range(Kp[p]):
            X_UE[d][p] = m.NewBoolVar(f"X_U{d}E_p{p}")
            for j in range(len(period_tasks[p])):
                X_UC[d][p].append(m.NewBoolVar(f"X_UC_U{d}_i{period_tasks[p][j]}_p{p}"))

    # Degree/linking + per-period cap
    for p in range(P):
        # exactly one start arc if used
        m.Add(_sum_vars([X_sC[i][p] for i in period_tasks[p]]) == z[p])

        # unload balances; exactly one end unload if used
        for d in range(Kp[p]):
            inU  = _sum_vars([X_CU[i][p][d] for i in period_tasks[p]])
            outC = _sum_vars([X_UC[d][p][idx] for idx, _i in enumerate(period_tasks[p])])
            m.Add(inU == outC + X_UE[d][p])
        if Kp[p] > 0:
            m.Add(sum(X_UE[d][p] for d in range(Kp[p])) == z[p])
        else:
            m.Add(z[p] == 0)

        # clients: in = out = y[i,p]
        for i in period_tasks[p]:
            in_i  = []
            if X_sC[i][p] is not None: in_i.append(X_sC[i][p])
            in_i += [X_CC[j][i][p] for j in period_tasks[p] if j != i and X_CC[j][i][p] is not None]
            in_i += [X_UC[d][p][period_tasks[p].index(i)] for d in range(Kp[p])]
            out_i = [X_CC[i][j][p] for j in period_tasks[p] if j != i and X_CC[i][j][p] is not None]
            out_i += [X_CU[i][p][d] for d in range(Kp[p])]
            m.Add(_sum_vars(in_i)  == y[i][p])
            m.Add(_sum_vars(out_i) == y[i][p])

        # per-period collection cap
        cap = periods[p].cap_cols
        if cap < 10**9:
            m.Add(sum(y[i][p] for i in period_tasks[p]) <= cap)

    # each task once
    for i in range(I):
        m.Add(sum(y[i][p] for p in range(P) if y[i][p] is not None) == 1)

    # group periods by vehicle
    by_vehicle: Dict[str, List[int]] = {}
    for p, per in enumerate(periods):
        by_vehicle.setdefault(per.vehicle_id, []).append(p)

    # cap number of active periods per vehicle (NEW: enforce in model, not by greedy truncation)
    if max_periods_per_vehicle is not None:
        for vid, plist in by_vehicle.items():
            m.Add(sum(z[p] for p in plist) <= int(max_periods_per_vehicle))

    # min rest between periods of same vehicle
    for vid, plist in by_vehicle.items():
        plist.sort(key=lambda pp: periods[pp].slot)
        v = next(v for v in vehicle_contracts if v.vehicle_id == vid)
        sep = v.max_working_time + v.min_rest_time_between_working_periods
        for a, p in enumerate(plist):
            for q in plist[a+1:]:
                if periods[q].slot < periods[p].slot + sep:
                    m.Add(z[p] + z[q] <= 1)
                else:
                    break

    # time precedence & windows
    for p in range(P):
        M = periods[p].end - periods[p].slot
        # S→C
        for i in period_tasks[p]:
            if X_sC[i][p] is not None:
                m.Add(T_C[i][p] >= T_s[p] + TT(p, DEPOT, tasks[i].client_id)).OnlyEnforceIf(X_sC[i][p])
        # C→C / C→U
        for i in period_tasks[p]:
            svc = service_client_sec
            for j in period_tasks[p]:
                if i == j: continue
                if X_CC[i][j][p] is not None:
                    m.Add(T_C[j][p] >= T_C[i][p] + svc + TT(p, tasks[i].client_id, tasks[j].client_id)
                          - M*(1 - X_CC[i][j][p]))
            for d in range(Kp[p]):
                m.Add(T_U[p][d] >= T_C[i][p] + svc + TT(p, tasks[i].client_id, UNLOAD) + unload_sec
                      - M * (1 - X_CU[i][p][d]))
        # U→C and final U→DEPOT
        for d in range(Kp[p]):
            for idx, j in enumerate(period_tasks[p]):
                m.Add(T_C[j][p] >= T_U[p][d] + TT(p, UNLOAD, tasks[j].client_id)
                      - M*(1 - X_UC[d][p][idx]))
            m.Add(T_e[p] >= T_U[p][d] + TT(p, UNLOAD, DEPOT) - M*(1 - X_UE[d][p]))
        # client windows
        for i in period_tasks[p]:
            m.Add(T_C[i][p] >= tasks[i].tw_start).OnlyEnforceIf(y[i][p])
            m.Add(T_C[i][p] + service_client_sec <= tasks[i].tw_end).OnlyEnforceIf(y[i][p])
        m.Add(T_e[p] <= periods[p].end)

    # capacity with resets at unload
    for p in range(P):
        Q = periods[p].Q
        # first client from start/unload
        for idx_j, j in enumerate(period_tasks[p]):
            qj = tasks[j].demand
            if X_sC[j][p] is not None:
                m.Add(L_C[j][p] >= qj - Q*(1 - X_sC[j][p]))
            for d in range(Kp[p]):
                m.Add(L_C[j][p] >= qj - Q*(1 - X_UC[d][p][idx_j]))
        # client→client accumulation
        for i in period_tasks[p]:
            for j in period_tasks[p]:
                if i == j: continue
                if X_CC[i][j][p] is not None:
                    m.Add(L_C[j][p] >= L_C[i][p] + tasks[j].demand - Q*(1 - X_CC[i][j][p]))
        # bounds
        for i in period_tasks[p]:
            m.Add(L_C[i][p] <= Q)
        # optional: min load at unload
        if min_load_ratio_at_unload > 0.0:
            min_load = max(1, math.ceil(Q * float(min_load_ratio_at_unload)))
            for i in period_tasks[p]:
                Li = L_C[i][p]
                for d in range(Kp[p]):
                    m.Add(Li >= min_load - Q*(1 - X_CU[i][p][d]))

    # link usage to period activation
    for p in range(P):
        for i in period_tasks[p]:
            m.Add(y[i][p] <= z[p])

    # objective: travel + optional unload penalties
    travel_terms = []
    for p in range(P):
        for i in period_tasks[p]:
            if X_sC[i][p] is not None:
                travel_terms.append(TT(p, DEPOT, tasks[i].client_id) * X_sC[i][p])
            for j in period_tasks[p]:
                if i == j: continue
                if X_CC[i][j][p] is not None:
                    travel_terms.append(TT(p, tasks[i].client_id, tasks[j].client_id) * X_CC[i][j][p])
            for d in range(Kp[p]):
                travel_terms.append(TT(p, tasks[i].client_id, UNLOAD) * X_CU[i][p][d])
        for d in range(Kp[p]):
            for idx, j in enumerate(period_tasks[p]):
                travel_terms.append(TT(p, UNLOAD, tasks[j].client_id) * X_UC[d][p][idx])
            # final chosen U_d → DEPOT
            travel_terms.append(TT(p, UNLOAD, DEPOT) * X_UE[d][p])
        if unload_fixed_penalty > 0:
            travel_terms.append(unload_fixed_penalty * sum(X_UE[d][p] for d in range(Kp[p])))

    m.Minimize(sum(travel_terms))

    # solve
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds   = float(max_time_sec)
    solver.parameters.num_search_workers    = int(max(1, num_workers))
    solver.parameters.random_seed = 123456789  # any fixed int
    solver.parameters.randomize_search = False  # disable internal randomization

    solver.parameters.log_search_progress   = bool(log_search)
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise InfeasiblePlanError("Infeasible under current model size/limits.")

    # extract
    routes_by_vehicle: Dict[str, List[Location]] = {v.vehicle_id: [] for v in vehicle_contracts}

    def follow_period(p: int) -> List[Tuple[str, int]]:
        seq: List[Tuple[str, int]] = [("depot", periods[p].slot)]
        first = next((i for i in period_tasks[p] if X_sC[i][p] is not None and solver.Value(X_sC[i][p]) == 1), None)
        if first is None:
            return []
        cur = ("C", first)
        while True:
            typ, idxi = cur
            if typ == "C":
                leave = solver.Value(T_C[idxi][p]) + service_client_sec
                seq.append((tasks[idxi].client_id, leave))
                # try C→C first
                moved = False
                for j in period_tasks[p]:
                    if j == idxi: continue
                    if X_CC[idxi][j][p] is not None and solver.Value(X_CC[idxi][j][p]) == 1:
                        cur = ("C", j); moved = True; break
                if moved: continue
                # else go to an unload
                for d in range(Kp[p]):
                    if solver.Value(X_CU[idxi][p][d]) == 1:
                        seq.append(("unload", int(solver.Value(T_U[p][d]))))
                        if solver.Value(X_UE[d][p]) == 1:
                            seq.append(("depot", int(solver.Value(T_e[p]))))
                            return seq
                        # go U_d → some client
                        for n2, j in enumerate(period_tasks[p]):
                            if solver.Value(X_UC[d][p][n2]) == 1:
                                cur = ("C", j); moved = True; break
                        if not moved:
                            seq.append(("depot", int(solver.Value(T_e[p]))))
                            return seq
                        break
                if not moved:
                    seq.append(("depot", int(solver.Value(T_e[p]))))
                    return seq

    for p in range(P):
        if solver.Value(z[p]) == 0:
            continue
        path = follow_period(p)
        if path:
            routes_by_vehicle[periods[p].vehicle_id].extend(Location(n, t) for n, t in path)

    out: List[ScheduledRoute] = []
    for vid, locs in routes_by_vehicle.items():
        locs.sort(key=lambda L: L.leave_at)
        out.append(ScheduledRoute(vid, locs))
    return out



# ------------------ Tiny smoke (optional) ------------------


if __name__ == "__main__":
    # import time
    # stime = time.time()
    # try:
    #     week_light_5v_30c_night_only()
    # except InfeasiblePlanError as e:
    #     print("Infeasible:", e)
    # etime = time.time()
    # print(f"Elapsed: {etime - stime:.1f} sec")

    # simple fully-connected snapshots: night faster, day slower
    def full_map(nodes, tsec):
        return Map({RouteKey(a,b): RouteMetadata(1, tsec) for a in nodes for b in nodes if a != b})

    nodes = ["depot","unload","c1","c2","c3","c4"]
    maps = {0: full_map(nodes, 120), 20_000: full_map(nodes, 300)}

    cc = [
        ClientContract("c1", [ClientContractWindow(0, 60_000, 1), ClientContractWindow(60_000, 120_000, 2)], 200),
        ClientContract("c2", [ClientContractWindow(0, 60_000, 1), ClientContractWindow(60_000, 120_000, 1)], 200),
        ClientContract("c3", [ClientContractWindow(0, 60_000, 1), ClientContractWindow(60_000, 120_000, 2)], 100),
        ClientContract("c4", [ClientContractWindow(0, 60_000, 1), ClientContractWindow(60_000, 120_000, 1)], 100),
    ]
    vc = [
        VehicleContract("v1", capacity=250, max_working_time=8*3600, min_rest_time_between_working_periods=36000, max_collections_per_working_period=4),
        VehicleContract("v2", capacity=250, max_working_time=8*3600, min_rest_time_between_working_periods=36000, max_collections_per_working_period=4),
    ]
    routes = create_batch_weekly_routes(cc, vc, maps, unload_fixed_penalty=0)
    for r in routes:
        print("==", r.vehicle_id, "==")
        for L in r.locations:
            print(f"{L.leave_at:6d}  {L.id}")