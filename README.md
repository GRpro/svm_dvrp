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

On `simulate_mini`, that factory is meant to produce three `inserted` rows in `metric_dynamic_requests.csv` after `metric.ocel_project`: Wave A (`c3`, `lost_anchor` then insert) and Wave B (`c1`/`c4`, one `version_mismatch` then insert), plus planned `c1`/`c2` serves. For a **custom solver**, implement `DynamicAlgorithm` (`handle` / `apply`) as in `swmdcvrptw/algorithms.py`, then return it from `build_config`:

```python
return NetConfig.from_defaults(
    batch_routes_path=paths.batch_routes(),
    dynamic_enabled=True,
    dynamic_algorithm=MyAlgorithm(),
)
```

Lifecycle (Accept → Handle → Apply / Skip), the committed-hop Drive encoding, and the `handle` / `apply` **anchor contract** are documented under **Dynamic algorithm** below. Production `apply` is `apply_route_update`; a custom `apply` must keep the same OCC and loc rules or OCC tests and live Drive will disagree.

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
1`"c4"@0

# vehicles.txt
1`"v1"@0
```

`simulate_mini` is a dynamic OCC showcase: planned serves for `c1`/`c2`, Wave A insert (`c3` vs Drive), Wave B two concurrent inserts (`c1` refill + `c4`). Its `config.py` enables dynamic mode with a short admit window and non-zero handle/serve/unload delays so `metric.ocel_project` should write **three** `inserted` rows (see `simulate_mini/README.md`).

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

Re-execs under `python -m streamlit run` so the CPN graph component registers. After the UI loads, use **Import graph layout** to restore node positions from a saved JSON (usually the repo-root `graph-layout.json`, or any layout you exported earlier). Fire enabled transitions from the UI; Reset restores the initial marking. Sample monitors are registered in `run_streamlit.py` (Drive / Handle / Accept / WriteInput); all start disabled. You may enable them in the UI or add more for inspection. **No metrics** are written from Streamlit — use the OCEL path below for analysis.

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

Domain metrics are a six-family dict projected from the OCEL (not written live during Streamlit firing). After an OCEL export, run the two-step metrics path:

```bash
export SIMULATION_ROOT=simulate_mini   # same root as the OCEL export
python -m metric.ocel_project --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT" --no-diagram
```

`metric.ocel_project` loads `$SIMULATION_ROOT/metric/run.jsonocel`, projects families, and writes CSVs under `$SIMULATION_ROOT/metric/` (`metric_drive_routes.csv`, …). `metric.all` never reads OCEL: it requires those CSVs (plus `$SIMULATION_ROOT/model/metric_vehicle_states_expected.csv`), runs the six analyzers in-process, then opens the Plotly vehicle-state timeline unless `--no-diagram`. Per-family scripts still accept explicit paths or `--root`:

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

The `dynamic_algorithm` page admits on-demand client requests into the live plan and tries to splice them into `main.CurrentRoutes`. Handle is a same-step read of the list; planning wait is only the timed `RouteUpdateGroup`. Drive uses a **committed-hop** encoding (below): the hop destination is already `loc` for the whole drive delay. The solver seam is `NetConfig.dynamic_algorithm`: `handle` plans insertions; `apply` commits or rejects them. Production wraps `dynamic/routes_dynamic.py`; tests inject stubs. Custom solvers must follow the **anchor contract** in this section.

This section is a reference for the page (Accept, Handle, Apply, Skip) plus the concurrency model that makes the Handle / Apply split necessary.

#### Request lifecycle

```mermaid
flowchart TD
  CR[main.ClientRequest] --> Accept
  Accept -->|"attempt = 1"| IP[dynamic_algorithm.InProgress]
  IP -->|"attempt ≤ N + CurrentRoutes live"| Handle[DynamicRequestHandle]
  IP -->|"attempt > N"| Skip
  Handle -->|updates| Rug[CurrentRoutes restored + timed RouteUpdateGroup]
  Handle -->|no insertion| CRRestore[CurrentRoutes restored immediately]
  Handle --> Ign[IgnoredUnableToHandle]
  Rug --> Apply[ApplyRouteUpdate]
  Apply -->|OCC ok| CRCommit[CurrentRoutes patched, versions +1]
  Apply -->|"OCC fail attempt+1 ≤ N"| IP
  Apply -->|"OCC fail attempt+1 > N"| Skip
  Skip --> Dump[IgnoredAttemptsExceeded]
