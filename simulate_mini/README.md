# simulate_mini — OCC dynamic showcase

One vehicle, four clients. Use this run root to see **planned serves** plus two
operator-visible OCC waves, with non-zero handle / serve / unload delays.

## Client roles

| Id | Role | What happens |
|----|------|----------------|
| `c1` | Planned + Wave B extra | Served on planned trip 1; refill@3500 Measure emits an insert onto trip 2. |
| `c2` | Planned only | On the batch route both trips; not a dynamic target. |
| `c3` | Wave A extra | Full at t=0 so Measure emits immediately. First Apply `lost_anchor` (Drive past loc1); retry inserts. |
| `c4` | Wave B extra | Refill@3500 with `c1`; second concurrent Handle. First Apply `version_mismatch`; retry inserts. |

Wave A insert uses cheap `c1 → c3 → c2` (first Handle) and, after loc1 is gone, cheap `unload → c3 → depot` (retry). Wave B inserts after trip-2 `unload` while the vehicle waits at `c2` (`leave_at=5000`).

## Knobs (`config.py`)

- `dynamic_enabled=True`
- `horizon_seconds=8000`
- `dynamic_disable_at=4000` (closes Accept/Measure after Wave B Measure@3600)
- `dynamic_handle_delay=500` (must exceed trip-1 Drive-to-loc2 at 460: hop 100 + wait to `c1@280` + serve 180)
- `service_seconds` / `unload_seconds` stay at NetConfig defaults (180 / 360)

## Smoke

```bash
export SIMULATION_ROOT=simulate_mini
python run_sim_ocel.py --root "$SIMULATION_ROOT" --seed 0
python -m metric.ocel_project --root "$SIMULATION_ROOT"
python -m metric.all --root "$SIMULATION_ROOT" --no-diagram
```

Expect `metric/metric_dynamic_requests.csv` to show three `inserted` rows: `c3` (`lost_anchor`, attempts 2), `c1` (attempts 1), `c4` (`version_mismatch`, attempts 2).
