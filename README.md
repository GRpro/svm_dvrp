## Smart Waste Management Petri Net Model

### Layout

| Path | Role |
|------|------|
| `batch/` | Batch VRP solver, scheduling, train CLI, validation |
| `dynamic/` | Dynamic request insert / apply |
| `common/` | Shared datatypes |
| `swmdcvrptw/` | Petri-net model (`build_net` + `NetConfig`), tokens, `simulation_paths` |
| `input/` | Offline data-prep scripts (locations, route/client states) |
| `metric/` | OCEL metric projection helpers |
| `run_streamlit.py` | Streamlit visualizer entry |
| `run_sim_ocel.py` | Sim + OCEL export entry |
| `swmdcvrptw/sim_user.py` | CPN user callbacks / path bindings |
| `setup.py` | Shared timing/capacity constants |

### Simulation

Primary path is in-process CPN (`cpnpy`), not the historical CPN Tools socket server. Default I/O root is repo `simulate/` (clients, vehicles, partitions, model, ocel, metric).

**Prerequisites**

1. Install deps and activate the venv (see Development below). Editable `cpn-py` must be importable.
2. Prepare inputs under `simulate/` (clients, vehicles, client/route state partitions, map edges, etc.).
3. Produce pretrained batch routes (writes `simulate/model/result_batch_routes.txt`):

   ```bash
   python -m batch.train_batch_model
   ```

**OCEL run (batch → file)**

Simulates until deadlock / horizon end and writes an OCEL2 log:

```bash
python run_sim_ocel.py
# optional:
python run_sim_ocel.py --seed 0
python run_sim_ocel.py --output /tmp/run.jsonocel
python run_sim_ocel.py --fixture-root /path/to/simulate_layout
```

Default output: `simulate/ocel/run.jsonocel`.

**Streamlit visualizer (step / interactive)**

```bash
python run_streamlit.py
```

This re-execs under `python -m streamlit run` so the CPN graph component registers correctly. Uses the same `build_net(sim_user, NetConfig.from_defaults())` path as the OCEL runner. Fire transitions from the UI; Reset restores the initial marking.

**Metrics from OCEL**

Domain metrics are a `MetricBundle` projected from the OCEL (not written live during Streamlit firing). After an OCEL export:

```bash
python -m metric.all
```

That loads `simulate/ocel/run.jsonocel`, runs `project_all_metrics`, prints row counts for `drive_routes`, `vehicle_unloads`, `client_states`, `vehicle_states`, and `client_served`, then opens the Plotly vehicle-state timeline in the browser (same as `python -m metric.route_diagram`). Optional golden CSVs under `simulate/metric/` are read-only fixtures for expected overlays / legacy scripts — they are not produced by the sim itself.

In tests, the same projection is `metric.ocel_project.project_all_metrics(OcelIndex.from_ocel(...))` (see `test/e2e/runner.py`).

Historical PyCPN socket bridge code lives under `legacy/` (not used by the in-process path). Root `*.cpn` models are archives only.

### Dynamic algorithm

The `dynamic_algorithm` page admits on-demand client requests into the live plan and tries to splice them into `main.CurrentRoutes`. Timed wait tokens already in flight can still advance; new hops and list writers cannot while the plan is frozen. The solver seam is `NetConfig.dynamic_algorithm`: `handle` plans insertions; `apply` commits or rejects them. Production wraps `dynamic/routes_dynamic.py`; tests inject stubs.

This section is a reference for the page (Accept, Handle, Apply, Skip, RetryUnable) plus the concurrency model that makes the Handle / Apply split necessary.

#### Request lifecycle

```mermaid
flowchart TD
  CR[main.ClientRequest] --> Accept
  Accept -->|"attempt = 1"| IP[dynamic_algorithm.InProgress]
  IP -->|"attempt ≤ 3 + CurrentRoutes live"| Handle[DynamicRequestHandle]
  IP -->|"attempt > 3 + CurrentRoutes live"| Skip
  Handle -->|updates| Pend[PendingCurrentRoutes + timed RouteUpdateGroup]
  Handle -->|no insertion| CRRestore[CurrentRoutes restored immediately]
  Handle --> Ign[IgnoredUnableToHandle]
  Pend --> Apply[ApplyRouteUpdate]
  Apply -->|OCC ok| CRCommit[CurrentRoutes replaced, versions +1]
  Apply -->|OCC / anchor fail| IP
  Ign -->|"dynamic_retry_enabled"| Retry[RetryUnable]
  Retry --> IP
  Skip --> Dump[IgnoredAttemptsExceeded]
```

