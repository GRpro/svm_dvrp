"""Split ``route_states.csv`` into CPN partition text files."""

from __future__ import annotations

import argparse
import csv
import glob
import os
from pathlib import Path


def split_csv_to_cpn_partitions(
    csv_file,
    output_dir="simulate",
    output_prefix="route_states_",
    partition_seconds=10800,
    partitions_index_name="route_states_partitions.txt",
):
    partitions = {}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(csv_file, newline="") as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            time_s = int(row["time_s"])
            partition_start = (time_s // partition_seconds) * partition_seconds

            cpn_line = (
                f'1`{{from="{row["from"]}",to="{row["to"]}",'
                f'e_dist={row["distance_m"]},e_time={row["duration_traffic_s"]}}}'
                f'@{row["time_s"]}'
            )
            partitions.setdefault(partition_start, []).append(cpn_line)

    for partition_start, lines in sorted(partitions.items()):
        filename = output_dir / f"{output_prefix}{partition_start}.txt"
        with open(filename, "w") as f:
            f.write("\n".join(lines))
        print(f"Written {len(lines)} lines to {filename}")

    with open(output_dir / partitions_index_name, "w") as f:
        for partition_start in sorted(partitions.keys()):
            f.write(f"1`{partition_start}@{partition_start}\n")

    print(f"All partitions saved under {output_dir} and {partitions_index_name} written.")


def remove_files_by_prefix(directory, prefix):
    pattern = os.path.join(directory, f"{prefix}*")
    files = glob.glob(pattern)
    for file_path in files:
        try:
            os.remove(file_path)
            print(f"Removed {file_path}")
        except Exception as e:
            print(f"Failed to remove {file_path}: {e}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="route_states.csv",
        help="Input route-states CSV (default: route_states.csv)",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory for partition files (the simulation run root)",
    )
    parser.add_argument(
        "--prefix",
        default="route_states_",
        help="Partition filename prefix (default: route_states_)",
    )
    parser.add_argument(
        "--clean-prefix",
        default="route_state",
        help="Prefix of existing files to delete before writing (default: route_state)",
    )
    args = parser.parse_args(argv)

    if not Path(args.input).is_file():
        raise SystemExit(f"Input not found: {args.input}")

    remove_files_by_prefix(args.output_dir, args.clean_prefix)
    split_csv_to_cpn_partitions(
        args.input,
        output_dir=args.output_dir,
        output_prefix=args.prefix,
    )


if __name__ == "__main__":
    main()
