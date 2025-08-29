import pandas as pd
import plotly.graph_objects as go
import os

def compute(period):
    # File paths
    actual_path = os.path.join("..", "simulate", "metric", f"metric_vehicle_states_{period}.csv")
    expected_path = os.path.join("..", "simulate", "metric", f"metric_vehicle_states_expected_{period}.csv")

    # Load data
    actual_df = pd.read_csv(actual_path)
    expected_df = pd.read_csv(expected_path)

    # Sort actual events
    df = actual_df.sort_values(by=['vehicle_id', 'time']).reset_index(drop=True)
    segments = []

    # === ACTUAL segments
    for vehicle_id, group in df.groupby('vehicle_id'):
        events = group.reset_index(drop=True)
        for i in range(len(events) - 1):
            e1, e2 = events.iloc[i], events.iloc[i + 1]
            t1, t2 = int(e1['time']), int(e2['time'])
            loc1, loc2 = e1['location'], e2['location']
            evt1, evt2 = e1['event'], e2['event']

            state = None
            if evt1 == 'serve' and evt2 == 'finished_wait' and loc1 == loc2:
                state = 'waiting'
            elif evt1 == 'unload' and evt2 == 'finished_wait' and loc1 == loc2:
                state = 'waiting'
            elif evt1 == 'depot' and evt2 == 'finished_wait' and loc1 == loc2:
                state = 'depot'
            elif evt1 == 'finished_drive' and evt2 == 'unload' and loc1 == loc2:
                state = 'unload'
            elif evt1 == 'finished_drive' and evt2 == 'serve' and loc1 == loc2:
                state = 'serve'
            elif evt1 == 'finished_wait' and evt2 == 'finished_drive':
                state = 'driving'

            if state:
                segments.append({
                    'vehicle_id': vehicle_id + "_actual",
                    'start': t1,
                    'end': t2,
                    'state': state,
                    'location': loc1,
                    'destination': loc2
                })

    segments_df = pd.DataFrame(segments)
    segments_df = segments_df[segments_df['end'] > segments_df['start']].copy()

    # === EXPECTED segments
    expected_df = expected_df[expected_df['event'] == 'started_drive'].copy()
    expected_df = expected_df.sort_values(by=['vehicle_id', 'time']).reset_index(drop=True)

    expected_segments = []
    for vehicle_id, group in expected_df.groupby('vehicle_id'):
        events = group.reset_index(drop=True)
        for i in range(len(events)):
            start_time = events.loc[i, 'time']
            start_loc = events.loc[i, 'location']
            if i + 1 < len(events):
                end_time = events.loc[i + 1, 'time']
                end_loc = events.loc[i + 1, 'location']
            else:
                end_time = start_time + 200
                end_loc = "?"

            expected_segments.append({
                'vehicle_id': vehicle_id + '_expected',
                'start': start_time,
                'end': end_time,
                'state': 'expected_driving',
                'location': start_loc,
                'destination': end_loc
            })

    expected_segments_df = pd.DataFrame(expected_segments)

    # === Y-axis order
    actual_vehicles = sorted(df['vehicle_id'].unique().tolist())
    full_y_range = []
    for v in actual_vehicles:
        full_y_range.extend([v + '_expected', v + '_actual'])

    # === X-axis range
    all_times = pd.concat([df['time'], expected_df['time']])
    x_min, x_max = 0, all_times.max() + 300

    # === Plot
    fig = go.Figure()

    colors = {
        "driving": "#1f77b4",
        "waiting": "#ff7f0e",
        "unload": "#2ca02c",
        "depot": "#7f7f7f",
        "serve": "#9467bd",
        "expected_driving": "#d62728"
    }

    # === Add Bars: Actual
    actual_legend = set()
    for _, row in segments_df.iterrows():
        show_legend = row['state'] not in actual_legend
        actual_legend.add(row['state'])
        fig.add_trace(go.Bar(
            x=[row['end'] - row['start']],
            y=[row['vehicle_id']],
            base=[row['start']],
            orientation='h',
            name=row['state'],
            marker=dict(color=colors.get(row['state'], 'gray')),
            hovertemplate=(
                f"<b>Vehicle:</b> {row['vehicle_id'].replace('_actual','')}<br>"
                f"State: {row['state']}<br>"
                f"From: {row['location']} → {row['destination']}<br>"
                f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
            ),
            legendgroup=row['state'],
            showlegend=show_legend
        ))

    # === Add Bars: Expected
    expected_legend_added = False
    for _, row in expected_segments_df.iterrows():
        fig.add_trace(go.Bar(
            x=[row['end'] - row['start']],
            y=[row['vehicle_id']],
            base=[row['start']],
            orientation='h',
            name='expected_driving',
            marker=dict(color=colors['expected_driving']),
            hovertemplate=(
                f"<b>Vehicle:</b> {row['vehicle_id'].replace('_expected','')}<br>"
                f"State: expected_driving<br>"
                f"From: {row['location']} → {row['destination']}<br>"
                f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
            ),
            legendgroup='expected_driving',
            showlegend=not expected_legend_added
        ))
        expected_legend_added = True

    # === Add location labels below bars at contact points
    def annotate_contact_points_below(df):
        y_pos_map = {v: i for i, v in enumerate(full_y_range[::-1])}
        for _, group in df.groupby('vehicle_id'):
            group = group.sort_values(by='start').reset_index(drop=True)
            for i in range(1, len(group)):
                prev = group.iloc[i - 1]
                curr = group.iloc[i]
                if prev['end'] == curr['start']:
                    contact_x = curr['start']
                    y_index = y_pos_map.get(curr['vehicle_id'], 0)
                    fig.add_annotation(
                        x=contact_x,
                        y=y_index - 0.32,
                        text=curr['location'],
                        showarrow=False,
                        textangle=45,
                        font=dict(size=13, color='black'),
                        xanchor='center',
                        yanchor='top'
                    )

    annotate_contact_points_below(segments_df)
    annotate_contact_points_below(expected_segments_df)

    # === Ticks
    tick_values = sorted(set(segments_df['start'])
                         .union(segments_df['end'])
                         .union(expected_segments_df['start'])
                         .union(expected_segments_df['end']))

    # === Final layout
    fig.update_layout(
        title="Vehicle State Timeline (Expected Under Actual)",
        xaxis_title="Day of Week",
        yaxis_title="Vehicle",
        yaxis=dict(
            categoryorder='array',
            categoryarray=full_y_range[::-1]
        ),
        barmode='overlay',
        xaxis=dict(
            type='linear',
            range=[x_min, x_max],
            tickmode='array',
            tickvals=tick_values,
            tickangle=45,
            tickfont=dict(size=8)
            # tickvals=[t * 86400 for t in range(8)],
            # ticktext=['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun', 'Mon'],
            # tickangle=0,
            # tickfont=dict(size=14)
        ),
        bargap=0.3,
        height=400 + 50 * len(full_y_range),
        legend_title="Vehicle State"
    )

    fig.show()

# Run it
if __name__ == '__main__':
    compute(period=1)
