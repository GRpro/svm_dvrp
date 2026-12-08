#!/usr/bin/env python3
"""Derive Pechersky ТПВ and СФ ClientContracts from ``containers.csv``.

Each mixed yard contributes only the matching waste-type slot. Same merged
address + coordinates collapse to one client; the same address at distinct
coordinates gets a ``#2`` / ``#3`` suffix. Fortnightly and accumulation
frequencies are skipped (7-day contracts only).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from common.datatype import ClientContract, ClientContractWindow, ClientContracts

PECHERSK_CATUTTC = "UA80000000000624772"
DAY_SECONDS = 86_400
NIGHT_SECONDS = 36_000  # 22:00 → 08:00
WEEK_END_SECONDS = 6 * DAY_SECONDS + NIGHT_SECONDS  # next Sunday 08:00
FILL_BEFORE_COLLECTION = 0.99
FILL_CAP_MAX = 990  # full threshold; overflow is 1100 L per СФ can
WASTE_TPV = "ТПВ"
WASTE_SF = "СФ"
DEPOT_LAT = 50.5068719
DEPOT_LON = 30.3957831
UNLOAD_LAT = 50.2238
UNLOAD_LON = 30.5097
DAY_FIELDS = (
    "mondaySchedule",
    "tuesdaySchedule",
    "wednesdaySchedule",
    "thursdaySchedule",
    "fridaySchedule",
    "saturdaySchedule",
    "sundaySchedule",
)
DERIVED_FIELDS = (
    "client_id",
    "uids",
    "waste_type",
    "lat",
    "lon",
    "address",
    "cans_count_type",
    "volume_l",
    "mon",
    "tue",
    "wed",
    "thu",
    "fri",
    "sat",
    "sun",
    "cleaningFrequency",
)


def split_slots(value: str | None) -> list[str]:
    if value is None or value.strip() in ("", "null"):
        return []
    sep = ";" if ";" in value else ","
    return [part.strip() for part in value.split(sep) if part.strip() != ""]


def is_weekly_frequency(freq: str) -> bool:
    text = (freq or "").strip().lower()
    if "накопич" in text:
        return False
    if "1 та 3" in text or "2 та 4" in text:
        return False
    return "на тиждень" in text


def yard_address(row: dict[str, str]) -> str:
    bits = [
        (row.get("addressThoroughfare") or "").strip(),
        (row.get("addressLocatorDesignator") or "").strip(),
        (row.get("addressLocatorBuilding") or "").strip(),
    ]
    return " ".join(b for b in bits if b and b != "null")


def parse_coord(value: str | None) -> float | None:
    if value is None or value.strip() in ("", "null"):
        return None
    return float(value)


def slot_frequency(row: dict[str, str], index: int) -> str:
    freqs = split_slots(row.get("cleaningFrequency"))
    if not freqs:
        return ""
    if index < len(freqs):
        return freqs[index]
    return freqs[0]


def slot_int(parts: list[str], index: int, default: int = 0) -> int:
    if index >= len(parts) or parts[index] in ("", "null"):
        return default
    return int(float(parts[index]))


def slot_volume_l(row: dict[str, str], index: int) -> int | None:
    volumes = split_slots(row.get("cansVolume"))
    if index >= len(volumes):
        return None
    return int(round(float(volumes[index])))


@dataclass
class YardStream:
    uids: list[str]
    waste_type: str
    lat: float
    lon: float
    address: str
    volume_l: int
    cans: int
    days: list[int]
    frequency: str
    client_id: str = ""

    def merge(self, other: "YardStream") -> None:
        if other.volume_l != self.volume_l:
            raise ValueError(
                f"cannot merge {self.address} {self.waste_type}: "
                f"volumes {self.volume_l} vs {other.volume_l}"
            )
        self.uids.extend(other.uids)
        self.cans += other.cans
        self.days = [a + b for a, b in zip(self.days, other.days)]

    def as_derived_row(self) -> dict[str, str]:
        return {
            "client_id": self.client_id,
            "uids": ";".join(self.uids),
            "waste_type": self.waste_type,
            "lat": f"{self.lat:.6f}",
            "lon": f"{self.lon:.6f}",
            "address": self.address,
            "cans_count_type": str(self.cans),
            "volume_l": str(self.volume_l),
            "mon": str(self.days[0]),
            "tue": str(self.days[1]),
            "wed": str(self.days[2]),
            "thu": str(self.days[3]),
            "fri": str(self.days[4]),
            "sat": str(self.days[5]),
            "sun": str(self.days[6]),
            "cleaningFrequency": self.frequency,
        }

    def to_night_contract(self) -> ClientContract:
        """Map civil weekday flags onto overnight windows from Sunday 22:00.

        Monday ``days[0]`` → Mon 22:00–Tue 08:00; Sunday ``days[6]`` → week-start
        Sun 22:00–Mon 08:00.
        """
        windows = []
        for civil_day, count in enumerate(self.days):
            if count <= 0:
                continue
            night = (civil_day + 1) % 7
            start = night * DAY_SECONDS
            windows.append(
                ClientContractWindow(
                    start_time=start,
                    end_time=start + NIGHT_SECONDS,
                    num_collections=count,
                )
            )
        windows.sort(key=lambda w: w.start_time)
        return ClientContract(
            client_id=self.client_id,
            collection_windows=windows,
            capacity_per_collection=self.volume_l,
        )

    def to_contract(self) -> ClientContract:
        windows = [
            ClientContractWindow(
                start_time=day * DAY_SECONDS,
                end_time=(day + 1) * DAY_SECONDS,
                num_collections=count,
            )
            for day, count in enumerate(self.days)
            if count > 0
        ]
        return ClientContract(
            client_id=self.client_id,
            collection_windows=windows,
            capacity_per_collection=self.volume_l,
        )


def extract_slots(row: dict[str, str], waste_type: str) -> list[YardStream]:
    types = split_slots(row.get("wasteType"))
    counts = split_slots(row.get("cansCountType"))
    lat = parse_coord(row.get("lat"))
    lon = parse_coord(row.get("lon"))
    address = yard_address(row)
    if lat is None or lon is None or not address:
        return []
    out: list[YardStream] = []
    for index, kind in enumerate(types):
        if kind != waste_type:
            continue
        freq = slot_frequency(row, index)
        if not is_weekly_frequency(freq):
            continue
        volume = slot_volume_l(row, index)
        if volume is None:
            continue
        days = [slot_int(split_slots(row.get(field)), index) for field in DAY_FIELDS]
        if sum(days) <= 0:
            continue
        out.append(
            YardStream(
                uids=[row["uid"]],
                waste_type=waste_type,
                lat=lat,
                lon=lon,
                address=address,
                volume_l=volume,
                cans=slot_int(counts, index, default=1),
                days=days,
                frequency=freq,
            )
        )
    return out


def _coord_key(stream: YardStream) -> tuple[float, float]:
    return (round(stream.lat, 6), round(stream.lon, 6))


def merge_and_name(streams: list[YardStream]) -> list[YardStream]:
    grouped: dict[tuple[str, float, float, int], YardStream] = {}
    for stream in streams:
        key = (stream.address, *_coord_key(stream), stream.volume_l)
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = stream
        else:
            existing.merge(stream)
    named = list(grouped.values())
    by_address: dict[str, list[YardStream]] = defaultdict(list)
    for stream in named:
        by_address[stream.address].append(stream)
    for address, group in by_address.items():
        group.sort(key=lambda s: (min(s.uids), *_coord_key(s)))
        if len(group) == 1:
            group[0].client_id = address
            continue
        for i, stream in enumerate(group, start=1):
            stream.client_id = address if i == 1 else f"{address} #{i}"
    named.sort(key=lambda s: s.client_id)
    return named


def pechersk_rows(containers_path: Path) -> list[dict[str, str]]:
    with containers_path.open(newline="", encoding="utf-8-sig") as handle:
        return [
            row
            for row in csv.DictReader(handle)
            if row.get("CATUTTC") == PECHERSK_CATUTTC
        ]


def build_streams(rows: list[dict[str, str]], waste_type: str) -> list[YardStream]:
    extracted: list[YardStream] = []
    for row in rows:
        extracted.extend(extract_slots(row, waste_type))
    return merge_and_name(extracted)


def write_derived(path: Path, streams: list[YardStream]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(DERIVED_FIELDS))
        writer.writeheader()
        for stream in streams:
            writer.writerow(stream.as_derived_row())


def write_contracts(path: Path, streams: list[YardStream]) -> None:
    contracts = ClientContracts([s.to_contract() for s in streams])
    with path.open("w", newline="", encoding="utf-8") as handle:
        contracts.to_csv_fd(handle)


def write_locations(path: Path, streams: list[YardStream]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "lat", "lon"])
        writer.writeheader()
        for stream in streams:
            writer.writerow(
                {"name": stream.client_id, "lat": f"{stream.lat:.6f}", "lon": f"{stream.lon:.6f}"}
            )


def night_collection_windows() -> list[tuple[int, int]]:
    return [(n * DAY_SECONDS, n * DAY_SECONDS + NIGHT_SECONDS) for n in range(7)]


def write_night_collection_windows(path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["start_time", "end_time"])
        writer.writeheader()
        for start, end in night_collection_windows():
            writer.writerow({"start_time": start, "end_time": end})


def fill_rows_99pct_before_collection(contracts: list[ClientContract]) -> list[dict[str, int]]:
    """One increment per night: 99% of that night's contracted volume, at window start."""
    rows: list[dict[str, int]] = []
    for contract in contracts:
        cap = contract.capacity_per_collection
        for window in contract.collection_windows:
            litres = int(round(FILL_BEFORE_COLLECTION * cap * window.num_collections))
            litres = min(litres, FILL_CAP_MAX)
            if litres <= 0:
                continue
            rows.append(
                {
                    "id": contract.client_id,
                    "cap": litres,
                    "time_s": max(0, window.start_time),
                }
            )
    rows.sort(key=lambda r: (r["time_s"], r["id"]))
    return rows


