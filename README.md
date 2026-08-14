## Smart Waste Management Petri Net Model

### Layout

| Path | Role                                                                    |
|------|-------------------------------------------------------------------------|
| `batch/` | Batch VRP solver, scheduling, train CLI, validation                     |
| `dynamic/` | Dynamic request insert / apply                                          |
| `common/` | Shared datatypes                                                        |
| `swmdcvrptw/` | Petri-net model (`build_net` + `NetConfig`), `run_config`, tokens, `simulation_paths` |
| `input/` | Offline data-prep scripts (locations, route/client states)              |
| `metric/` | OCEL metric projection helpers                                          |
| `routes_config/` | Batch-train contracts (inputs)                                          |
| `simulate/` | Default full simulation run root                                        |
| `simulate_mini/` | One-vehicle sample run root                                             |
| `experiments/` | Extra `--root` folders; each folder has its own README                  |
| `run_streamlit.py` | Streamlit visualizer simulator                                          |
| `run_sim_ocel.py` | Batch simulator, which produces OCEL file                               |
| `swmdcvrptw/sim_user.py` | CPN user callbacks / path bindings                                      |

### Running experiments

This repo is an in-process Colored Petri Net (CPN) model of a multi-trip dynamic CVRP with time windows (MTDVRPTW) for smart waste collection. You prepare a **run root** (fleet, clients, timed maps, pretrained routes), simulate either interactively (Streamlit) or to an OCEL log (batch), then project and analyze metrics from that log.

Default sample walkthrough uses `simulate_mini/` (one vehicle). The same steps apply to `simulate/` or any custom folder with the same layout. Operator CLIs take `--root`; they do **not** read environment variables for the run folder. Use a shell variable so every command stays consistent:

```bash
export SIMULATION_ROOT=simulate_mini
```

#### 1. Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

