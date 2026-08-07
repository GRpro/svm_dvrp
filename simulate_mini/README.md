# simulate_mini — dynamic algorithm showcase

One vehicle, three clients. Use this run root to see **planned serves**, one
**dynamic insert**, and one **planner ignore** without week-scale metric spam.

## Client roles

| Id | Role | What happens |
|----|------|----------------|
| `c1` | Insertable | Served on planned trip 1; after refill@3500 Measure emits a request that inserts onto trip 2 (`c2 → c1 → unload`). |
| `c2` | Planned only | On the batch route both trips; not a dynamic target in this fixture. |
| `c3` | Uninsertable | After refill Measure emits a request; planner returns no updates (`planner_ignored`). |

Ignore for `c3` is **structural**: `route_states_0.txt` only gives `depot ↔ c3`. There is no cheap `c2 → c3 → unload` (or similar) insert triangle. Insert for `c1` uses cheap `c2 → c1` and `c1 → unload` edges.

## Knobs (`config.py`)

- `dynamic_enabled=True`
- `horizon_seconds=8000` (CompleHorizon / route finish)
- `dynamic_disable_at=4000` (closes Accept/Measure after the first post-refill measure pair)
- `dynamic_handle_delay=0` (clear freeze/latency in projected metrics)

## Smoke

```bash
export SIMULATION_ROOT=simulate_mini
python run_sim_ocel.py --root "$SIMULATION_ROOT" --seed 0
python -m metric.ocel_project --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT" --no-diagram
```

Expect `metric/metric_dynamic_requests.csv` to show about **one** `c1` `inserted` row and **one** `c3` `planner_ignored` row (not dozens of week-scale ignores).
