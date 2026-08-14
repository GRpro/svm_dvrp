#!/usr/bin/env python3
"""Draw and write shared random extra-request tapes for the wait-vs-km ensemble."""

from __future__ import annotations

import argparse
import csv
import random
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from experiments.simulate_kyiv_pechersk.config import HORIZON_SECONDS

EXTRA_LITRES = 1100
LOADS = (10, 30, 50)
REPS = 5
TAPE_SEED = 0
TAPE_FIELDS = ("id", "lat", "lon", "cap", "time_s")
_CLIENT_TOKEN = re.compile(r'1`"([^"]+)"@0')
_SKIP_LOCS = {"depot", "unload"}


def load_yards(baseline: Path) -> list[dict[str, float | str]]:
    clients = set(_CLIENT_TOKEN.findall((baseline / "clients.txt").read_text(encoding="utf-8")))
    yards: list[dict[str, float | str]] = []
    with (baseline / "locations.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            name = row["name"]
            if name in _SKIP_LOCS or name not in clients:
                continue
            yards.append(
                {"id": name, "lat": float(row["lat"]), "lon": float(row["lon"])}
            )
    yards.sort(key=lambda yard: (str(yard["id"])))
    return yards


def draw_tape(
    yards: list[dict[str, float | str]],
    n: int,
    rep: int,
    seed: int = TAPE_SEED,
) -> list[dict[str, str]]:
    if n > len(yards):
        raise ValueError(f"need {n} distinct yards, pool has {len(yards)}")
    rng = random.Random(seed * 1_000_003 + n * 1_003 + rep)
    chosen = rng.sample(yards, n)
    rows = []
    for yard in chosen:
        rows.append(
            {
                "id": str(yard["id"]),
                "lat": f"{float(yard['lat']):.7f}",
                "lon": f"{float(yard['lon']):.7f}",
                "cap": str(EXTRA_LITRES),
                "time_s": str(rng.randrange(HORIZON_SECONDS)),
            }
        )
    return rows


def write_tape(
    yards: list[dict[str, float | str]],
    dest: Path,
    n: int,
    rep: int,
    seed: int = TAPE_SEED,
) -> list[dict[str, str]]:
    rows = draw_tape(yards, n, rep, seed)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(TAPE_FIELDS))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def load_tape(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def tape_path(root: Path, n: int, rep: int) -> Path:
    return root / "tapes" / f"n_{n}" / f"rep_{rep}.csv"


def write_all_tapes(
    baseline: Path,
    root: Path | None = None,
    seed: int = TAPE_SEED,
) -> list[Path]:
    dest_root = root or _HERE
    yards = load_yards(baseline)
    written: list[Path] = []
    for n in LOADS:
        for rep in range(REPS):
            path = tape_path(dest_root, n, rep)
            write_tape(yards, path, n, rep, seed)
            written.append(path)
    return written


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default=str(_HERE))
    parser.add_argument("--root", default=str(_HERE))
    parser.add_argument("--seed", type=int, default=TAPE_SEED)
    args = parser.parse_args(argv)
    paths = write_all_tapes(Path(args.baseline), Path(args.root), args.seed)
    print(f"Wrote {len(paths)} tapes under {args.root}/tapes")


if __name__ == "__main__":
    main()
