"""Download Google Maps distance-matrix samples into ``route_states.csv``."""

from __future__ import annotations

import argparse
import csv
import os
import time
from datetime import datetime, timedelta

import googlemaps
from dotenv import load_dotenv


def load_locations_csv(file_path: str) -> dict:
    locations = {}
    with open(file_path, newline="") as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row["name"]
            lat = float(row["lat"])
            lon = float(row["lon"])
            locations[name] = (lat, lon)
    return locations


def time_step_hours():
    for i in range(0, 24, 3):
        yield i


def chunks(lst, size):
    for i in range(0, len(lst), size):
        yield lst[i : i + size]


def calculate_batch_size(total_locations, max_elements):
    for size in range(min(total_locations, 25), 0, -1):
        if size * size <= max_elements:
            return size
    return 1


def download_route_states(
    locations_path: str,
    output_path: str,
    *,
    week_days: int = 7,
    max_elements: int = 100,
) -> None:
    load_dotenv()
    locations = load_locations_csv(locations_path)

    today = datetime.now()
    days_ahead = 0 - today.weekday() + 7
    if days_ahead <= 0:
        days_ahead += 7
    start_date = (today + timedelta(days=days_ahead)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    print("Start date:", start_date)

    api_key = os.getenv("API_KEY")
    gmaps = googlemaps.Client(key=api_key)

    location_names = list(locations.keys())
    location_coords = [locations[name] for name in location_names]
    batch_size = calculate_batch_size(len(locations), max_elements)
    print(f"Using batch size: {batch_size}")

    csv_rows = []
    for day_offset in range(week_days):
        for hour in time_step_hours():
            query_time = start_date + timedelta(days=day_offset, hours=hour)
            relative_seconds = int((query_time - start_date).total_seconds())
            print(f"\nQuerying for {query_time}")

            for origin_batch in chunks(
                list(zip(location_names, location_coords)), batch_size
            ):
                origin_names, origin_coords = zip(*origin_batch)
                for dest_batch in chunks(
                    list(zip(location_names, location_coords)), batch_size
                ):
                    dest_names, dest_coords = zip(*dest_batch)

                    if len(origin_names) * len(dest_names) > max_elements:
                        raise Exception("Invalid batch size")

                    origin_coords_str = [f"{lat},{lon}" for lat, lon in origin_coords]
                    dest_coords_str = [f"{lat},{lon}" for lat, lon in dest_coords]

                    try:
                        matrix = gmaps.distance_matrix(
                            origins=origin_coords_str,
                            destinations=dest_coords_str,
                            mode="driving",
                            departure_time=query_time,
                        )

                        for i, origin in enumerate(origin_names):
                            for j, destination in enumerate(dest_names):
                                if origin == destination:
                                    continue
                                row = matrix["rows"][i]["elements"][j]
                                if row["status"] == "OK":
                                    distance_m = row["distance"]["value"]
                                    duration_s = row["duration"]["value"]
                                    duration_traffic_s = row.get(
                                        "duration_in_traffic", {}
                                    ).get("value", duration_s)

                                    csv_rows.append(
                                        {
                                            "from": origin,
                                            "to": destination,
                                            "distance_m": distance_m,
                                            "duration_s": duration_s,
                                            "duration_traffic_s": duration_traffic_s,
                                            "time_s": relative_seconds,
                                        }
                                    )
                                    print(
                                        f"{origin} → {destination} recorded at {relative_seconds}s"
                                    )
                                else:
                                    print(f"{origin} → {destination}: No data")

                        time.sleep(1)
                    except Exception as e:
                        print(f"Error on batch {origin_batch} → {dest_batch}: {e}")
                        continue

    with open(output_path, "w", newline="") as csvfile:
        fieldnames = [
            "from",
            "to",
            "distance_m",
            "duration_s",
            "duration_traffic_s",
            "time_s",
        ]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)

    print(f"Data saved to {output_path}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="locations.csv",
        help="Locations CSV (default: locations.csv)",
    )
    parser.add_argument(
        "--output",
        default="route_states.csv",
        help="Output route-states CSV (default: route_states.csv)",
    )
    args = parser.parse_args(argv)
    download_route_states(args.input, args.output)


if __name__ == "__main__":
    main()
