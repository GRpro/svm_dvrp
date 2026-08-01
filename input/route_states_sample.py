"""Sample additional weeks of route-state CPN lines by time-shifting."""

from __future__ import annotations

import argparse
from pathlib import Path


def generate_sampled_weeks(
    input_file, output_file, weeks=5, seconds_per_week=604800
):
    with open(input_file, "r") as f:
        lines = [line.strip() for line in f if line.strip()]

    all_lines = lines.copy()

    for week in range(1, weeks + 1):
        shift = week * seconds_per_week
        for line in lines:
            if "@" not in line:
                continue
            record, time_part = line.rsplit("@", 1)
            try:
                original_time = int(time_part)
            except ValueError:
                continue
            new_time = original_time + shift
            all_lines.append(f"{record}@{new_time}")

    with open(output_file, "w") as f:
        for line in all_lines:
            f.write(line + "\n")

    print(
        f"Generated {len(all_lines)} records (original + {weeks} weeks) to {output_file}"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="route_states.txt",
        help="Input CPN route-state lines (default: route_states.txt)",
    )
    parser.add_argument(
        "--output",
        default="route_states_sampled.txt",
        help="Output sampled file (default: route_states_sampled.txt)",
    )
    parser.add_argument(
        "--weeks",
        type=int,
        default=5,
        help="Extra weeks to append (default: 5)",
    )
    args = parser.parse_args(argv)

    if not Path(args.input).is_file():
        raise SystemExit(f"Input not found: {args.input}")

    generate_sampled_weeks(args.input, args.output, weeks=args.weeks)


if __name__ == "__main__":
    main()