git clone -b add_features https://github.com/GRpro/cpn-py.git ../cpn-py
pip install -e ../cpn-py
```

Editable `cpn-py` must be importable from the **`add_features`** branch (adjust the clone path if you keep the sibling elsewhere). See also Development below for tests.

#### 2. Create / prepare the run root

Set `SIMULATION_ROOT` (above). `simulate_mini` already contains clients, vehicles, partitions, and often pretrained `model/` artifacts — walk the steps below so you know what each file is for; re-training is optional when `model/` is already populated.

Under `$SIMULATION_ROOT` you need:

| Path | Role |
|------|------|
| `clients.txt`, `vehicles.txt` | Fleet / client init |
| `route_states_partitions.txt`, `route_states_<p>.txt` | Timed map partitions |
| `client_states_partitions.txt`, `client_states_<p>.txt` | Timed client-state partitions |
| `model/result_batch_routes.txt` | Pretrained batch routes |
| `model/metric_vehicle_states_expected.csv` | Expected vehicle-state overlay (from train) |
| `metric/run.jsonocel` | Written later by batch simulation |

Batch-train **contracts** live in repo-root `routes_config/` (not under the run root).

##### 2.1 Craft or train routes

Train (reads `routes_config/` + repo location/map inputs; writes under the run root):

```bash
python -m batch.train_batch_model --root "$SIMULATION_ROOT"
```

Outputs:

- `$SIMULATION_ROOT/model/result_batch_routes.txt`
- `$SIMULATION_ROOT/model/metric_vehicle_states_expected.csv`

You may also craft `result_batch_routes.txt` by hand; training (or any write path that calls validation) checks **valid routes**:

- Non-decreasing timestamps per vehicle
- Each working period shaped `depot … unload depot`
- Per-period max working time, min rest between periods, max collections
- Capacity between unloads and no empty unloads (optional min load ratio)
- Client time windows; optional scheduling windows
- Service-time floors before client / unload stops

Invalid routes raise `RouteValidationError` with details (`batch/validation.py`).

##### 2.2 Configure the run (`config.py`)

Every run root **must** ship `<root>/config.py` with:

```python
def build_config(paths: SimulationPaths) -> NetConfig: ...
```

OCEL and Streamlit load that factory after resolving `--root` (there is no CLI `--dynamic`). Knobs including `dynamic_enabled`, horizon, algorithms, and capacity/sensor defaults live on the returned `NetConfig`.

Repo samples:

- `simulate/config.py` — week-scale horizon, `dynamic_enabled=False`
- `simulate_mini/config.py` — short horizon, `dynamic_enabled=True`, admit window closes at `4000` (showcase; see `simulate_mini/README.md`)

```bash
python run_sim_ocel.py --root "$SIMULATION_ROOT"
python run_streamlit.py --root "$SIMULATION_ROOT"
```

On `simulate_mini`, that factory is meant to produce both an `inserted` and a `planner_ignored` row in `metric_dynamic_requests.csv` after `metric.ocel_project` (plus planned `c1`/`c2` serves). For a **custom solver**, implement `DynamicAlgorithm` (`handle` / `apply`) as in `swmdcvrptw/algorithms.py`, then return it from `build_config`:

```python
return NetConfig.from_defaults(
    batch_routes_path=paths.batch_routes(),
    dynamic_enabled=True,
    dynamic_algorithm=MyAlgorithm(),
)
```

Lifecycle (Accept → Handle → Apply / Skip) is documented under **Dynamic algorithm** below.

##### 2.3 Other `NetConfig` parameters

Runners call `load_build_config(paths)` → your `build_config`. Override knobs in that factory (or in tests via `NetConfig` / `from_defaults` kwargs):

| Knob | Default (approx.) | Meaning |
|------|-------------------|---------|
| `horizon_seconds` | 604800 (1 week) | Sim end (`CompleteHorizon`) |
| `dynamic_enabled` | `False` | On-demand Accept / Measure |
| `dynamic_enable_at` | 0 | Accept/Measure window start (sim seconds from `StartRun`) |
| `dynamic_disable_at` | `horizon_seconds` | Accept/Measure window end (half-open); must satisfy `0 ≤ enable_at < disable_at ≤ horizon` (empty window `0==0` only when `horizon_seconds==0`) |
| `dynamic_handle_delay` | 120 | Sim seconds of Handle planning delay |
| `dynamic_max_attempts` | 3 | Max OCC Handle attempts before Skip |
| `vehicle_cap_max` / `client_cap_full` / `client_cap_overflow` | 20000 / 4000 / 5000 | Capacity thresholds |
| `service_seconds` / `unload_seconds` | 180 / 360 | Service durations |
| `sensor_measure_period` | 3600 | Sensor cadence |

Transition priorities (`P_HIGH_*` / `P_NORMAL` / `P_LOW`) are module constants in `mtdvrptw.py`, not NetConfig fields.

##### 2.4 Prepare `clients.txt` and `vehicles.txt`

CPN-Tools-style timed multiset lines. Example from `simulate_mini`:

```text
# clients.txt
1`"c1"@0
1`"c2"@0
1`"c3"@0

# vehicles.txt
1`"v1"@0
```

`simulate_mini` is a dynamic outcome showcase: planned serves for `c1`/`c2`, refill so Measure emits for `c1` (insert) and `c3` (planner ignore). Its `config.py` enables dynamic mode with a short admit window so `metric.ocel_project` should write **one** `inserted` and **one** `planner_ignored` row (see `simulate_mini/README.md`).

##### 2.5 Client-state partitions

Need `client_states_partitions.txt` plus `client_states_<p>.txt` for each partition id. Craft manually (mirror `simulate_mini`) or use `input/`:

```bash
# Optional pipeline (paths are examples — point --output-dir at "$SIMULATION_ROOT")
python -m input.locations_load --input "SWM bins.kml" --output locations.csv
python -m input.client_states_generate \
  --locations locations.csv \
  --contracts routes_config/client_contracts.csv \
  --output client_states.csv
python -m input.client_states_partition --input client_states.csv --output-dir "$SIMULATION_ROOT"
```

Prefer `--contracts routes_config/client_contracts.csv` (repo-root contracts). `--contracts` and partition `--output-dir` have no legacy defaults — pass them explicitly.

##### 2.6 Route-state partitions

Need `route_states_partitions.txt` plus `route_states_<p>.txt`. Craft manually or:

```bash
python -m input.route_states_download --input locations.csv --output route_states.csv   # needs API_KEY
python -m input.route_states_partition --input route_states.csv --output-dir "$SIMULATION_ROOT"
# Optional: expand an existing CPN partition file across more weeks
python -m input.route_states_sample \
  --input "$SIMULATION_ROOT/route_states_0.txt" \
  --output "$SIMULATION_ROOT/route_states_0_sampled.txt"