```

\(N\) is `NetConfig.dynamic_max_attempts` (default 3).

**Accept.** Guarded by `dynamic_enabled` and a dedup over `metrics.HandledDynamicRequests` (same client, later or equal `r_time` is rejected). Copies the client request onto `InProgress` as `(request, attempt=1)` and puts the original token back on `main.ClientRequest`. Does not touch `CurrentRoutes`, so Accept can fire while a rug is in flight.

**DynamicRequestHandle.** Consumes one `InProgress` request (`attempt ≤ N`), the untimed `CurrentRoutes` list, and `Map`. Calls `dynamic_algorithm.handle`. `transition_delay` is 0: Map and CurrentRoutes are restored in the same fire. Solver / planning time is `NetConfig.dynamic_handle_delay` (default 120 sim seconds), stamped only on the **timed** `RouteUpdateGroup`.

- **Updates path.** Puts `[vrs]` back on `CurrentRoutes` and deposits `route_updates @+ dynamic_handle_delay` (insertions + `expected_version` per vehicle + related requests). Drive can start while the rug is not yet ready. What `loc` / loc1 mean on that snapshot is the contract below.
- **Ignore path (terminal).** Restores the same `CurrentRoutes` token immediately, deposits the request on `IgnoredUnableToHandle`. There is no re-queue from this place.

**ApplyRouteUpdate.** Untimed (`transition_delay=0`). Consumes live `CurrentRoutes` + the ready `RouteUpdateGroup` and calls `dynamic_algorithm.apply`. Success replaces `CurrentRoutes` with the patched list (each updated vehicle `version + 1`) and returns no retries. Failure leaves the live list unchanged, deposits structured reject reasons on `ApplyRejects` (`version_mismatch` | `missing_vehicle` | `lost_anchor`), and re-queues related requests on `InProgress` with `attempt + 1` for a full re-Handle. Apply never rewrites `loc`. Anchors match `id` and `leave_at` on **current** `loc` or a remaining stop (see committed hop and the algorithm contract below).

**Skip.** When `attempt > N`, moves the request to `IgnoredAttemptsExceeded` (OCC abandon). It does not bind `CurrentRoutes` — only `InProgress` → `IgnoredAttemptsExceeded` — so Skip can fire while a rug is in flight or while Handle/Apply hold the list.

#### Committed hop (Drive encoding)

Drive does **not** keep the destination in `remaining` for the duration of travel. `Drive.transition_delay` is 0. The action immediately:

1. copies `future[0]` onto `loc` (`id` + `leave_at`),
2. pops that stop from remaining,
3. stamps the vehicle token `@+ e_time` on `Driving`.

Until the delay expires, the vehicle is already “at” that stop in `loc`; remaining is the suffix **after** that hop. Serve / Unload / Park then consume that `loc`. So:

- **`future[0]` after Drive has fired is the next stop**, not the hop in progress.
- **Current-anchor** on Apply is matching `after_location` to **`loc`** (`id` + `leave_at`). Usual success when Drive consumes the Handle anchor before Apply: Drive does not bump `version`, remaining already starts after that stop, and Apply replaces remaining with the planned suffix.
- **Lost-anchor** is Drive-to-**loc2** (or further): the Handle snapshot’s loc1 is neither `loc` nor still in remaining.

This encoding is why OCC has a current-anchor path. Do not “fix” Drive to leave the destination in remaining; that would remove current-anchor and change every insert site.

#### DynamicAlgorithm contract (anchors)

`handle` is called on a **snapshot** of live `CurrentRoutes` at `DynamicRequestHandle`. The contract exists so planners **do not generate definitely invalid results** by replacing the stop the vehicle is already driving to (or already at). Production `apply` is `apply_route_update`; keep the same OCC and loc rules if you replace it (`swmdcvrptw/algorithms.py`).

**Snapshot when Handle fires.** Each vehicle is `loc` plus remaining after `loc`. Remaining may be empty (no loc1) or length 1 (no loc2). Production Handle skips `len(future) <= 1`.

| Name | What it is |
|------|------------|
| **loc** | Committed position: `id` + `leave_at`. After Drive, this **is** the hop in progress. If waiting / serving / unloading / at depot, this is where the vehicle is. Apply **never** writes `loc`. |
| **remaining** (`future`) | Stops **after** `loc`. The in-flight destination is not in this list. |
| **loc1** | `future[0]` when present — first remaining stop, not the hop in `loc`. Earliest **legal** insert-after point. |
| **loc2** | `future[1]` when present. Drive past loc1 before Apply is **lost-anchor**. |

**Definitely invalid:** rewrite `loc`, insert the extra **as** `loc`, or treat remaining as if it still held the in-flight dest. The net would still finish the hop to `loc` while remaining claimed something else.

**Required to stay valid.** Finish the committed hop; only change remaining after it. Earliest legal splice is **after loc1**. Copy `expected_version`; do not bump it in `handle`.

**What to put on the update** (same payload for current-anchor and future-anchor):

| Field | Meaning |
|-------|---------|
| `after_location` | The remaining stop the splice follows (`id` + `leave_at`). Must not be current `loc` at Handle time. |
| `updated_locations` | New remaining **after** that stop (inserted extra + rest of trip). Do not include the anchor stop in the suffix. |

If that stop is still in remaining at Apply, splice after its index. If Drive already consumed it, it is now `loc` (**current-anchor**) and remaining is replaced by the same suffix.

**What Apply does.** Never write `loc`. Remaining-only commit, then `version + 1`. The group applies only if every vehicle exists, versions match, and each `after_location` is still either live `loc` or a remaining stop (`id`+`leave_at`). Otherwise reject the **whole** group (`lost_anchor` / `version_mismatch` / `missing_vehicle`) and leave routes unchanged.

**Shipped policies** (`swmdcvrptw/algorithms.py`):

- **Next-stop** stamps `after_location` = loc1 (`future[0]`) and `updated_locations` = suffix after loc1.
- **Cheapest-detour** (`DefaultDynamicAlgorithm` / `handle_dynamic_request`) inserts on the cheapest intra-trip edge (trips cut at **depot**, not unload) and stamps `after_location` at the **earliest modified remaining index** — loc1 or later, never `loc`.

Neither models trunk capacity or Serve’s unload insert. `unload` is an ordinary remaining stop. After a Serve-inserted unload, loc1 may be `unload`. `simulate_mini` Wave A is lost-anchor then current-anchor retry; Wave B is version_mismatch then current-anchor retry.

#### Serve and Unload vs the live list

Drive does not insert unloads and does not bump `version`. **Serve** and **Unload** both bind `CurrentRoutes` and upsert the vehicle. Neither rewrites `loc`. That matches the dynamic contract: the committed hop stays committed; only remaining (and trunk) may change.

**Serve** can change remaining:

- Overflow (client fill > trunk): prepend `{id: unload, leave_at: 0}` unless remaining already starts with unload.
- Last client and trunk not full: remaining becomes `[unload]`.
- Otherwise remaining is unchanged.

`loc` stays the client. Serve **always upserts** (trunk changes). A newly inserted unload is **loc1**. If remaining actually changed, Serve **bumps `version`**. A rug Handle planned before that Serve then fails Apply with **`version_mismatch`**; retry Handle sees the list that already has unload as loc1. The extra is not spliced onto a plan that omitted the unload.

**Unload** always upserts. It does not insert an unload stop (`loc` is already `unload` from Drive — batch-planned or Serve-inserted). The action:

1. reads remaining from the **live list** (not from the Driving token — that remaining may already include an Apply splice from the drive to unload),
2. sets **`cap ← vehicle_cap_max`**,
3. leaves **`loc` = unload** and remaining as on the list,
4. writes that token back.

The coded version bump (`ver + 1` if remaining ≠ remaining) does not fire: both sides are the same list read. A capacity-only Unload therefore does **not** `version_mismatch` a waiting rug. Handle after Unload sees a full trunk and the same loc1.

Planners stay valid for the committed hop; they do not promise the extra fits without a later Serve-inserted unload. Consistency is OCC + retry on the live list, not joint capacity planning.

Scheduler: `StartRun` deposits `DynamicKick`; `DynamicPeriod` deposits timed `main.DynamicRequestEnabled` at `dynamic_enable_at` and `DisableToken` at `dynamic_disable_at` (defaults `0` / `horizon_seconds`). `scheduler.Disable` clears the enable token (priority beats Accept/Measure so the window is half-open at `disable_at`). `HorizonEndToken` / `CompleteHorizon` still follow `horizon_seconds` independently.

Dynamic metrics (outcome mix, attempts, latency, freeze, fail reasons, vs-batch) are projected from OCEL into `metric/metric_dynamic_requests.csv` by `python -m metric.ocel_project`, then analyzed by `python -m metric.dynamic` / `metric.all` — never live in Streamlit. `freeze_seconds` is Handle→Apply elapsed per request (planning wait), not mutex occupancy of the list.

#### Why Handle and Apply are separate

Planning and commit are different durations and different failure modes.

1. **Planning takes sim time.** Insertion search is modeled as the timed rug, not Handle’s `transition_delay`. Handle restores the list immediately so Drive is not stalled. The marking “plan exists, not yet committed” is the not-yet-ready `RouteUpdateGroup`.
2. **Commit must be an attempt.** `handle` does not mutate routes; it emits a `RouteUpdateGroup` with optimistic `expected_version` and an `after_location` on remaining (never a rewrite of `loc`). `apply` is a separate atomic transaction on the **live** list: all updates commit, or none do and every related request is retried. That is why Apply is “try to update,” not “write the plan.”
3. **The live list is shared, not frozen.** `CurrentRoutes` is a single untimed list token. Drive, Serve, Unload, Park, StartRoute, Handle, and Apply all bind it, so they interleave one-at-a-time. Skip and Accept do not bind it. Serve bumps version when it inserts unload into remaining. Unload upserts capacity but does not bump version. Drive does not bump version. Overlapping Applies retry on version.

A one-transition “solve-and-write” would hide planning time inside an invisible delay. The two-stage page makes the wait a timed token without emptying `CurrentRoutes`.

#### Concurrency model

**Tokens.**

| Place | Color / timing | Role |
|-------|----------------|------|
| `main.CurrentRoutes` | untimed `VEHICLE_ROUTES` (one list token) | Live plan. Empty list token `[[]]` is distinct from no token. Always restored by Handle. |
| `RouteUpdateGroup` | **timed** record | Planned patch; not enabled for Apply until `dynamic_handle_delay` elapses. |
| `InProgress` | timed `(CLIENT_REQUEST × attempt)` | Requests waiting to be handled or OCC-retried. |
| `ApplyRejects` | timed `APPLY_REJECT` | Structured OCC fail reasons for OCEL projection. |
| execute_route `Driving` / `Serving` / `Unloading` / `Waiting` / `Depot` | timed `VEHICLE_ROUTE` | Per-vehicle execution. After Drive fires, `loc` is already the hop destination; Apply does not rewrite `loc`. |

**Live-list invariant.** After Handle, `CurrentRoutes` is a live list (not empty/absent). Drive may be enabled while `RouteUpdateGroup` holds a not-yet-ready rug. No marking has empty `CurrentRoutes` together with a Waiting vehicle. SSA checks this on every reachable marking (`test/ssa/invariants.py`, `test/ssa/test_dynamic_race.py`).

**What may run while a rug is in flight.**

- **May bind the live list:** `Drive`, `Serve`, `Unload`, `Park`, `StartRoute`, `DynamicRequestHandle`, and (once the rug is ready) `ApplyRouteUpdate`.
- **Always allowed:** timed waits already in flight (`WaitAtClient`, `WaitAtUnload`, `WaitAtDepot`), `Accept`, `Skip`, metric/scheduler transitions that do not bind `CurrentRoutes`.

So a vehicle already on `Serving` can finish waiting; a vehicle on `Waiting` can start the next hop from live remaining (loc1) before Apply commits. Serve that inserts unload bumps version, so Apply may then `version_mismatch` and retry. Unload’s capacity upsert does not bump version.

**Optimistic concurrency (OCC).** Each `VehicleRouteUpdate` carries `expected_version` from the Handle snapshot. Apply rejects the whole group if any vehicle is missing, any version differs, or any `after_location` anchor is gone (neither current `loc` `id`+`leave_at` nor a remaining `id`+`leave_at`). On reject, routes are unchanged and requests return to `InProgress`. On success, versions increment so a replay of the same group cannot apply twice. Because Drive already committed the hop into `loc` and popped remaining, Drive-to-loc1 before Apply is **current-anchor** success (Drive does not bump version). Drive-to-loc2 before Apply is **lost-anchor**.

**Formal core (enabling sketch).** Let \(M\) be a marking, \(C\) the `CurrentRoutes` list token, \(U\) a ready `RouteUpdateGroup` token, \(d\) an `InProgress` request with attempt \(a\), \(N =\) `dynamic_max_attempts`.

- Accept enabled when `dynamic_enabled`, `DynamicRequestEnabled` is marked, a `ClientRequest` is present, and dedup passes — independent of \(C\).
- Handle enabled when \(C\) is present, \(a \le N\), and `Map` is present. Firing restores \(C\) immediately. If `handle` returns updates: timed \(U\) is deposited. Else the request goes to `IgnoredUnableToHandle` (terminal).
- Apply enabled when \(C\) and ready \(U\) are present (clock \(\ge\) token time). Success: \(C \gets \mathrm{apply}(C,U)\). Failure: \(C\) unchanged, related requests to `InProgress` with \(a{+}1\).
- Skip enabled when \(a > N\) — independent of \(C\).
- Invariant: after Handle, \(C\) is a live list; Drive may be in enabled\((M)\) while \(U\) is not yet ready.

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
