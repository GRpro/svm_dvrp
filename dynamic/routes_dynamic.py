# --- Core Data Types ---
from copy import deepcopy
from typing import List, Dict, Optional

from common.datatype import (
    APPLY_FAIL_LOST_ANCHOR,
    APPLY_FAIL_MISSING_VEHICLE,
    APPLY_FAIL_VERSION_MISMATCH,
    Location,
    VehicleRoute,
    RouteUpdateGroup,
    VehicleRouteUpdate,
    VehicleRoutes,
    Map,
    RouteUpdateResult,
    DynamicClientRequest,
    DynamicClientRequests,
)


def handle_dynamic_request(requests: DynamicClientRequests, routes: VehicleRoutes, map: Map) -> Optional[
    RouteUpdateGroup]:
    """
    Plan atomic insertions of dynamic client requests into existing vehicle routes.

    High level
    ----------
    Consumes a batch of time-stamped client requests and a snapshot of planned
    vehicle routes. For each request, the method picks the cheapest feasible
    insertion point (by added travel distance) among all vehicles and all
    intra-trip edges (between two consecutive locations that belong to the same
    trip delimited by "depot"). It computes the time shift ("delay") induced by
    the insertion and propagates that delay to downstream, non-depot locations
    within the same trip. After all requests are placed, it returns a single
    `RouteUpdateGroup` that must be applied atomically.

    Atomicity & concurrency
    -----------------------
    - The method does **not** mutate `routes`; it builds per-vehicle tentative
      "partial routes" and finally emits an atomic `RouteUpdateGroup`.
    - Each `VehicleRouteUpdate` carries `expected_version` (optimistic
      concurrency). Apply all updates as a single transaction; if any version
      check fails, reject the whole group.
    - Updates are expressed as "replace tail after X": (`after_location`,
      `updated_locations`). This makes server-side application deterministic.

    Inputs
    ------
    requests : ClientRequests
        A collection of client requests `(c_id, r_time, overflow)`. Requests are
        processed in ascending `r_time`.
    routes : VehicleRoutes
        Planned routes (one per vehicle). Each route has:
        - `state.current_location` (the vehicle's current location)
        - `locations` (future locations; multiple trips separated by "depot")
        - `version` (for OCC).
    map : Map
        A metric provider with `lookup(from_id, to_id)` -> object holding:
        - `time`: drive time (same unit as `leave_at`)
        - `distance`: drive distance.
        If any of the three lookups for a candidate edge is missing, that
        candidate is skipped.

    Output
    ------
    RouteUpdateGroup | None
        - `RouteUpdateGroup(updates=[...], related_requests=requests.client_requests)`
          if at least one insertion is produced.
        - `None` if there are no vehicles, no requests, or no feasible insertions.

    Cost model & feasibility
    ------------------------
    - The method considers **only** insertions between consecutive non-identical
      locations within the same trip bounded by "depot".
    - For edge (A -> B), inserting request R between A and B is feasible if
      all three lookups exist: A->R, R->B, A->B.
    - Incremental distance cost:
        cost = dist(A->R) + dist(R->B) - dist(A->B)
      The candidate with the **lowest** cost wins.
    - Induced delay within the trip (time propagation):
        delay = max(0, time(A->R) + time(R->B) - time(A->B))
      `leave_at` for the inserted request is `A.leave_at + time(A->R)`.
      The `delay` is added to each downstream, non-depot location up to (but not
      including) the next "depot". Depots are not delayed.

    Determinism
    -----------
    - Requests are processed in `r_time` order.
    - Vehicles are iterated in the order given by `routes.vehicle_routes`.
    - Tie-breaking is implicit: first candidate found with strictly smaller
      `best_cost` is chosen. When costs are equal, the earlier discovered
      candidate (by vehicle/index order) is retained.

    Grouping into updates
    ---------------------
    - Multiple requests can land on the same vehicle and even the same trip.
    - For each vehicle that received one or more insertions, we compute the
      earliest modified edge index and produce a single `VehicleRouteUpdate`:
        * `after_location` = the original location at that earliest index
          from the vehicle's **original** future route (not the partial one).
        * `updated_locations` = the new tail **after** that location from the
          final partial route (contains inserted request nodes and any adjusted
          `leave_at`s).
        * `expected_version` = `vehicle.version`.
      This "replace tail after X" form is idempotent and minimizes payload.

    Complexity
    ----------
    Let:
      V = number of vehicles,
      L = average #future locations per vehicle,
      R = number of requests,
      D = average #depot delimiters per route (trips).
    The worst-case complexity is O(R * V * L), with a small constant for depot
    segmentation and three `map.lookup` calls per candidate edge.

    Edge cases & safeguards
    -----------------------
    - Returns None if there are no vehicles or no requests.
    - Skips candidates with missing map metrics (A->R, R->B, or A->B).
    - Does not consider capacity, service time at client, or max-trip constraints.
    - Does not reorder trips nor cross depot boundaries when propagating delays.
    - `overflow` is not yet used for prioritization; requests are strictly sorted
      by `r_time`.
    - `leave_at` is assumed to be consistent and monotonic within trips.

    Contract (pre/post)
    -------------------
    Pre:
      - Route snapshots and `leave_at` timestamps reflect a consistent plan.
      - `map` returns non-negative times/distances; units match `leave_at`.
    Post:
      - For each updated vehicle, the route between two adjacent depots may
        include new client nodes and time-shifted `leave_at`s for non-depot
        nodes after the insertion point.
      - Depots remain time anchors (no delay applied to them).
      - The returned group is safe to apply atomically with OCC.
    """

    route_dict = {vr.id(): vr for vr in routes.vehicle_routes}
    vehicles = list(route_dict.values())
    if not vehicles or not requests.client_requests:
        return None

    sorted_requests = sorted(requests.client_requests, key=lambda r: r.client_request.r_time)
    partial_routes: Dict[str, List[Location]] = {}
    insert_indices: Dict[str, int] = {}

    for req in sorted_requests:
        best_vehicle = None
        best_insert_index = None
        best_cost = float("inf")
        best_leave_at = 0
        best_delay = 0

        dynamic_req = req
        req = dynamic_req.client_request

        for vehicle in vehicles:
            base_locs = partial_routes.get(vehicle.id(), vehicle.future_locs())
            if len(base_locs) <= 1:
                continue
            depot_indices = [i for i, loc in enumerate(base_locs) if loc.id == "depot"]

            for d in range(len(depot_indices)):
                trip_start = depot_indices[d - 1] + 1 if d > 0 else 0
                trip_end = depot_indices[d]

                for i in range(trip_start, trip_end):
                    if i + 1 >= len(base_locs):
                        continue
                    loc_from = base_locs[i]
                    loc_to = base_locs[i + 1]

                    to_req_meta = map.lookup(loc_from.id, req.c_id)
                    from_req_meta = map.lookup(req.c_id, loc_to.id)
                    direct_meta = map.lookup(loc_from.id, loc_to.id)

                    if not to_req_meta or not from_req_meta or not direct_meta:
                        continue

                    added_time = max(0, to_req_meta.time + from_req_meta.time - direct_meta.time)
                    total_cost = to_req_meta.distance + from_req_meta.distance

                    if total_cost < best_cost:
                        best_vehicle = vehicle
                        best_insert_index = i
                        best_cost = total_cost
                        best_leave_at = loc_from.leave_at + to_req_meta.time
                        best_delay = added_time

        if best_vehicle is not None:
            current_locs = partial_routes.get(best_vehicle.id(), best_vehicle.future_locs())
            insert_index = best_insert_index
            depot_index_after = next(
                (j for j in range(insert_index + 1, len(current_locs)) if current_locs[j].id == "depot"),
                len(current_locs))

            insert_location = Location(id=req.c_id, leave_at=best_leave_at)

            updated = []
            for i, loc in enumerate(current_locs):
                if i <= insert_index:
                    updated.append(loc)
                elif i == insert_index + 1:
                    updated.append(insert_location)
                    if loc.id != "depot":
                        updated.append(Location(id=loc.id, leave_at=loc.leave_at + best_delay))
                    else:
                        updated.append(loc)
                elif i > insert_index + 1 and i < depot_index_after and loc.id != "depot":
                    updated.append(Location(id=loc.id, leave_at=loc.leave_at + best_delay))
                else:
                    updated.append(loc)

            partial_routes[best_vehicle.id()] = updated
            if best_vehicle.id() in insert_indices:
                insert_indices[best_vehicle.id()] = min(insert_index, insert_indices[best_vehicle.id()])
            else:
                insert_indices[best_vehicle.id()] = insert_index

    if not partial_routes:
        return None

    updates = []
    for vid, locs in partial_routes.items():
        vehicle = route_dict[vid]
        from_loc_idx = insert_indices.get(vid, 0)
        from_loc = vehicle.future_locs()[from_loc_idx]
        update = VehicleRouteUpdate(
            id=vid,
            after_location=from_loc,
            updated_locations=locs[from_loc_idx + 1:],
            expected_version=vehicle.version
        )
        updates.append(update)

    return RouteUpdateGroup(
        updates=updates,
        related_requests=requests.client_requests
    )