```

`route_states_download` requires env `API_KEY` for the map provider. `route_states_sample` reads CPN multiset lines (`.txt`), not the CSV from download.

#### 3. Simulation

##### 3.1 Interactive (Streamlit)

```bash
python run_streamlit.py --root "$SIMULATION_ROOT"
```

Re-execs under `python -m streamlit run` so the CPN graph component registers. After the UI loads, use **Import graph layout** to restore node positions from a saved JSON (usually the repo-root `graph-layout.json`, or any layout you exported earlier). Fire enabled transitions from the UI; Reset restores the initial marking. Sample monitors are registered in `run_streamlit.py` (Drive / WriteInput); you may modify the visualizer and add more monitors for inspection. **No metrics** are written from Streamlit — use the OCEL path below for analysis.

##### 3.2 Batch simulation → OCEL

```bash
python run_sim_ocel.py --root "$SIMULATION_ROOT" --seed 0
# optional: --output "$SIMULATION_ROOT/metric/run.jsonocel"
```

Default output: `$SIMULATION_ROOT/metric/run.jsonocel`.

#### 4. Analyze metrics

Strict two-step path (analysis never reads OCEL directly):

##### 4.1 Project OCEL → family CSVs

```bash
python -m metric.ocel_project --root "$SIMULATION_ROOT"
```

Writes under `$SIMULATION_ROOT/metric/`: `metric_drive_routes.csv`, `metric_vehicle_unloads.csv`, `metric_client_states.csv`, `metric_vehicle_states.csv`, `metric_client_served.csv`, `metric_dynamic_requests.csv`.

##### 4.2 Print metrics + route diagram

```bash
python -m metric.all --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT" --no-diagram
```

Requires the six CSVs above **and** `$SIMULATION_ROOT/model/metric_vehicle_states_expected.csv`. Opens a Plotly vehicle-state timeline unless `--no-diagram`.

**What the console blocks mean**

| Family | CSV | Console headers | When to care |
|--------|-----|-----------------|--------------|
| Drive | `metric_drive_routes.csv` | `PER-VEHICLE DISTANCE AND TIME METRICS`, `GLOBAL METRICS` | Total/mean hop distance and drive time — fleet effort and travel cost |
| Unload | `metric_vehicle_unloads.csv` | `Unload Metrics Summary`, counts per vehicle | Distance-to-unload, unload time, load at unload — depot/unload pressure |
| Client fill | `metric_client_states.csv` | `CLIENT FILL METRICS` (overflow delay / volume) | How long/how much bins exceed overflow thresholds — service quality |
| Client service | `metric_client_served.csv` | `Client Service Time & Volume Metrics` | Served volume and timing per client — coverage and fairness |
| Route timing | `metric_vehicle_states.csv` vs expected | `VEHICLE LATENESS`, `VEHICLE EARLINESS`, wait-at-location stats | Drift vs pretrained plan — dynamic inserts and congestion |
| Dynamic | `metric_dynamic_requests.csv` | `DYNAMIC REQUEST OUTCOMES`, freeze / fail-reason / latency | Insert vs planner-ignore vs OCC-abandon mix; Handle-delay sensitivity via re-runs |

Per-family CLIs still work with explicit paths, e.g. `python -m metric.vehicle --csv "$SIMULATION_ROOT/metric/metric_drive_routes.csv"` or `python -m metric.dynamic --root "$SIMULATION_ROOT"`.

In tests, projection is `metric.ocel_project.project_all_metrics(OcelIndex.from_ocel(...))` (see `test/e2e/runner.py`).

### Simulation

Primary path is in-process CPN (`cpnpy`), not the historical CPN Tools socket server. Default I/O root is repo `simulate/` (clients, vehicles, partitions, `model/`, `metric/`). Use `--root` to point any of the operator CLIs at another run folder (for example `simulate_mini`). Prefer the **Running experiments** walkthrough above for a full collaborator path.

**Run-root layout**

| Path under `--root` | Role |
|---------------------|------|
| `clients.txt`, `vehicles.txt` | Fleet / client init |
| `route_states_*`, `client_states_*` | Timed map / client-state partitions |
| `model/result_batch_routes.txt` | Pretrained batch routes |
| `model/metric_vehicle_states_expected.csv` | Expected vehicle-state overlay (from train) |
| `metric/run.jsonocel` | OCEL export from `run_sim_ocel` |

Batch-train contracts live in repo-root `routes_config/` (not under the run root).

**Prerequisites**

1. Install deps and activate the venv (see Development / Running experiments). Editable `cpn-py` (`add_features`) must be importable.
2. Prepare inputs under the chosen run root (`export SIMULATION_ROOT=…`).
3. Produce pretrained batch routes (writes `$SIMULATION_ROOT/model/result_batch_routes.txt` and expected CSV):

   ```bash
   export SIMULATION_ROOT=simulate_mini   # or simulate / custom
   python -m batch.train_batch_model --root "$SIMULATION_ROOT"
   ```

**OCEL run (batch → file)**

Simulates until deadlock / horizon end and writes an OCEL2 log:

```bash
export SIMULATION_ROOT=simulate
python run_sim_ocel.py --root "$SIMULATION_ROOT" --seed 0
```

Default output: `$SIMULATION_ROOT/metric/run.jsonocel`.

**Streamlit visualizer (step / interactive)**

```bash
export SIMULATION_ROOT=simulate_mini
python run_streamlit.py --root "$SIMULATION_ROOT"
```

This re-execs under `python -m streamlit run` so the CPN graph component registers correctly. Uses `load_build_config(paths)` → `build_net(sim_user, config)` like the OCEL runner. Fire transitions from the UI; Reset restores the initial marking.

**Metrics from OCEL**

Domain metrics are a five-family dict projected from the OCEL (not written live during Streamlit firing). After an OCEL export, run the two-step metrics path:

```bash
export SIMULATION_ROOT=simulate_mini   # same root as the OCEL export
python -m metric.ocel_project --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT" --no-diagram
```

`metric.ocel_project` loads `$SIMULATION_ROOT/metric/run.jsonocel`, projects families, and writes CSVs under `$SIMULATION_ROOT/metric/` (`metric_drive_routes.csv`, …). `metric.all` never reads OCEL: it requires those CSVs (plus `$SIMULATION_ROOT/model/metric_vehicle_states_expected.csv`), runs the five analyzers in-process, then opens the Plotly vehicle-state timeline unless `--no-diagram`. Per-family scripts still accept explicit paths or `--root`:

```bash
python -m metric.vehicle --csv "$SIMULATION_ROOT/metric/metric_drive_routes.csv"
python -m metric.unload --root "$SIMULATION_ROOT"
python -m metric.route \
  --actual "$SIMULATION_ROOT/metric/metric_vehicle_states.csv" \
  --expected "$SIMULATION_ROOT/model/metric_vehicle_states_expected.csv"
