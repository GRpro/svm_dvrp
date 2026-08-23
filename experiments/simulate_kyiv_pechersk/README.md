# experiments/simulate_kyiv_pechersk

One-vehicle Pechersk СФ week (106 weekly yards) plus a wait-vs-km ensemble.

**Question:** When planned yards overproduce at random week times (*n* = 10, 20, 30, 40, 50), do next-stop and cheapest-detour still trade wait against distance once extras with a remaining booked empty are separated from extras that need a new hop?

**Statement:** Still-booked extras (a planned empty of that yard is still ahead) and after-last-empty extras are different jobs. Wait and unserved are plotted as two rows. Week kilometres stay one pair (not extra-only per stratum). Unserved is reported with both. There is no single winner.

Policies: `cheapest_detour` (`DefaultDynamicAlgorithm`) and `next_stop` (`NextStopDynamicAlgorithm`). Five shared tapes per *n* (seed `0`). Each extra is a 1100 L fill on an existing СФ id at a uniform clock second in `[0, 604800)`. The map is Euclidean at 50 km/h (no Google Maps key). Night windows are 22:00–08:00. Sensors fire every two hours (`0`, `7200`, …), not at the fill timestamp.

Run every command from the **repository root**. Install once using the repository README (venv, `pip install -r requirements.txt`, editable `cpn-py` on `add_features`).

## Start from scratch (new data)

This wipes **local** simulation output only. It does not delete `containers.csv`, committed batch files, or `tapes/` until you rebuild those in the steps below.

```bash
rm -rf experiments/simulate_kyiv_pechersk/cells \
       experiments/simulate_kyiv_pechersk/results
```

`cells/` holds rematerialized run roots (OCEL logs, per-cell `metric/`). `results/` holds archived metrics for the panel. After this, `run_ensemble.py` will rematerialize and resimulate instead of mixing with a previous run.

Optional: also drop generated figures (`figures/*.png`). Do **not** delete `panel.csv` until the new ensemble finishes writing it, unless you accept a missing panel until then.

### Full rebuild (planned week + tapes + 50 sims)

Use this when you want a completely new planned week and new extras. The published panel will no longer match.

```bash
python -m pytest test/test_simulate_kyiv_pechersk.py \
  test/test_pechersk_tapes.py test/test_pechersk_wait_km_panel.py -q

python experiments/simulate_kyiv_pechersk/derive_contracts.py
python experiments/simulate_kyiv_pechersk/build_sf_run.py
python experiments/simulate_kyiv_pechersk/write_route_states.py
python experiments/simulate_kyiv_pechersk/train_sf.py
python experiments/simulate_kyiv_pechersk/build_tapes.py

python experiments/simulate_kyiv_pechersk/run_ensemble.py --dry-run
python experiments/simulate_kyiv_pechersk/run_ensemble.py
```

`run_ensemble.py` is 50 CPN weeks and is slow and memory-heavy. `--dry-run` only rematerializes cells and writes policy configs.

Then open `notebooks/thesis_figures.ipynb` to redraw figures from the new `panel.csv`.

### Resimulate on the committed week and tapes

Keep git-tracked planned week and `tapes/`; only rerun the 50 cells. Cell configs take `sensor_measure_period` from `run_ensemble.py` (`7200`, two hours). Cells simulate in parallel (`--workers`, default `min(cpu-1, 6)`). Wipe `cells/` and `results/` so hourly/daily-sensor output is not mixed in:

```bash
rm -rf experiments/simulate_kyiv_pechersk/cells \
       experiments/simulate_kyiv_pechersk/results
python experiments/simulate_kyiv_pechersk/run_ensemble.py
```

Skip `build_tapes.py` unless you intend to rewrite every load folder (seed `0` tapes in git are what the published panel used).

## What a clone already has