# def handle_dynamic_request(self, requests: ClientRequests, routes: VehicleRoutes, map: Map) -> List[
#     RouteUpdateGroup]:
#     route_dict = {vr.id(): vr for vr in routes.vehicle_routes}
#     vehicles = list(route_dict.values())
#     update_groups: List[RouteUpdateGroup] = []
#     if not vehicles or not requests.client_requests:
#         return []
#
#     assigned_requests: Dict[str, List[VehicleRouteUpdate]] = {}
#     sorted_requests = sorted(requests.client_requests, key=lambda r: r.r_time)
#
#     for req in sorted_requests:
#         best_vehicle = None
#         best_insert_index = None
#         best_cost = float("inf")
#         best_leave_at = 0
#         best_delay = 0
#
#         for vehicle in vehicles:
#             route_locs = vehicle.future_locs()
#             depot_indices = [i for i, loc in enumerate(route_locs) if loc.id == "depot"]
#
#             for d in range(len(depot_indices)):
#                 trip_start = depot_indices[d - 1] + 1 if d > 0 else 0
#                 trip_end = depot_indices[d]
#
#                 for i in range(trip_start, trip_end):
#                     if i + 1 >= len(route_locs):
#                         continue
#                     loc_from = route_locs[i]
#                     loc_to = route_locs[i + 1]
#
#                     to_req_meta = map.lookup(loc_from.id, req.c_id)
#                     from_req_meta = map.lookup(req.c_id, loc_to.id)
#                     direct_meta = map.lookup(loc_from.id, loc_to.id)
#
#                     if not to_req_meta or not from_req_meta or not direct_meta:
#                         continue
#
#                     added_time = max(0, to_req_meta.time + from_req_meta.time - direct_meta.time)
#                     total_cost = to_req_meta.distance + from_req_meta.distance
#
#                     if total_cost < best_cost:
#                         best_vehicle = vehicle
#                         best_insert_index = i
#                         best_cost = total_cost
#                         best_leave_at = loc_from.leave_at + to_req_meta.time
#                         best_delay = added_time
#
#         if best_vehicle is not None:
#             insert_location = Location(id=req.c_id, leave_at=best_leave_at)
#             route_locs = best_vehicle.future_locs()
#             insert_index = best_insert_index
#             depot_index_after = next(
#                 (j for j in range(insert_index + 1, len(route_locs)) if route_locs[j].id == "depot"),
#                 len(route_locs))
#
#             updated_locations = []
#             for i, loc in enumerate(route_locs):
#                 if i == insert_index:
#                     updated_locations.append(insert_location)
#                 elif i > insert_index and i < depot_index_after and loc.id != "depot":
#                     # increase time until next depot by added delay
#                     updated_locations.append(Location(id=loc.id, leave_at=loc.leave_at + best_delay))
#                 elif i > insert_index:
#                     # don't increase time after first depot after updated trip
#                     updated_locations.append(loc)
#
#             update = VehicleRouteUpdate(
#                 id=best_vehicle.id(),
#                 after_location=route_locs[insert_index],
#                 updated_locations=updated_locations,
#                 expected_version=best_vehicle.version
#             )
#             assigned_requests.setdefault(best_vehicle.id(), []).append(update)
#
#     for vid, updates in assigned_requests.items():
#         update_groups.append(RouteUpdateGroup(
#             updates=updates,
#             related_requests=requests.client_requests
#         ))
#     return update_groups