```

Train writes the expected vehicle-states CSV under `$SIMULATION_ROOT/model/`.

In tests, the same projection is `metric.ocel_project.project_all_metrics(OcelIndex.from_ocel(...))` (see `test/e2e/runner.py`).

Historical PyCPN socket bridge code lives under `legacy/` (not used by the in-process path). Root `*.cpn` models are archives only.

### Dynamic algorithm

The `dynamic_algorithm` page admits on-demand client requests into the live plan and tries to splice them into `main.CurrentRoutes`. Timed wait tokens already in flight can still advance; new hops and list writers cannot while the plan is frozen. The solver seam is `NetConfig.dynamic_algorithm`: `handle` plans insertions; `apply` commits or rejects them. Production wraps `dynamic/routes_dynamic.py`; tests inject stubs.

This section is a reference for the page (Accept, Handle, Apply, Skip) plus the concurrency model that makes the Handle / Apply split necessary.

#### Request lifecycle

```mermaid
flowchart TD
  CR[main.ClientRequest] --> Accept
  Accept -->|"attempt = 1"| IP[dynamic_algorithm.InProgress]
  IP -->|"attempt ≤ N + CurrentRoutes live"| Handle[DynamicRequestHandle]
  IP -->|"attempt > N + CurrentRoutes live"| Skip
  Handle -->|updates| Pend[PendingCurrentRoutes + timed RouteUpdateGroup]
  Handle -->|no insertion| CRRestore[CurrentRoutes restored immediately]
  Handle --> Ign[IgnoredUnableToHandle]
  Pend --> Apply[ApplyRouteUpdate]
  Apply -->|OCC ok| CRCommit[CurrentRoutes replaced, versions +1]
  Apply -->|"OCC fail attempt+1 ≤ N"| IP
  Apply -->|"OCC fail attempt+1 > N"| Skip
  Skip --> Dump[IgnoredAttemptsExceeded]
