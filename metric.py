import pandas as pd
from statistics import mean, median, stdev
import os

day = 1
# Load CSVs
unloads_df = pd.read_csv(os.path.join('simulate', 'metric', f'metric_vehicle_unloads_day_{day}.csv'))
routes_df = pd.read_csv(os.path.join('simulate', 'metric', f'metric_drive_routes_day_{day}.csv'))
served_df = pd.read_csv(os.path.join('simulate', 'metric', f'metric_client_served_day_{day}.csv'))
requests_df = pd.read_csv(os.path.join('simulate', 'metric', f'metric_client_requests_day_{day}.csv'))

# === Metric 1: Total waste collected ===
total_waste_collected = unloads_df['capacity'].sum()

# === Metric 2: Vehicle distance travelled ===
distances = unloads_df['dist_traveled'].tolist()
total_distance = sum(distances)
avg_distance = mean(distances)
median_distance = median(distances)
std_distance = stdev(distances) if len(distances) > 1 else 0
min_distance = min(distances) if distances else 0
max_distance = max(distances) if distances else 0

# === Metric 3: Vehicle collection time (drive time) ===
# Filter out depot to unload and unload to depot trips
collection_routes = routes_df[~routes_df['start_loc'].isin(['depot', 'unload'])]
drive_times = collection_routes['drive_time'].tolist()
total_drive_time = sum(drive_times)
avg_drive_time = mean(drive_times)
median_drive_time = median(drive_times)
std_drive_time = stdev(drive_times) if len(drive_times) > 1 else 0
min_drive_time = min(drive_times) if drive_times else 0
max_drive_time = max(drive_times) if drive_times else 0

# === Metric 4: Client serve time (request to serve time) ===
# Merge requests with first successful service for each client
first_requests = requests_df.sort_values(by='request_time').drop_duplicates(subset=['client_id'])
merged = pd.merge(served_df, first_requests, on='client_id', suffixes=('_served', '_requested'))

# Filter only the first overflow request (or closest request before serve time)
merged['serve_delay'] = merged['served_time'] - merged['request_time']
valid_delays = merged[merged['serve_delay'] >= 0]  # ensure we don't count serve before request
serve_times = valid_delays['serve_delay'].tolist()
total_serve_time = sum(serve_times)
avg_serve_time = mean(serve_times) if serve_times else 0
median_serve_time = median(serve_times) if serve_times else 0
std_serve_time = stdev(serve_times) if len(serve_times) > 1 else 0
min_serve_time = min(serve_times) if serve_times else 0
max_serve_time = max(serve_times) if serve_times else 0

# === Output ===
print(f"1. Total Waste Collected: {total_waste_collected} units")

print(f"\n2. Vehicle Distance Traveled:")
print(f"   Total = {total_distance}")
print(f"   Avg = {avg_distance:.2f}")
print(f"   Median = {median_distance}")
print(f"   Std Dev = {std_distance:.2f}")
print(f"   Min = {min_distance}")
print(f"   Max = {max_distance}")

print(f"\n3. Vehicle Collection Time (Drive Time):")
print(f"   Total = {total_drive_time}")
print(f"   Avg = {avg_drive_time:.2f}")
print(f"   Median = {median_drive_time}")
print(f"   Std Dev = {std_drive_time:.2f}")
print(f"   Min = {min_drive_time}")
print(f"   Max = {max_drive_time}")

print(f"\n4. Client Serve Time:")
print(f"   Total = {total_serve_time}")
print(f"   Avg = {avg_serve_time:.2f}")
print(f"   Median = {median_serve_time}")
print(f"   Std Dev = {std_serve_time:.2f}")
print(f"   Min = {min_serve_time}")
print(f"   Max = {max_serve_time}")
