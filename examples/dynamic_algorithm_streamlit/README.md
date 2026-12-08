# dynamic_algorithm teaching Streamlit view

Projected from production (`add_execute_dynamic_subnet`) via
`DYNAMIC_ALLOWLIST`. Override teaching-only guards and arc inscriptions in
`build_view.py` (`GUARD_OVERRIDES`, `ARC_INSCRIPTION_OVERRIDES`); production
stays unchanged.

**Session key:** `dynamic_algorithm_diagram_runtime`  
**Port:** `8502` (full-net `run_streamlit.py` uses Streamlit default `8501`)

From the repository root:

```bash
.venv/bin/python examples/dynamic_algorithm_streamlit/run_streamlit.py --server.port 8502
```

The launcher also defaults to `8502` if you omit `--server.port`. Override only if that port is taken.

Then open http://localhost:8502

After the graph loads, use **Import graph layout** and choose `examples/dynamic_algorithm_streamlit/graph-layout.json` to restore node positions.

## Concise Streamlit graph

Diagram-only `cpn_graph` (B&W, no tokens/priority/simulation). Labels and
bidirectional arcs: `diagram_style.json`.

## Ports (run all four at once)

| App | Port | Command |
|-----|------|---------|
| Full net (`mtdvrptw`) | 8501 | `python run_streamlit.py --root "$SIMULATION_ROOT"` |
| Combined teaching | 8504 | `python examples/dynamic_execute_streamlit/run_streamlit.py --server.port 8504` |
| Dynamic teaching (this) | 8502 | `python examples/dynamic_algorithm_streamlit/run_streamlit.py --server.port 8502` |
| Execute teaching | 8503 | `python examples/execute_route_streamlit/run_streamlit.py --server.port 8503` |
