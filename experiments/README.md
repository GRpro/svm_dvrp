# experiments

Additional `--root` folders. Install the repo (venv, `requirements.txt`, editable `cpn-py` on `add_features`) from the repository README, then follow the README inside the experiment you want to repeat.

| Root | What it is |
|------|------------|
| `simulate_kyiv_pechersk/` | Pechersk СФ night week and wait-vs-km ensemble. See that folder’s README. |

## `containers.csv`

Kyiv open-data dump of communal container yards (addresses, coordinates, waste type, volumes). `simulate_kyiv_pechersk/derive_contracts.py` and `build_sf_run.py` read it by default.

Downloaded from the [Kyiv data portal resource `containers.csv`](https://data.kyivcity.gov.ua/dataset/dani-pro-mistseznakhodzhennia-komunalnykh-konteineriv-za-katehoriiamy-konteinernykh-maidanc-dep-zhki/resource/7db5d553-5db2-4bd8-aba0-7bf489495055?view_id=d9e1e25a-8dd5-4885-a4e3-9f1f7dc060e1) (dataset: [Дані про місцезнаходження комунальних контейнерів (за категоріями), контейнерних майданчиків, місць прийому небезпечних відходів, вторинної сировини](https://data.kyivcity.gov.ua/dataset/dani-pro-mistseznakhodzhennia-komunalnykh-konteineriv-za-katehoriiamy-konteinernykh-maidanc-dep-zhki)). Publisher: Департамент житлово-комунальної інфраструктури / КП «Київкомунсервіс». Snapshot period on the portal: 01.06.2026–01.08.2026 (resource updated 10.08.2026). License: Open Data Licence.