def write_vehicle_contracts(path: Path, count: int) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "vehicle_id",
                "max_working_time",
                "min_rest_time_between_working_periods",
                "max_collections_per_working_period",
            ],
        )
        writer.writeheader()
        for i in range(1, count + 1):
            writer.writerow(
                {
                    "vehicle_id": f"v{i}",
                    "max_working_time": 28800,
                    "min_rest_time_between_working_periods": 7200,
                    "max_collections_per_working_period": 0,
                }
            )


def derive(
    containers_path: Path,
    output_dir: Path,
    *,
    tpv_vehicles: int = 5,
    sf_vehicles: int = 1,
    include_tpv: bool = False,
) -> dict[str, int]:
    rows = pechersk_rows(containers_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    streams_to_write: list[tuple[str, str, int]] = [
        (WASTE_SF, "sf", sf_vehicles),
    ]
    if include_tpv:
        streams_to_write.insert(0, (WASTE_TPV, "tpv", tpv_vehicles))
    for waste_type, stem, n_vehicles in streams_to_write:
        streams = build_streams(rows, waste_type)
        write_derived(output_dir / f"pechersky_{stem}.csv", streams)
        write_contracts(output_dir / f"pechersky_{stem}_client_contracts.csv", streams)
        write_locations(output_dir / f"locations_{stem}.csv", streams)
        write_vehicle_contracts(output_dir / f"vehicle_contracts_{stem}.csv", n_vehicles)
        counts[stem] = len(streams)
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--containers",
        default=str(_REPO / "experiments" / "containers.csv"),
        help="Kyiv open-data containers.csv (default: experiments/containers.csv)",
    )
    parser.add_argument(
        "--output-dir",
        default=str(_HERE),
        help="Output folder (default: this directory)",
    )
    parser.add_argument(
        "--include-tpv",
        action="store_true",
        help="Also write ТПВ contracts (default: СФ only)",
    )
    args = parser.parse_args(argv)
    counts = derive(
        Path(args.containers),
        Path(args.output_dir),
        include_tpv=args.include_tpv,
    )
    if "tpv" in counts:
        print(f"ТПВ clients: {counts['tpv']}")
    print(f"СФ clients: {counts['sf']}")


if __name__ == "__main__":
    main()