**Accept.** Guarded by `dynamic_enabled` and a dedup over `metrics.HandledDynamicRequests` (same client, later or equal `r_time` is rejected). Copies the client request onto `InProgress` as `(request, attempt=1)` and puts the original token back on `main.ClientRequest`. Does not touch `CurrentRoutes`, so Accept can fire during a freeze.

**DynamicRequestHandle.** Consumes one `InProgress` request (`attempt ≤ 3`), the untimed `CurrentRoutes` list, and `Map`. Calls `dynamic_algorithm.handle`. Solver / planning time is `NetConfig.dynamic_handle_delay` (default 120 sim seconds), not travel time: Handle’s `transition_delay` and the **timed** `RouteUpdateGroup` keep Apply disabled until that time elapses. Freeze is visible as soon as Handle has taken the list — before Apply runs.

- **Updates path.** Deposits the consumed list on `PendingCurrentRoutes` and the timed `RouteUpdateGroup` (insertions + `expected_version` per vehicle + related requests). Does **not** restore `CurrentRoutes`.
- **Ignore path.** Restores the same `CurrentRoutes` token immediately, deposits the request on `IgnoredUnableToHandle` with `attempt + 1`, and never occupies Pending.

**ApplyRouteUpdate.** Untimed (`transition_delay=0`). Consumes Pending + the ready `RouteUpdateGroup` and calls `dynamic_algorithm.apply`. Success replaces `CurrentRoutes` with the patched list (each updated vehicle `version + 1`) and returns no retries. Failure leaves the snapshot routes unchanged, unfreezes them back onto `CurrentRoutes`, and re-queues related requests on `InProgress` with `attempt + 1`.

**Skip.** When `attempt > 3`, moves the request to `IgnoredAttemptsExceeded`. It binds `CurrentRoutes` only to put the list back (no edit), so Skip is disabled while the list is frozen.

**RetryUnable.** When `dynamic_retry_enabled` (default off; e2e “single ignore” leaves it off), moves `IgnoredUnableToHandle` back to `InProgress` so the attempt counter can climb to Skip. Does not need `CurrentRoutes`.

Scheduler: `StartRun` deposits `DynamicKick`; `DynamicPeriod` enables `main.DynamicRequestEnabled` for Accept and schedules disable at horizon.

#### Why Handle and Apply are separate

Planning and commit are different durations and different failure modes.

1. **Planning takes sim time.** Insertion search is modeled as Handle’s delay. The list is frozen at fire time; the timed `RouteUpdateGroup` becomes ready only after `dynamic_handle_delay`. That marking — “plan exists, not yet committed” — is first-class.
2. **Commit must be an attempt.** `handle` does not mutate routes; it emits a `RouteUpdateGroup` with optimistic `expected_version` and an `after_location` anchor. `apply` is a separate atomic transaction: all updates commit, or none do and every related request is retried. That is why Apply is “try to update,” not “write the plan.”
3. **The live list is a mutex.** `CurrentRoutes` is a single untimed list token. Every transition that binds it (Drive, Serve, Unload, Park, StartRoute, Handle, Skip) must hold it. Splitting Handle from Apply freezes that mutex for the whole planning+commit window without freezing timed vehicle tokens that do not need the list.

A one-transition “solve-and-write” would either (a) hide the list inside an invisible delay, so SSA cannot state a freeze invariant, or (b) leave the list live while the solver runs, so a new Drive could start on a snapshot the plan is already stale relative to. The two-stage page makes the freeze a place (`PendingCurrentRoutes`) and the commit a second transition.

#### Concurrency model

**Tokens.**

| Place | Color / timing | Role |
|-------|----------------|------|
| `main.CurrentRoutes` | untimed `VEHICLE_ROUTES` (one list token) | Live plan. Empty list token `[[]]` is distinct from no token. |
| `PendingCurrentRoutes` | untimed `VEHICLE_ROUTES` | Frozen snapshot while Apply is pending. |
| `RouteUpdateGroup` | **timed** record | Planned patch; not enabled for Apply until `dynamic_handle_delay` elapses. |
| `InProgress` | timed `(CLIENT_REQUEST × attempt)` | Requests waiting to be handled, skipped, or retried after a failed apply. |
| execute_route `Driving` / `Serving` / `Unloading` / `Waiting` / `Depot` | timed `VEHICLE_ROUTE` | Per-vehicle execution. Independent of the list token. |

