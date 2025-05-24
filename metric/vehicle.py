import pandas as pd
import os
from statistics import mean, median, stdev


def compute(period):

    # Load the data
    drive_path = os.path.join("..", "simulate", "metric", f"metric_drive_routes_{period}.csv")
    drive_df = pd.read_csv(drive_path)

    # Group by vehicle and collect distances and times
    vehicle_metrics = drive_df.groupby('vehicle_id').agg({
        'drive_distance': list,
        'drive_time': list
    }).reset_index()

    # === Per-Vehicle Summary ===
    print("\n=== PER-VEHICLE DISTANCE AND TIME METRICS ===")
    all_distances = []
    all_times = []

    for _, row in vehicle_metrics.iterrows():
        vid = row['vehicle_id']
        distances = row['drive_distance']
        times = row['drive_time']

        all_distances.extend(distances)
        all_times.extend(times)

        print(f"\nVehicle {vid}:")
        print(f"  Distance:")
        print(f"    Total  = {sum(distances):>6} | Mean = {mean(distances):.2f} | Median = {median(distances)}")
        print(f"    Min    = {min(distances)} | Max = {max(distances)} | StdDev = {stdev(distances):.2f}" if len(distances) > 1 else "    StdDev = N/A")

        print(f"  Time:")
        print(f"    Total  = {sum(times):>6} | Mean = {mean(times):.2f} | Median = {median(times)}")
        print(f"    Min    = {min(times)} | Max = {max(times)} | StdDev = {stdev(times):.2f}" if len(times) > 1 else "    StdDev = N/A")

    # === Global Summary ===
    print("\n\n=== GLOBAL METRICS ACROSS ALL VEHICLES ===")

    def print_stats(name, values):
        print(f"{name}:")
        print(f"  Total  = {sum(values):>6}")
        print(f"  Mean   = {mean(values):.2f}")
        print(f"  Median = {median(values)}")
        print(f"  Min    = {min(values)}")
        print(f"  Max    = {max(values)}")
        print(f"  StdDev = {stdev(values):.2f}" if len(values) > 1 else "  StdDev = N/A")
        print()

    print_stats("Drive Distance", all_distances)
    print_stats("Drive Time", all_times)

if __name__ == '__main__':
    period = 1
    compute(period)