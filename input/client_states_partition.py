"""Split ``client_states.csv`` into CPN partition text files."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from input.route_states_partition import remove_files_by_prefix


def split_client_states(
    csv_file,
    output_dir="simulate",
    output_prefix="client_states_",
    partition_seconds=7200,
    partitions_index_name="client_states_partitions.txt",
):
    partitions = {}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(csv_file, newline="") as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            time_s = int(row["time_s"])
            partition_start = (time_s // partition_seconds) * partition_seconds

            cpn_line = f'1`{{id="{row["id"]}",cap={row["cap"]}}}@{row["time_s"]}'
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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="client_states.csv",
        help="Input client-states CSV (default: client_states.csv)",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory for partition files (the simulation run root)",
    )
    parser.add_argument(
        "--prefix",
        default="client_states_",
        help="Partition filename prefix (default: client_states_)",
    )
    parser.add_argument(
        "--clean-prefix",
        default="client_state",
        help="Prefix of existing files to delete before writing (default: client_state)",
    )
    args = parser.parse_args(argv)

    if not Path(args.input).is_file():
        raise SystemExit(f"Input not found: {args.input}")

    remove_files_by_prefix(args.output_dir, args.clean_prefix)
    split_client_states(
        args.input,
        output_dir=args.output_dir,
        output_prefix=args.prefix,
    )


if __name__ == "__main__":
    main()
