import pandas as pd
from statistics import mean, median, stdev
import os


def compute(period):
    # Load the data
    df = pd.read_csv(os.path.join(os.path.pardir, 'simulate', 'metric', f'metric_client_served_{period}.csv'))


    # --- Count service frequency per client
    service_counts = df['client_id'].value_counts().to_dict()
    service_counts_df = pd.DataFrame.from_dict(service_counts, orient='index', columns=['service_count'])

    # --- Compute served_time statistics
    served_times = df['served_time']
    served_time_stats = {
        'total': served_times.sum(),
        'min': served_times.min(),
        'max': served_times.max(),
        'mean': mean(served_times),
        'median': median(served_times),
        'stddev': stdev(served_times) if len(served_times) > 1 else 0
    }

    # --- Compute served volume (cap) statistics
    served_caps = df['cap']
    served_volume_stats = {
        'total': served_caps.sum(),
        'min': served_caps.min(),
        'max': served_caps.max(),
        'mean': mean(served_caps),
        'median': median(served_caps),
        'stddev': stdev(served_caps) if len(served_caps) > 1 else 0
    }

    # --- Combine into one DataFrame
    metrics_df = pd.DataFrame({
        'served_time': served_time_stats,
        'served_volume': served_volume_stats
    })

    # --- Output
    print("\n=== Client Service Time & Volume Metrics ===")
    print(metrics_df)

    print("\n=== Service Count Per Client ===")
    print(service_counts_df)

if __name__ == '__main__':
    period = 1
    compute(period)