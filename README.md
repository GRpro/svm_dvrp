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
| `run_sim_ocel.py` | Week sim + OCEL export entry |
| `swmdcvrptw/sim_user.py` | CPN user callbacks / path bindings |
| `setup.py` | Shared timing/capacity constants |

### Simulation

Primary path is in-process CPN (cpnpy), not the historical CPN Tools socket server.

1. Install deps and activate the venv (see Development below).
2. Prepare inputs under `simulate/` (clients, vehicles, client/route state partitions, etc.).
3. Produce pretrained batch routes (writes `simulate/model/result_batch_routes_1.txt`):

   ```bash
   python -m batch.train_batch_model
   ```

4. Run a week and export OCEL, or open the Streamlit visualizer:

   ```bash
   python run_sim_ocel.py
   python run_streamlit.py
   ```

Historical PyCPN socket bridge code lives under `legacy/` (not used by the in-process path). Root `*.cpn` models are archives only.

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
# All tests (unit + e2e)
python -m pytest test/

# E2E only
python -m pytest test/e2e/
```



TODO
Code cleanup and interfaces declaration
Net correctness formal analysis

Sensor configs? which clients can report
