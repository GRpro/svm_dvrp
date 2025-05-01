import time
from datetime import datetime, timedelta
import googlemaps
import csv
from dotenv import load_dotenv
import os

load_dotenv()

def load_locations_csv(file_path):
    locations = {}
    with open(file_path, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row['name']
            lat = float(row['lat'])
            lon = float(row['lon'])
            locations[name] = (lat, lon)
    return locations


locations = load_locations_csv('locations.csv')

# Calculate next Monday 00:00
today = datetime.now()
days_ahead = 0 - today.weekday() + 7
if days_ahead <= 0:
    days_ahead += 7
start_date = (today + timedelta(days=days_ahead)).replace(hour=0, minute=0, second=0, microsecond=0)
print("Start date:", start_date)

API_KEY = os.getenv('API_KEY')
gmaps = googlemaps.Client(key=API_KEY)
results = []

location_names = list(locations.keys())
location_coords = [locations[name] for name in location_names]

week_days = 7
max_elements = 100  # Standard account limit

def time_step_hours():
    for i in range(0, 24, 2):  # 2-hour intervals
        yield i


def chunks(lst, size):
    """Yield successive chunks of size `size` from list `lst`."""
    for i in range(0, len(lst), size):
        yield lst[i:i + size]


def calculate_batch_size(total_locations, max_elements):
    """Determine max batch size that fits within max_elements."""
    for size in range(min(total_locations, 25), 0, -1):
        if size * size <= max_elements:
            return size
    return 1


batch_size = calculate_batch_size(len(locations), max_elements)
print(f"Using batch size: {batch_size}")

output_lines = []

for day_offset in range(week_days):
    for hour in time_step_hours():
        query_time = start_date + timedelta(days=day_offset, hours=hour)
        relative_seconds = (query_time - start_date).total_seconds()
        print(f"\nQuerying for {query_time}")

        for origin_batch in chunks(list(zip(location_names, location_coords)), batch_size):
            origin_names, origin_coords = zip(*origin_batch)
            for dest_batch in chunks(list(zip(location_names, location_coords)), batch_size):
                dest_names, dest_coords = zip(*dest_batch)

                # skip oversized batch combinations
                if len(origin_names) * len(dest_names) > max_elements:
                    raise Exception("Invalid batch size")

                # Convert to 'lat,lon' string format
                origin_coords_str = [f"{lat},{lon}" for lat, lon in origin_coords]
                dest_coords_str = [f"{lat},{lon}" for lat, lon in dest_coords]

                try:
                    matrix = gmaps.distance_matrix(
                        origins=origin_coords_str,
                        destinations=dest_coords_str,
                        mode='driving',
                        departure_time=query_time
                    )

                    for i, origin in enumerate(origin_names):
                        for j, destination in enumerate(dest_names):
                            if origin == destination:
                                continue
                            row = matrix['rows'][i]['elements'][j]
                            if row['status'] == 'OK':
                                distance_m = row['distance']['value']
                                duration_s = row['duration']['value']
                                duration_traffic_s = row.get('duration_in_traffic', {}).get('value', duration_s)

                                line = f'1`{{from=\"{origin}\",to=\"{destination}\",e_dist={distance_m},e_time={duration_traffic_s}}}@{int(relative_seconds)}'
                                output_lines.append(line)
                                print(line)
                            else:
                                print(f"{origin} → {destination}: No data")

                    time.sleep(1)  # avoid hitting API limits

                except Exception as e:
                    print(f"Error on batch {origin_batch} → {dest_batch}: {e}")
                    continue

# Save to text file
with open('route_states.txt', 'w') as f:
    f.write('\n'.join(output_lines))

print("Data saved to route_states.txt")
