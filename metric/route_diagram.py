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

    # === ACTUAL: Build actual timeline segments
    for vehicle_id, group in df.groupby('vehicle_id'):
        events = group.reset_index(drop=True)
        for i in range(len(events) - 1):
            e1 = events.iloc[i]
            e2 = events.iloc[i + 1]
            t1, t2 = int(e1['time']), int(e2['time'])
            loc1 = e1['location']
            evt1, evt2 = e1['event'], e2['event']

            state = None
            if evt1 == 'serve' and evt2 == 'finished_wait' and loc1 == e2['location']:
                state = 'waiting'
            elif evt1 == 'unload' and evt2 == 'finished_wait' and loc1 == e2['location']:
                state = 'waiting'
            elif evt1 == 'depot' and evt2 == 'finished_wait' and loc1 == e2['location']:
                state = 'depot'
            elif evt1 == 'finished_drive' and evt2 == 'unload' and loc1 == e2['location']:
                state = 'unload'
            elif evt1 == 'finished_drive' and evt2 == 'serve' and loc1 == e2['location']:
                state = 'serve'
            elif evt1 == 'finished_wait' and evt2 == 'finished_drive':
                state = 'driving'

            if state:
                segments.append({
                    'vehicle_id': vehicle_id + "_actual",
                    'start': t1,
                    'end': t2,
                    'state': state,
                    'location': loc1
                })

    segments_df = pd.DataFrame(segments)
    segments_df = segments_df[segments_df['end'] > segments_df['start']].copy()

    # === EXPECTED: Build expected driving bars using next start time
    expected_df = expected_df[expected_df['event'] == 'started_drive'].copy()
    expected_df = expected_df.sort_values(by=['vehicle_id', 'time']).reset_index(drop=True)

    expected_segments = []

    for vehicle_id, group in expected_df.groupby('vehicle_id'):
        events = group.reset_index(drop=True)
        for i in range(len(events)):

            if i + 1 < len(events):
                start_time = events.loc[i, 'time']
                start_loc = events.loc[i, 'location']
                # Use time of next segment or fallback
                end_time = events.loc[i + 1, 'time']

                expected_segments.append({
                    'vehicle_id': vehicle_id + '_expected',
                    'start': start_time,
                    'end': end_time,
                    'state': 'expected_driving',
                    'location': start_loc
                })

    expected_segments_df = pd.DataFrame(expected_segments)

    # === Combine vehicle list for y-axis order
    actual_vehicles = sorted(df['vehicle_id'].unique().tolist())
    full_y_range = []
    for v in actual_vehicles:
        full_y_range.extend([v + '_expected', v + '_actual'])

    # === Global x-axis range
    all_times = pd.concat([df['time'], expected_df['time']])
    x_min, x_max = all_times.min(), all_times.max() + 300

    # === Plot
    fig = go.Figure()

    colors = {
        "driving": "royalblue",
        "waiting": "orange",
        "unload": "green",
        "depot": "purple",
        "serve": "darkcyan",
        "expected_driving": "lightgray"
    }

    # Plot actual
    for _, row in segments_df.iterrows():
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
                f"Location: {row['location']}<br>"
                f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
            ),
            legendgroup=row['state'],
            showlegend=False
        ))

    # Plot expected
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
                f"Location: {row['location']}<br>"
                f"Start: {row['start']}<br>End: {row['end']}<extra></extra>"
            ),
            legendgroup='expected_driving',
            showlegend=False
        ))

    # === Layout
    fig.update_layout(
        title="Vehicle State Timeline (Expected Under Actual)",
        xaxis_title="Logical Time (seconds)",
        yaxis_title="Vehicle",
        yaxis=dict(categoryorder='array', categoryarray=full_y_range[::-1]),
        barmode='overlay',
        xaxis=dict(type='linear', range=[x_min, x_max]),
        bargap=0.3,
        height=400 + 50 * len(full_y_range),
        legend_title="Vehicle State"
    )

    fig.show()

# Run it
if __name__ == '__main__':
    period = 1
    compute(period)
