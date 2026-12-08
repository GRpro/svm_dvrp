"""Convert a KML placemark file to ``locations.csv``."""

from __future__ import annotations

import argparse
import csv
import xml.etree.ElementTree as ET
from pathlib import Path


def parse_kml(file_path: str | Path) -> list[dict]:
    ns = {"kml": "http://www.opengis.net/kml/2.2"}
    tree = ET.parse(file_path)
    root = tree.getroot()

    placemarks = []
    for placemark in root.findall(".//kml:Placemark", ns):
        name = placemark.find("kml:name", ns).text
        coord_text = placemark.find(".//kml:coordinates", ns).text.strip()
        lon, lat, *_ = map(float, coord_text.split(","))
        placemarks.append({"name": name, "lat": lat, "lon": lon})
    return placemarks


def write_locations_csv(placemarks: list[dict], output_path: str | Path) -> None:
    with open(output_path, "w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(["name", "lat", "lon"])
        for p in placemarks:
            writer.writerow([p["name"], p["lat"], p["lon"]])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="SWM bins.kml",
        help="KML placemark file (default: SWM bins.kml)",
    )
    parser.add_argument(
        "--output",
        default="locations.csv",
        help="Output CSV path (default: locations.csv)",
    )
    args = parser.parse_args(argv)

    placemarks = parse_kml(args.input)
    for p in placemarks:
        print(f"{p['name']},{p['lat']},{p['lon']}")
    write_locations_csv(placemarks, args.output)
    print(f"Wrote {len(placemarks)} locations → {args.output}")


if __name__ == "__main__":
    main()
