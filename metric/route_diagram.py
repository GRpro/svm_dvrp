"""Plotly vehicle-state timeline (actual vs optional expected).

Default actual source is OCEL projection (``<root>/metric/run.jsonocel``).
Legacy CSV under ``<root>/metric/`` is used when present.
Expected overlay defaults to ``<root>/model/metric_vehicle_states_expected.csv``.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

import pandas as pd
import plotly.graph_objects as go

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_PATHS = SimulationPaths.default_repo_simulate(_REPO)
_DEFAULT_ACTUAL_CSV = _DEFAULT_PATHS.metric_dir / "metric_vehicle_states.csv"
_DEFAULT_EXPECTED_CSV = _DEFAULT_PATHS.metric_vehicle_states_expected()
_DEFAULT_OCEL = _DEFAULT_PATHS.ocel_path()

# Diagram column names ← MetricBundle / OCEL projection keys
_BUNDLE_TO_DIAGRAM = {
    "v_id": "vehicle_id",
    "loc": "location",
    "event": "event",
    "e_time": "time",
}


def _normalize_vehicle_states_df(df: pd.DataFrame) -> pd.DataFrame:
    """Accept either CSV schema or MetricBundle keys."""
    rename = {src: dst for src, dst in _BUNDLE_TO_DIAGRAM.items() if src in df.columns}
    if rename:
        df = df.rename(columns=rename)
    required = {"vehicle_id", "location", "event", "time"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"vehicle_states missing columns: {sorted(missing)}")
    return df


def _load_actual_df(
    actual_path: Optional[Path] = None,
    ocel_path: Optional[Path] = None,
) -> pd.DataFrame:
    csv_path = Path(actual_path) if actual_path is not None else _DEFAULT_ACTUAL_CSV
    if csv_path.is_file():
        return _normalize_vehicle_states_df(pd.read_csv(csv_path))

    ocel = Path(ocel_path) if ocel_path is not None else _DEFAULT_OCEL
    if not ocel.is_file():
        raise FileNotFoundError(
            "No vehicle-states CSV at "
            f"{csv_path} and no OCEL at {ocel}. "
            "Run `python run_sim_ocel.py` first, or pass actual_path=."
        )
    from metric.ocel_project import OcelIndex, project_vehicle_states

    rows = project_vehicle_states(OcelIndex.from_path(ocel))
    if not rows:
        raise ValueError(f"OCEL {ocel} produced zero vehicle_states rows")
    return _normalize_vehicle_states_df(pd.DataFrame(rows))


def _load_expected_df(expected_path: Optional[Path] = None) -> pd.DataFrame:
    path = Path(expected_path) if expected_path is not None else _DEFAULT_EXPECTED_CSV
    if not path.is_file():
        return pd.DataFrame(columns=["vehicle_id", "location", "event", "time"])
    return _normalize_vehicle_states_df(pd.read_csv(path))


def compute(
    actual_path: Optional[str | Path] = None,
    expected_path: Optional[str | Path] = None,
    ocel_path: Optional[str | Path] = None,
):
    actual_df = _load_actual_df(
        Path(actual_path) if actual_path is not None else None,
        Path(ocel_path) if ocel_path is not None else None,
    )
    expected_df = _load_expected_df(
        Path(expected_path) if expected_path is not None else None
    )

    # Sort actual events
    df = actual_df.sort_values(by=["vehicle_id", "time"]).reset_index(drop=True)
    segments = []

    # === ACTUAL segments
    for vehicle_id, group in df.groupby("vehicle_id"):
        events = group.reset_index(drop=True)
        for i in range(len(events) - 1):
            e1, e2 = events.iloc[i], events.iloc[i + 1]
            t1, t2 = int(e1["time"]), int(e2["time"])
            loc1, loc2 = e1["location"], e2["location"]
            evt1, evt2 = e1["event"], e2["event"]

            state = None
            if evt1 == "serve" and evt2 == "finished_wait" and loc1 == loc2:
                state = "waiting"
            elif evt1 == "unload" and evt2 == "finished_wait" and loc1 == loc2:
                state = "waiting"
            elif evt1 == "depot" and evt2 == "finished_wait" and loc1 == loc2:
                state = "depot"
            elif evt1 == "finished_drive" and evt2 == "unload" and loc1 == loc2:
                state = "unload"
            elif evt1 == "finished_drive" and evt2 == "serve" and loc1 == loc2:
                state = "serve"
            elif evt1 == "finished_wait" and evt2 == "finished_drive":
                state = "driving"

            if state:
                segments.append(
                    {
                        "vehicle_id": vehicle_id + "_actual",
                        "start": t1,
                        "end": t2,
                        "state": state,
                        "location": loc1,
                        "destination": loc2,
                    }
                )

    segments_df = pd.DataFrame(segments)
    if not segments_df.empty:
        segments_df = segments_df[segments_df["end"] > segments_df["start"]].copy()
    else:
        segments_df = pd.DataFrame(
            columns=["vehicle_id", "start", "end", "state", "location", "destination"]
        )

    # === EXPECTED segments
    expected_drive = expected_df[expected_df["event"] == "started_drive"].copy()
    expected_drive = expected_drive.sort_values(by=["vehicle_id", "time"]).reset_index(
        drop=True
    )

    expected_segments = []
    for vehicle_id, group in expected_drive.groupby("vehicle_id"):
        events = group.reset_index(drop=True)
        for i in range(len(events)):
            start_time = events.loc[i, "time"]
            start_loc = events.loc[i, "location"]
            if i + 1 < len(events):
                end_time = events.loc[i + 1, "time"]
                end_loc = events.loc[i + 1, "location"]
            else:
                end_time = start_time + 200
                end_loc = "?"

            expected_segments.append(
                {
                    "vehicle_id": vehicle_id + "_expected",
                    "start": start_time,
                    "end": end_time,
                    "state": "expected_driving",
                    "location": start_loc,
                    "destination": end_loc,
                }
            )

    expected_segments_df = pd.DataFrame(expected_segments)
    if expected_segments_df.empty:
        expected_segments_df = pd.DataFrame(
            columns=["vehicle_id", "start", "end", "state", "location", "destination"]
        )

    # === Y-axis order
    actual_vehicles = sorted(df["vehicle_id"].unique().tolist())
    full_y_range = []
    has_expected = not expected_segments_df.empty
    for v in actual_vehicles:
        if has_expected:
            full_y_range.extend([v + "_expected", v + "_actual"])
        else:
            full_y_range.append(v + "_actual")

    # === X-axis range
    time_series = [df["time"]]
    if not expected_drive.empty:
        time_series.append(expected_drive["time"])
    all_times = pd.concat(time_series)
    x_min, x_max = all_times.min(), all_times.max() + 300

    # === Plot
    fig = go.Figure()

    colors = {
        "driving": "#1f77b4",
        "waiting": "#ff7f0e",
        "unload": "#2ca02c",
        "depot": "#7f7f7f",
        "serve": "#9467bd",
        "expected_driving": "#d62728",
    }

    # === Add Bars: Actual
    actual_legend = set()
    for _, row in segments_df.iterrows():
        show_legend = row["state"] not in actual_legend
        actual_legend.add(row["state"])
        fig.add_trace(
            go.Bar(
                x=[row["end"] - row["start"]],
                y=[row["vehicle_id"]],
                base=[row["start"]],
                orientation="h",
                name=row["state"],
                marker=dict(color=colors.get(row["state"], "gray")),
                hovertemplate=(
                    f"<b>Vehicle:</b> {row['vehicle_id'].replace('_actual','')}<br>"
                    f"State: {row['state']}<br>"
                    f"From: {row['location']} → {row['destination']}<br>"
                    f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
                ),
                legendgroup=row["state"],
                showlegend=show_legend,
            )
        )

    # === Add Bars: Expected
    expected_legend_added = False
    for _, row in expected_segments_df.iterrows():
        fig.add_trace(
            go.Bar(
                x=[row["end"] - row["start"]],
                y=[row["vehicle_id"]],
                base=[row["start"]],
                orientation="h",
                name="expected_driving",
                marker=dict(color=colors["expected_driving"]),
                hovertemplate=(
                    f"<b>Vehicle:</b> {row['vehicle_id'].replace('_expected','')}<br>"
                    f"State: expected_driving<br>"
                    f"From: {row['location']} → {row['destination']}<br>"
                    f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
                ),
                legendgroup="expected_driving",
                showlegend=not expected_legend_added,
            )
        )
        expected_legend_added = True

    # === Add location labels below bars at contact points
    def annotate_contact_points_below(seg_df):
        if seg_df.empty:
            return
        y_pos_map = {v: i for i, v in enumerate(full_y_range[::-1])}
        for _, group in seg_df.groupby("vehicle_id"):
            group = group.sort_values(by="start").reset_index(drop=True)
            for i in range(1, len(group)):
                prev = group.iloc[i - 1]
                curr = group.iloc[i]
                if prev["end"] == curr["start"]:
                    contact_x = curr["start"]
                    y_index = y_pos_map.get(curr["vehicle_id"], 0)
                    fig.add_annotation(
                        x=contact_x,
                        y=y_index - 0.3,
                        text=curr["location"],
                        showarrow=False,
                        textangle=45,
                        font=dict(size=8, color="black"),
                        xanchor="center",
                        yanchor="top",
                    )

    annotate_contact_points_below(segments_df)
    annotate_contact_points_below(expected_segments_df)

    # === Ticks
    tick_values = set()
    if not segments_df.empty:
        tick_values |= set(segments_df["start"]) | set(segments_df["end"])
    if not expected_segments_df.empty:
        tick_values |= set(expected_segments_df["start"]) | set(
            expected_segments_df["end"]
        )
    tick_values = sorted(tick_values)

    title = (
        "Vehicle State Timeline (Expected Under Actual)"
        if has_expected
        else "Vehicle State Timeline (from OCEL / actual)"
    )

    fig.update_layout(
        title=title,
        xaxis_title="Logical Time (seconds)",
        yaxis_title="Vehicle",
        yaxis=dict(categoryorder="array", categoryarray=full_y_range[::-1]),
        barmode="overlay",
        xaxis=dict(
            type="linear",
            range=[x_min, x_max],
            tickmode="array",
            tickvals=tick_values,
            tickangle=45,
            tickfont=dict(size=8),
        ),
        bargap=0.3,
        height=400 + 50 * max(len(full_y_range), 1),
        legend_title="Vehicle State",
    )

    fig.show()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vehicle-state Plotly diagram")
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root (default: <repo>/simulate; blank → default)",
    )
    parser.add_argument("--ocel", type=Path, default=None, help="Override OCEL path")
    parser.add_argument(
        "--expected",
        type=Path,
        default=None,
        help="Override expected vehicle-states CSV",
    )
    parser.add_argument(
        "--actual",
        type=Path,
        default=None,
        help="Override actual vehicle-states CSV (preferred over OCEL when present)",
    )
    args = parser.parse_args()
    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    compute(
        actual_path=args.actual,
        expected_path=args.expected if args.expected is not None else paths.metric_vehicle_states_expected(),
        ocel_path=args.ocel if args.ocel is not None else paths.ocel_path(),
    )
