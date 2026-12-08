# execute_route teaching Streamlit view

Shows the **execute_route** drive/serve/park cycle plus **`main.SetState`**
(applies `ClientStateUpdate` into `ClientStates`). Projected from the combined
execute+dynamic builder; no `CancelPendingClient`, Metric_SC, or batch
finish-join. Diagram-only teaching UI matches `dynamic_algorithm_streamlit`
(B&W, concise labels, guard/arc overrides, white canvas).

**Session key:** `execute_route_runtime`  
**Port:** `8503` (full-net `run_streamlit.py` uses Streamlit default `8501`)

From the repository root:

```bash
.venv/bin/python examples/execute_route_streamlit/run_streamlit.py --server.port 8503
```

The launcher also defaults to `8503` if you omit `--server.port`. Override only if that port is taken.

Then open http://localhost:8503

After the graph loads, use **Import graph layout** and choose `examples/execute_route_streamlit/graph-layout.json` to restore node positions.

Edit teaching-only guards/arcs in `build_view.py` (`GUARD_OVERRIDES`,
`ARC_INSCRIPTION_OVERRIDES`) and labels in `diagram_style.json`.

## Ports (run all four at once)

| App | Port | Command |
|-----|------|---------|
| Full net (`mtdvrptw`) | 8501 | `python run_streamlit.py --root "$SIMULATION_ROOT"` |
| Combined teaching | 8504 | `python examples/dynamic_execute_streamlit/run_streamlit.py --server.port 8504` |
| Dynamic teaching | 8502 | `python examples/dynamic_algorithm_streamlit/run_streamlit.py --server.port 8502` |
| Execute teaching (this) | 8503 | `python examples/execute_route_streamlit/run_streamlit.py --server.port 8503` |