```

\(N\) is `NetConfig.dynamic_max_attempts` (default 3).

**Accept.** Guarded by `dynamic_enabled` and a dedup over `metrics.HandledDynamicRequests` (same client, later or equal `r_time` is rejected). Copies the client request onto `InProgress` as `(request, attempt=1)` and puts the original token back on `main.ClientRequest`. Does not touch `CurrentRoutes`, so Accept can fire during a freeze.

**DynamicRequestHandle.** Consumes one `InProgress` request (`attempt ≤ N`), the untimed `CurrentRoutes` list, and `Map`. Calls `dynamic_algorithm.handle`. Solver / planning time is `NetConfig.dynamic_handle_delay` (default 120 sim seconds), not travel time: Handle’s `transition_delay` and the **timed** `RouteUpdateGroup` keep Apply disabled until that time elapses. Freeze is visible as soon as Handle has taken the list — before Apply runs.

- **Updates path.** Deposits the consumed list on `PendingCurrentRoutes` and the timed `RouteUpdateGroup` (insertions + `expected_version` per vehicle + related requests). Does **not** restore `CurrentRoutes`.
- **Ignore path (terminal).** Restores the same `CurrentRoutes` token immediately, deposits the request on `IgnoredUnableToHandle`, and never occupies Pending. There is no re-queue from this place.

**ApplyRouteUpdate.** Untimed (`transition_delay=0`). Consumes Pending + the ready `RouteUpdateGroup` and calls `dynamic_algorithm.apply`. Success replaces `CurrentRoutes` with the patched list (each updated vehicle `version + 1`) and returns no retries. Failure leaves the snapshot routes unchanged, unfreezes them back onto `CurrentRoutes`, deposits structured reject reasons on `ApplyRejects` (`version_mismatch` | `missing_vehicle` | `lost_anchor`), and re-queues related requests on `InProgress` with `attempt + 1` for a full re-Handle.

**Skip.** When `attempt > N`, moves the request to `IgnoredAttemptsExceeded` (OCC abandon). It binds `CurrentRoutes` only to put the list back (no edit), so Skip is disabled while the list is frozen.

Scheduler: `StartRun` deposits `DynamicKick`; `DynamicPeriod` deposits timed `main.DynamicRequestEnabled` at `dynamic_enable_at` and `DisableToken` at `dynamic_disable_at` (defaults `0` / `horizon_seconds`). `scheduler.Disable` clears the enable token (priority beats Accept/Measure so the window is half-open at `disable_at`). `HorizonEndToken` / `CompleteHorizon` still follow `horizon_seconds` independently.

Dynamic metrics (outcome mix, attempts, latency, freeze, fail reasons, vs-batch) are projected from OCEL into `metric/metric_dynamic_requests.csv` by `python -m metric.ocel_project`, then analyzed by `python -m metric.dynamic` / `metric.all` — never live in Streamlit.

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
| `InProgress` | timed `(CLIENT_REQUEST × attempt)` | Requests waiting to be handled or OCC-retried. |
| `ApplyRejects` | timed `APPLY_REJECT` | Structured OCC fail reasons for OCEL projection. |
| execute_route `Driving` / `Serving` / `Unloading` / `Waiting` / `Depot` | timed `VEHICLE_ROUTE` | Per-vehicle execution. Independent of the list token. |

**Freeze invariant.** If `PendingCurrentRoutes` holds a snapshot, then `CurrentRoutes` has no live list (empty or absent) and `execute_route.Drive` is not enabled. SSA checks this on every reachable marking (`test/ssa/invariants.py`, `test/ssa/test_dynamic_race.py`).

**What may run during freeze.**

- **Blocked** (need the list token): `Drive`, `Serve`, `Unload`, `Park`, `StartRoute`, `DynamicRequestHandle`, `Skip`.
- **Allowed:** timed waits already in flight (`WaitAtClient`, `WaitAtUnload`, `WaitAtDepot`), `Accept`, metric/scheduler transitions that do not bind `CurrentRoutes`.

So a vehicle already on `Serving` can finish waiting; a vehicle on `Waiting` cannot start a new hop until Apply restores the list. Serve/Unload also bind `CurrentRoutes`, so they cannot upsert the live plan during freeze either — the snapshot Apply sees is the Handle-time list, not a list mutated by concurrent service.

**Optimistic concurrency (OCC).** Each `VehicleRouteUpdate` carries `expected_version` from the Handle snapshot. Apply rejects the whole group if any vehicle is missing, any version differs, or any `after_location` anchor is gone. On reject, routes are unchanged and requests return to `InProgress`. On success, versions increment so a replay of the same group cannot apply twice.

Under the current freeze, execute_route cannot bump `CurrentRoutes` versions while Pending is occupied — those writers are disabled. OCC is still the apply contract: it makes Apply an attempt, it is what SSA seeds in the stale-Pending world (`test_d2_ae3_stale_version_retries_and_leaves_routes_unchanged`), and it remains correct if a later writer is added inside the freeze window.

**Formal core (enabling sketch).** Let \(M\) be a marking, \(C\) the `CurrentRoutes` list token, \(P\) the Pending snapshot, \(U\) a ready `RouteUpdateGroup` token, \(d\) an `InProgress` request with attempt \(a\), \(N =\) `dynamic_max_attempts`.

- Accept enabled when `dynamic_enabled`, `DynamicRequestEnabled` is marked, a `ClientRequest` is present, and dedup passes — independent of \(C\).
- Handle enabled when \(C\) is present, \(a \le N\), and `Map` is present. Firing removes \(C\). If `handle` returns updates: \(P \gets C\), timed \(U\) is deposited, \(C\) absent. Else \(C\) is restored and the request goes to `IgnoredUnableToHandle` (terminal).
- Apply enabled when \(P\) and ready \(U\) are present (clock \(\ge\) token time). Success: \(C \gets \mathrm{apply}(P,U)\), \(P\) empty. Failure: \(C \gets P\), \(P\) empty, related requests to `InProgress` with \(a{+}1\).
- Skip enabled when \(C\) is present and \(a > N\).
- Invariant: \(P \neq \emptyset \implies C\) is not a live list \(\land\) Drive \(\notin\) enabled\((M)\).

Glossary names for these places and the freeze live in `CONCEPTS.md`. Executable checks: `test/ssa/test_dynamic_race.py`, `test/test_mtdvrptw_current_routes.py`, `test/e2e/test_dynamic_accept_refill.py`, `test/e2e/test_dynamic_ignore_and_skip.py`.

### Input data scripts

Each script takes explicit path flags (no hidden `simulate/` defaults for contracts or partition output). Run from the repo root with `$SIMULATION_ROOT` set:

```bash
export SIMULATION_ROOT=simulate_mini
python -m input.locations_load --input "SWM bins.kml" --output locations.csv
python -m input.route_states_download --input locations.csv --output route_states.csv
python -m input.route_states_partition --input route_states.csv --output-dir "$SIMULATION_ROOT"
python -m input.route_states_sample \
  --input "$SIMULATION_ROOT/route_states_0.txt" \
  --output "$SIMULATION_ROOT/route_states_0_sampled.txt"
python -m input.client_states_generate \
  --locations locations.csv \
  --contracts routes_config/client_contracts.csv \
  --output client_states.csv
python -m input.client_states_partition --input client_states.csv --output-dir "$SIMULATION_ROOT"
```

### Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Editable cpn-py from branch add_features (see Running experiments §1)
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
