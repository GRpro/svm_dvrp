import pandas as pd
from statistics import mean, median, stdev
import os


def compute(period):
    # Load the data
    unload_data = pd.read_csv(os.path.join(os.path.pardir, 'simulate', 'metric', f'metric_vehicle_unloads_{period}.csv'))


    # --- Define metrics to compute
    metrics = {
        'dist_traveled': {},
        'unload_time': {},
        'capacity': {},
    }

    # --- Compute per-metric statistics
    for metric in metrics:
        series = unload_data[metric]
        metrics[metric] = {
            'min': series.min(),
            'max': series.max(),
            'mean': mean(series),
            'median': median(series),
            'stddev': stdev(series) if len(series) > 1 else 0,
        }

    # --- Total waste unloaded
    total_waste = unload_data['capacity'].sum()

    # --- Convert summary to DataFrame
    metrics_df = pd.DataFrame(metrics)

    # --- Append total row
    metrics_df.loc['total'] = {
        'dist_traveled': '',
        'unload_time': '',
        'capacity': total_waste
    }

    # --- Optional: Number of unloads per vehicle
    unload_counts = unload_data['vehicle_id'].value_counts().to_dict()
    unload_counts_df = pd.DataFrame.from_dict(unload_counts, orient='index', columns=['unload_count'])

    # --- Output result
    print("\n=== Unload Metrics Summary ===")
    print(metrics_df)

    print("\n=== Unload Count Per Vehicle ===")
    print(unload_counts_df)


if __name__ == '__main__':
    period = 1
    compute(period)