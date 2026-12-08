# Dynamic + execute_route Streamlit view

Projected composable `execute_route.*` + `dynamic_algorithm.*` subnet
(shared hubs included; `Metric_SC`, batch finish-join, and dynamic admit fuse
omitted). Diagram-only teaching UI matches `dynamic_algorithm_streamlit`
(B&W, concise labels, guard/arc overrides, white canvas).

**Session key:** `dynamic_execute_runtime`  
**Port:** `8504` (full-net `run_streamlit.py` uses Streamlit default `8501`)

From the repository root:

```bash
.venv/bin/python examples/dynamic_execute_streamlit/run_streamlit.py --server.port 8504
```

The launcher also defaults to `8504` if you omit `--server.port`. Override only if that port is taken.

Then open http://localhost:8504

Edit teaching-only guards/arcs in `build_view.py` (`GUARD_OVERRIDES`,
`ARC_INSCRIPTION_OVERRIDES`) and labels in `diagram_style.json`.

Seeded marking: one vehicle on `execute_route.Waiting`, Map edges, and a
`main.ClientRequest` so Accept / Drive can enable. Edit `_seed_view_marking`
to change initial tokens.

## Ports (run all four at once)

| App | Session key | Port | Command |
|-----|-------------|------|---------|
| Full net | `mtdvrptw_runtime` | 8501 | `python run_streamlit.py --root "$SIMULATION_ROOT"` |
| Combined (this) | `dynamic_execute_runtime` | 8504 | `python examples/dynamic_execute_streamlit/run_streamlit.py --server.port 8504` |
| Dynamic teaching | `dynamic_algorithm_diagram_runtime` | 8502 | `python examples/dynamic_algorithm_streamlit/run_streamlit.py --server.port 8502` |
| Execute teaching | `execute_route_runtime` | 8503 | `python examples/execute_route_streamlit/run_streamlit.py --server.port 8503` |
