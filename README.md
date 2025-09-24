## Smart Waste Management Petri Net Model

### Simulation

1. Open CPN model in CPN IDE
2. Create model input files `clients.txt`, `client_states.txt`, `vehicles.txt`, `route_states.txt`
3. Run `batch_routes_server.py`
4. Start simulation in CPN IDE

### Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest . -sss

git config --global core.autocrlf input
```
