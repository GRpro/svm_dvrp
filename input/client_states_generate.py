import argparse
import csv
import os
from typing import Iterable, Dict, Tuple, List, Optional

from common.datatype import ClientContract, get_client_ids, init_client_contracts


def load_clients_from_csv(file_path):
    clients = []
    with open(file_path, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row['name']
            if name.startswith('c'):
                clients.append(name)
    return clients

load = 200 # dm3

def generate_capacity_growth(locations_file, output_file, client_params, duration=7 * 86400):
    clients = load_clients_from_csv(locations_file)

    client_caps = {client: client_params.get(client, {'initial_capacity': 0})['initial_capacity'] for client in clients}
    client_times = {client: 0 for client in clients}
    client_periods = {client: client_params.get(client, {'period': 3600})['period'] for client in clients}

    records = []

    while any(client_times[c] <= duration for c in clients):
        for c in clients:
            period = client_periods[c]
            cap = client_caps[c]
            time = client_times[c]

            if time <= duration:
                records.append({'id': c, 'cap': cap, 'time_s': time})
                client_caps[c] = load
                client_times[c] += period

    records.sort(key=lambda x: x['time_s'])

    with open(output_file, 'w', newline='') as csvfile:
        fieldnames = ['id', 'cap', 'time_s']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    print(f"Generated {len(records)} client state records → {output_file}")

# Example usage
# client_params = {
#     f'c{i}': {'initial_capacity': 0, 'period': 7200}
#     for i in range(1, 11)
# }
#
# generate_capacity_growth('locations.csv', 'client_states.csv', client_params)



def generate_cascaded_fill_increments(
    contracts: List[ClientContract],
    horizon_start: int = 0,
    horizon_end: Optional[int] = None,
    default_period: int = 3600,
    default_initial_level: int = 0,
    just_before_window_start: bool = True,   # put latest chunk at start-1 if possible
    merge_same_timestamp: bool = True        # sum chunks at same (client, time)
) -> List[Dict[str, int]]:
    """
    For each client:
      - sort windows by start (s1 < s2 < ...).
      - for window k, place exactly `num_collections_k` chunks of size `capacity_per_collection`.
      - allowed time span for window k is [s_{k-1}, s_k), or [horizon_start, s_1) for the first window.
      - schedule chunks latest-first separated by `default_period`; if not enough room,
        put remaining chunks at the earliest allowed time.
      - if `default_initial_level` > 0, add it at horizon_start as a single delta.

    This produces deterministic, compact increments and avoids huge dumps at t=0 that came
    from using tiny per-tick increments that couldn’t fit in time.
    """
    if horizon_end is not None and horizon_end < horizon_start:
        raise ValueError("horizon_end must be >= horizon_start")

    def clamp_time(t: int) -> int:
        if t < horizon_start:
            return horizon_start
        if horizon_end is not None and t > horizon_end:
            return horizon_end
        return t

    events: Dict[Tuple[str, int], int] = {}

    def emit(cid: str, t: int, delta: int):
        if delta <= 0:
            return
        t = clamp_time(t)
        if merge_same_timestamp:
            events[(cid, t)] = events.get((cid, t), 0) + delta
        else:
            # still aggregate, but caller can disable merging if they prefer to post-process
            events[(cid, t)] = events.get((cid, t), 0) + delta

    for cc in contracts:
        cap = int(cc.capacity_per_collection)
        if cap <= 0:
            continue

        # Initial level (if any) at horizon_start
        if default_initial_level > 0:
            emit(cc.client_id, horizon_start, int(default_initial_level))

        wins = sorted(cc.collection_windows, key=lambda w: (w.start_time, w.end_time))
        prev_start = horizon_start

        for w in wins:
            if w.num_collections <= 0:
                prev_start = max(prev_start, w.start_time)
                continue

            earliest = max(horizon_start, prev_start)
            latest   = w.start_time - (1 if (just_before_window_start and w.start_time > horizon_start) else 0)

            if horizon_end is not None:
                earliest = min(earliest, horizon_end)
                latest   = min(latest,   horizon_end)

            # If there is no room in time, drop all chunks at earliest.
            if latest < earliest:
                emit(cc.client_id, earliest, cap * w.num_collections)
                prev_start = max(prev_start, w.start_time)
                continue

            # Place chunks latest-first with period spacing.
            chunks_needed = int(w.num_collections)
            t = latest
            placed = 0
            while placed < chunks_needed and t >= earliest:
                emit(cc.client_id, t, cap)
                placed += 1
                t -= default_period

            # If we ran out of time steps, put remaining chunks at earliest.
            if placed < chunks_needed:
                emit(cc.client_id, earliest, cap * (chunks_needed - placed))

            prev_start = max(prev_start, w.start_time)

    # Pack as sorted rows
    rows = [{'id': cid, 'delta': delta, 'time_s': t}
            for (cid, t), delta in events.items()]
    rows.sort(key=lambda r: (r['time_s'], r['id']))
    return rows

def write_fill_increments_csv(
    rows: Iterable[Dict[str, int]],
    csv_path: str,
    *,
    column_name: str = "delta"  # change to "cap" if a legacy tool expects that name
) -> None:
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", column_name, "time_s"])
        writer.writeheader()
        for r in rows:
            writer.writerow({"id": r["id"], column_name: r["delta"], "time_s": r["time_s"]})


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate client fill-increment CSV from contracts.")
    parser.add_argument(
        "--locations",
        default="locations.csv",
        help="Locations CSV used to list client ids (default: locations.csv)",
    )
    parser.add_argument(
        "--contracts",
        default=os.path.join("simulate", "inputs", "client_contracts.csv"),
        help="Client contracts CSV (default: simulate/inputs/client_contracts.csv)",
    )
    parser.add_argument(
        "--output",
        default="client_states.csv",
        help="Output client-states CSV (default: client_states.csv)",
    )
    args = parser.parse_args(argv)

    client_ids = get_client_ids(args.locations)
    client_contracts = init_client_contracts(args.contracts, client_ids)
    client_fill_increments = generate_cascaded_fill_increments(contracts=client_contracts)
    write_fill_increments_csv(client_fill_increments, args.output)
    print(f"Wrote {len(client_fill_increments)} rows → {args.output}")


if __name__ == "__main__":
    main()