**Freeze invariant.** If `PendingCurrentRoutes` holds a snapshot, then `CurrentRoutes` has no live list (empty or absent) and `execute_route.Drive` is not enabled. SSA checks this on every reachable marking (`test/ssa/invariants.py`, `test/ssa/test_dynamic_race.py`).

**What may run during freeze.**

- **Blocked** (need the list token): `Drive`, `Serve`, `Unload`, `Park`, `StartRoute`, `DynamicRequestHandle`, `Skip`.
- **Allowed:** timed waits already in flight (`WaitAtClient`, `WaitAtUnload`, `WaitAtDepot`), `Accept`, `RetryUnable`, metric/scheduler transitions that do not bind `CurrentRoutes`.

So a vehicle already on `Serving` can finish waiting; a vehicle on `Waiting` cannot start a new hop until Apply restores the list. Serve/Unload also bind `CurrentRoutes`, so they cannot upsert the live plan during freeze either — the snapshot Apply sees is the Handle-time list, not a list mutated by concurrent service.

**Optimistic concurrency (OCC).** Each `VehicleRouteUpdate` carries `expected_version` from the Handle snapshot. Apply rejects the whole group if any vehicle is missing, any version differs, or any `after_location` anchor is gone. On reject, routes are unchanged and requests return to `InProgress`. On success, versions increment so a replay of the same group cannot apply twice.

Under the current freeze, execute_route cannot bump `CurrentRoutes` versions while Pending is occupied — those writers are disabled. OCC is still the apply contract: it makes Apply an attempt, it is what SSA seeds in the stale-Pending world (`test_d2_ae3_stale_version_retries_and_leaves_routes_unchanged`), and it remains correct if a later writer is added inside the freeze window.

**Formal core (enabling sketch).** Let \(M\) be a marking, \(C\) the `CurrentRoutes` list token, \(P\) the Pending snapshot, \(U\) a ready `RouteUpdateGroup` token, \(d\) an `InProgress` request with attempt \(a\).

- Accept enabled when `dynamic_enabled`, `DynamicRequestEnabled` is marked, a `ClientRequest` is present, and dedup passes — independent of \(C\).
- Handle enabled when \(C\) is present, \(a \le 3\), and `Map` is present. Firing removes \(C\). If `handle` returns updates: \(P \gets C\), timed \(U\) is deposited, \(C\) absent. Else \(C\) is restored and the request goes to `IgnoredUnableToHandle`.
- Apply enabled when \(P\) and ready \(U\) are present (clock \(\ge\) token time). Success: \(C \gets \mathrm{apply}(P,U)\), \(P\) empty. Failure: \(C \gets P\), \(P\) empty, related requests to `InProgress` with \(a{+}1\).
- Skip enabled when \(C\) is present and \(a > 3\).
- Invariant: \(P \neq \emptyset \implies C\) is not a live list \(\land\) Drive \(\notin\) enabled\((M)\).

Glossary names for these places and the freeze live in `CONCEPTS.md`. Executable checks: `test/ssa/test_dynamic_race.py`, `test/test_mtdvrptw_current_routes.py`, `test/e2e/test_dynamic_accept_refill.py`, `test/e2e/test_dynamic_ignore_and_skip.py`.

### Input data scripts

Each script accepts path flags (defaults match conventional repo filenames). Run from the repo root:

```bash
python -m input.locations_load --input "SWM bins.kml" --output locations.csv
python -m input.route_states_download --input locations.csv --output route_states.csv
python -m input.route_states_partition --input route_states.csv --output-dir simulate
python -m input.route_states_sample --input route_states.txt --output route_states_sampled.txt
python -m input.client_states_generate --locations locations.csv --contracts simulate/inputs/client_contracts.csv --output client_states.csv
python -m input.client_states_partition --input client_states.csv --output-dir simulate
```

### Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

git config --global core.autocrlf input
```

Run tests from the repo root:

```bash
# All tests (unit + e2e + SSA)
python -m pytest test/

# E2E only
python -m pytest test/e2e/

# Net correctness / state-space properties (full topology + cpnpy only).
# Simulation (ocel_simu) runs a mini net to deadlock in priority order.
# SSA (StateSpaceAnalyzer) explores all best-priority interleavings to deadlock
# from a seeded start marking — not a scripted fire/step harness.
python -m pytest test/ssa/
```



TODO
Code cleanup and interfaces declaration

Sensor configs? which clients can report