def _is_current_anchor(route: VehicleRoute, after_location: Location) -> bool:
    current = route.loc()
    return (
        after_location.id == current.id
        and after_location.leave_at == current.leave_at
    )


def _future_anchor_index(route: VehicleRoute, after_location: Location) -> Optional[int]:
    for i, loc in enumerate(route.future_locs()):
        if loc.id == after_location.id and loc.leave_at == after_location.leave_at:
            return i
    return None


def apply_route_update(routes: VehicleRoutes, group: RouteUpdateGroup) -> RouteUpdateResult:
    """
        Apply an atomic set of route updates produced by `handle_dynamic_request`.

        High level
        ----------
        This method attempts to apply a `RouteUpdateGroup` (one or more
        `VehicleRouteUpdate`s bundled atomically) onto the given `VehicleRoutes`.
        Updates succeed only if *all* preconditions hold:
          - The target vehicle exists in `routes`,
          - The route's `version` matches `expected_version` (optimistic concurrency),
          - The `after_location` anchor matches current `loc` (`id`+`leave_at`)
            or a remaining stop (`id`+`leave_at`).
        If all checks pass, the group is applied in full. If *any* check fails, the
        group is rejected as a whole and the related client requests are returned
        for retry.

        Inputs
        ------
        routes : VehicleRoutes
            Snapshot of planned routes at the moment of application. This object
            is not mutated; the method deep-copies routes internally.
        group : RouteUpdateGroup
            Bundle of updates from `handle_dynamic_request`:
            - Each update specifies:
                * `id`: target vehicle id,
                * `after_location`: anchor node in the original route,
                * `updated_locations`: replacement list for the tail segment
                  after the anchor,
                * `expected_version`: OCC guard.
            - `related_requests`: the client requests that triggered the update.

        Output
        ------
        RouteUpdateResult
            - `vehicle_routes`: updated copy of routes (with increments to
              `version` on each updated vehicle if applied).
            - `retried_requests`: list of client requests that must be retried.
              Empty if the group was successfully applied. Contains the full
              `group.related_requests` if the group was rejected.

        Semantics
        ---------
        - **Atomic group semantics**:
            * If *all* updates pass existence + version checks, the method applies
              every update and returns success (no retried requests).
            * If *any* update fails, **no update is applied** and *all* requests
              are scheduled for retry.
        - **Anchor replacement**:
            * If `after_location` matches the vehicle's current location
              (id and `leave_at`), the entire future list is replaced by
              `updated_locations`.
            * Otherwise the tail *after* the first future location with that
              id is replaced wholesale by `updated_locations`.
            * The `after_location` itself is not modified.
        - **Concurrency control**:
            * The `expected_version` of each update is checked against the current
              `route.version`. Only exact matches are accepted.
            * Upon success, the route’s version is incremented by +1.
        - **Idempotence**:
            * If the same update is replayed on the same version, it fails due to
              mismatched version. This prevents double-application.

        Contract (pre/post)
        -------------------
        Pre:
          - `group` was generated against a consistent snapshot of `routes`.
          - `after_location` identifiers refer to actual location ids in that
            snapshot.
        Post (success path):
          - Each updated vehicle route has its tail replaced exactly once.
          - The `version` of each updated route is incremented.
          - `retried_requests` is empty.
        Post (failure path):
          - No modifications are made to `updated_routes`.
          - `retried_requests` = `group.related_requests`.

        Failure modes
        -------------
        - Missing vehicle id in `routes`: whole group rejected.
        - Version mismatch on any vehicle: whole group rejected.
        - Missing `after_location` in a vehicle route: whole group rejected.
        - Raises `StopIteration` if the `after_location` is present in the route
          but not found during index lookup (should be prevented by pre-check).

        Complexity
        ----------
        O(U * L), where:
          - U = number of updates in the group,
          - L = average length of a vehicle’s future locations
        (to search for `after_location`).

        """
    updated_routes = deepcopy(routes.vehicle_routes)
    retried_requests = []
    fail_reason: Optional[str] = None

    id_to_route: Dict[str, VehicleRoute] = {vr.id(): vr for vr in updated_routes}

    group_applied = True

    for update in group.updates:
        route = id_to_route.get(update.id)
        if not route:
            fail_reason = APPLY_FAIL_MISSING_VEHICLE
            group_applied = False
            break
        # Version check
        if route.version != update.expected_version:
            print(f"Version mismatch for vehicle {update.id}: expected {update.expected_version}, found {route.version}")
            fail_reason = APPLY_FAIL_VERSION_MISMATCH
            group_applied = False
            break
        # Location existence check: current (id+leave_at) or a future id+leave_at.
        if not _is_current_anchor(route, update.after_location) and (
            _future_anchor_index(route, update.after_location) is None
        ):
            print(f"After location {update.after_location.id} not found in vehicle {update.id}'s route")
            fail_reason = APPLY_FAIL_LOST_ANCHOR
            group_applied = False
            break

    if group_applied:
        for update in group.updates:
            route = id_to_route[update.id]
            if _is_current_anchor(route, update.after_location):
                print(
                    f"Applying update to vehicle {update.id} after current "
                    f"{update.after_location.id}"
                )
                route.locations.locations[:] = update.updated_locations
            else:
                index = _future_anchor_index(route, update.after_location)
                print(
                    f"Applying update to vehicle {update.id} after location "
                    f"{update.after_location.id} at index {index}"
                )
                route.locations.locations[index + 1 :] = update.updated_locations
            route.version += 1
    else:
        retried_requests.extend([DynamicClientRequest(r.client_request, r.attempt + 1) for r in group.related_requests])

    return RouteUpdateResult(
        vehicle_routes=VehicleRoutes(updated_routes),
        retried_requests=retried_requests,
        fail_reason=fail_reason,
    )
