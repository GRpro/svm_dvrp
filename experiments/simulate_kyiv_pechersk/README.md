# experiments/simulate_kyiv_pechersk

One-vehicle Pechersk СФ week (106 weekly yards) plus a wait-vs-km ensemble.

**Question:** When same-type СФ extras arrive at random times on existing Pechersk yards (*n* = 10, 30, 50), does next-stop lower mean wait among served extras and cheapest-detour lower total kilometres, or does one policy dominate both?

**Statement:** Next-stop and cheapest-detour are expected to trade wait against distance. Unserved rate is reported with both. There is no single winner.

Policies: `cheapest_detour` (`DefaultDynamicAlgorithm`) and `next_stop` (`NextStopDynamicAlgorithm`). Five shared tapes per *n* (seed `0`). Each extra is a 1100 L fill on an existing СФ id at a uniform clock second in `[0, 604800)`. The map is Euclidean at 50 km/h (no Google Maps key). Night windows are 22:00–08:00. Sensors fire at midnight ticks (`0`, `86400`, …), not at the fill timestamp.

Run every command from the **repository root**. Install once using the repository README (venv, `pip install -r requirements.txt`, editable `cpn-py` on `add_features`).

## What a clone already has

| Path | Role |
|------|------|
| `experiments/containers.csv` | Kyiv open-data dump (see `experiments/README.md`) |
| This folder’s batch week (`clients.txt`, `locations.csv`, `route_states.csv`, `model/result_batch_routes.txt`, `metric/metric_drive_routes.csv`, …) | Planned night week |
| `tapes/n_{n}/rep_{r}.csv` | Shared extras for both policies |
| `panel.csv`, `panel_means.csv`, `panel_deltas.csv` | Notebook input (30 cells: 3 loads × 5 tapes × 2 policies) |
| `notebooks/thesis_figures.ipynb` | Charts from `panel.csv` |

Not in git (regenerated locally): `cells/`, `results/`, `*.jsonocel`, `figures/*.png`.

## Repeat the published figures

Needs only `panel.csv` (already in the clone):

```bash
jupyter notebook experiments/simulate_kyiv_pechersk/notebooks/thesis_figures.ipynb
```

The notebook writes `figures/means.png`, `mix.png`, `remainder.png`, and `per_rep.png`.

Wait is `served_time − request_time` only when the first post-fill dynamic request is `outcome==inserted` and a later Serve of that yard is claimed. `done=True` is not required. Unserved is `1 − extras_served / n`. Remainder km is total drive minus the shared planned week (sum of `metric/metric_drive_routes.csv`).

## Repeat the 30 week-sims

Uses the committed batch week and `tapes/`. Writes `cells/` and `results/` locally, then overwrites `panel.csv`:

```bash
python experiments/simulate_kyiv_pechersk/run_ensemble.py
```

That is 30 CPN weeks (`run_sim_ocel.py --root <cell> --seed 0`, then `python -m metric.ocel_project --root <cell>`). Each week is long and memory-heavy; the runner prints a line before every cell.

Other flags:

```bash
python experiments/simulate_kyiv_pechersk/run_ensemble.py --dry-run
python experiments/simulate_kyiv_pechersk/run_ensemble.py --archive-only
```

`--dry-run` rematerializes cells and writes policy configs without simulating. `--archive-only` rescores an existing local `results/` against the committed tapes; it exits if `tapes/` is missing (it will not draw a new tape).

Do not rerun `build_tapes.py` unless you intend a new sample. The committed tapes (seed `0`) are what the published panel used. `run_ensemble.py` only draws tapes if `tapes/` is absent.

## Rebuild the batch week from `containers.csv`

Only if you need a new planned week (not required to match the published panel):

```bash
python experiments/simulate_kyiv_pechersk/derive_contracts.py
python experiments/simulate_kyiv_pechersk/build_sf_run.py
python experiments/simulate_kyiv_pechersk/write_route_states.py
python experiments/simulate_kyiv_pechersk/train_sf.py
```

`derive_contracts.py` writes СФ contracts by default (`--include-tpv` also writes ТПВ). `write_route_states.py` writes a single Euclidean snapshot. `train_sf.py` builds one greedy 1-vehicle tour per night (`Sun22`…`Sat22`) and merges them.

Then, only if you also want new extras:

```bash
python experiments/simulate_kyiv_pechersk/build_tapes.py
```

## Tests

```bash
python -m pytest test/test_simulate_kyiv_pechersk.py test/test_pechersk_tapes.py test/test_pechersk_wait_km_panel.py
```