| Path | Role |
|------|------|
| `experiments/containers.csv` | Kyiv open-data dump (see `experiments/README.md`) |
| This folder’s batch week (`clients.txt`, `locations.csv`, `route_states.csv`, `model/result_batch_routes.txt`, `metric/metric_drive_routes.csv`, …) | Planned night week |
| `tapes/n_{n}/rep_{r}.csv` | Shared extras for both policies |
| `panel.csv`, `panel_means.csv`, `panel_deltas.csv` | Notebook input (50 cells: 5 loads × 5 tapes × 2 policies) |
| `notebooks/thesis_figures.ipynb` | Charts from `panel.csv` |

Not in git (regenerated locally): `cells/`, `results/`, `*.jsonocel`, `figures/*.png`.

## Repeat the published figures

Needs only `panel.csv` (already in the clone):

```bash
jupyter notebook experiments/simulate_kyiv_pechersk/notebooks/thesis_figures.ipynb
```

The notebook writes `figures/means.png`, `mix.png`, `remainder.png`, and `per_rep.png`.

Wait is `served_time − request_time` only when the first post-fill dynamic request is `outcome==inserted` and a later Serve of that yard is claimed. `done=True` is not required. Unserved is `1 − extras_served / n`. Stratum A (still-booked) vs B (after last planned empty) uses fill time vs the next batch-tour `leave_at` of that id. A Serve in the planned service window of that stop is **plan-absorbed**. Remainder km is total drive minus the shared planned week (sum of `metric/metric_drive_routes.csv`); it is not split by stratum.

If `panel.csv` is missing new stratum columns, rebuild with `--archive-only` (do not redraw tapes).

## Repeat the week-sims

Uses the committed batch week and `tapes/`. Writes `cells/` and `results/` locally, then overwrites `panel.csv`. For a clean rerun, delete those directories first (see **Start from scratch** above).

```bash
python experiments/simulate_kyiv_pechersk/run_ensemble.py
```

That is 50 CPN weeks for the full load grid (`run_sim_ocel.py --root <cell> --seed 0`, then `python -m metric.ocel_project --root <cell>`). Each week is long and memory-heavy; the runner prints a line before every cell.

Other flags:

```bash
python experiments/simulate_kyiv_pechersk/run_ensemble.py --dry-run
python experiments/simulate_kyiv_pechersk/run_ensemble.py --archive-only
python experiments/simulate_kyiv_pechersk/run_ensemble.py --workers 4
python experiments/simulate_kyiv_pechersk/run_ensemble.py --loads 20,40
python experiments/simulate_kyiv_pechersk/run_ensemble.py --loads 20,40 --skip-existing
```

`--dry-run` rematerializes cells and writes policy configs without simulating. `--archive-only` rescores an existing local `results/` against the committed tapes; it exits if `tapes/` is missing (it will not draw a new tape). `--workers N` runs up to N cell simulations at once (default `min(cpu-1, 6)`). `--loads 20,40` limits rematerialize/simulate/score to those *n* values and merges new rows into the existing `panel.csv`. `--skip-existing` skips pairs that already have archived metrics.

Do not rerun `build_tapes.py` without `--loads` unless you intend to rewrite every load folder. The committed tapes (seed `0`) are what the published panel used. Per-load RNG keeps *n* = 10/30/50 identical when you only add *n* = 20/40:

```bash
python experiments/simulate_kyiv_pechersk/build_tapes.py --loads 20,40
```

`run_ensemble.py` only draws tapes if the first requested load’s `rep_0` tape is absent.

## Rebuild the batch week from `containers.csv`

The ordered commands live under **Start from scratch**. `derive_contracts.py` writes СФ contracts by default (`--include-tpv` also writes ТПВ). `write_route_states.py` writes a single Euclidean snapshot. `train_sf.py` builds one greedy 1-vehicle tour per night (`Sun22`…`Sat22`) and merges them.

## Tests

```bash
python -m pytest test/test_simulate_kyiv_pechersk.py test/test_pechersk_tapes.py test/test_pechersk_wait_km_panel.py
```
