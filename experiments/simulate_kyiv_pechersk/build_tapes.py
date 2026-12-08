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
LOADS = (10, 20, 30, 40, 50)
REPS = 5
TAPE_SEED = 0
TAPE_FIELDS = ("id", "lat", "lon", "cap", "time_s")
_CLIENT_TOKEN = re.compile(r'1`"([^"]+)"@0')
_SKIP_LOCS = {"depot", "unload"}


def parse_loads(raw: str | None) -> tuple[int, ...]:
    """Parse ``10,20``-style load lists; blank → full ``LOADS``."""
    if raw is None or not str(raw).strip():
        return LOADS
    loads = tuple(int(part.strip()) for part in str(raw).split(",") if part.strip())
    if not loads:
        raise ValueError("loads list is empty")
    unknown = [n for n in loads if n not in LOADS]
    if unknown:
        raise ValueError(f"unknown load(s) {unknown}; allowed {list(LOADS)}")
    return loads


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
    loads: tuple[int, ...] | None = None,
) -> list[Path]:
    dest_root = root or _HERE
    yards = load_yards(baseline)
    chosen = loads if loads is not None else LOADS
    written: list[Path] = []
    for n in chosen:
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
    parser.add_argument(
        "--loads",
        default=None,
        help=f"Comma-separated loads to write (default: all {list(LOADS)}). "
        "Example: --loads 20,40 writes only those folders.",
    )
    args = parser.parse_args(argv)
    loads = parse_loads(args.loads)
    paths = write_all_tapes(Path(args.baseline), Path(args.root), args.seed, loads=loads)
    print(f"Wrote {len(paths)} tapes under {args.root}/tapes (loads={list(loads)})")


if __name__ == "__main__":
    main()
