"""Dynamic-request metrics from ``metric_dynamic_requests.csv``.

CSV-only analyzer (never reads OCEL). Optional vs-batch comparison uses drive
CSVs under the same ``--root``. Handle-delay sensitivity is a documented
re-run procedure: change ``NetConfig.dynamic_handle_delay``, re-project, compare
``freeze_seconds`` / ``latency`` columns.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import pandas as pd

from swmdcvrptw.simulation_paths import SimulationPaths, parse_cli_root

_REPO = Path(__file__).resolve().parents[1]
_DEFAULT_CSV = "metric_dynamic_requests.csv"


def compute(
    path: str | Path,
    *,
    drive_actual: Optional[str | Path] = None,
    drive_expected: Optional[str | Path] = None,
    horizon_seconds: Optional[int] = None,
) -> None:
    df = pd.read_csv(path)
    print("\n=== DYNAMIC REQUEST OUTCOMES ===")
    if df.empty:
        print("(no dynamic Accept events in this run)")
        return

    outcomes = Counter(df["outcome"].fillna("unknown").astype(str))
    n = len(df)
    for name in (
        "inserted",
        "planner_ignored",
        "occ_abandoned",
        "leftover",
    ):
        count = int(outcomes.get(name, 0))
        share = 100.0 * count / n if n else 0.0
        print(f"  {name:18s} {count:4d}  ({share:5.1f}%)")
    for name, count in sorted(outcomes.items()):
        if name in ("inserted", "planner_ignored", "occ_abandoned", "leftover"):
            continue
        print(f"  {name:18s} {int(count):4d}")

    print("\n=== ATTEMPTS TO OUTCOME ===")
    if "attempts" in df.columns:
        for outcome, group in df.groupby("outcome"):
            attempts = group["attempts"].dropna()
            if attempts.empty:
                continue
            print(
                f"  {outcome}: mean={attempts.mean():.2f} "
                f"median={attempts.median():.1f} max={int(attempts.max())}"
            )

    print("\n=== ACCEPT → OUTCOME LATENCY (sim seconds) ===")
    lat = pd.to_numeric(df.get("latency"), errors="coerce").dropna()
    if lat.empty:
        print("  (none)")
    else:
        print(f"  mean={lat.mean():.1f} median={lat.median():.1f} max={lat.max():.0f}")

    print("\n=== APPLY FAIL REASONS ===")
    reasons = Counter(
        r for r in df.get("fail_reason", pd.Series(dtype=str)).fillna("").astype(str) if r
    )
    if not reasons:
        print("  (none)")
    else:
        for reason, count in reasons.most_common():
            print(f"  {reason}: {count}")

    freeze = pd.to_numeric(df.get("freeze_seconds"), errors="coerce").fillna(0)
    total_freeze = float(freeze.sum())
    print("\n=== FREEZE OCCUPANCY ===")
    print(f"  total freeze_seconds (sum over requests) = {total_freeze:.0f}")
    if horizon_seconds and horizon_seconds > 0:
        print(f"  fraction of horizon = {100.0 * total_freeze / horizon_seconds:.2f}%")
    else:
        print("  (pass horizon_seconds to report fraction of horizon)")

    leftovers = int(outcomes.get("leftover", 0))
    print(f"\n=== HORIZON LEFTOVERS ===\n  {leftovers}")

    print("\n=== ACCEPT DEDUP REJECTS ===")
    print(
        "  not evented (Accept guard is silent); count Accepts via rows above"
    )

    print("\n=== HANDLE-DELAY SENSITIVITY ===")
    print(
        "  Re-run with different NetConfig.dynamic_handle_delay, re-project OCEL,"
        " and compare freeze_seconds / latency columns."
    )

    if drive_actual is not None and drive_expected is not None:
        _print_vs_batch(Path(drive_actual), Path(drive_expected))


def _print_vs_batch(actual: Path, expected: Path) -> None:
    print("\n=== VS-BATCH DISTANCE / TIME ===")
    if not actual.is_file() or not expected.is_file():
        print(f"  skipped (need {actual.name} and expected drive/states under --root)")
        return
    # Prefer drive routes if both exist; expected may be vehicle_states only.
    try:
        act = pd.read_csv(actual)
    except Exception as exc:  # pragma: no cover
        print(f"  error reading actual: {exc}")
        return
    if "drive_distance" in act.columns and "drive_time" in act.columns:
        print(
            f"  actual total distance={act['drive_distance'].sum()} "
            f"time={act['drive_time'].sum()}"
        )
    # Expected batch reference is often vehicle_states; report row counts.
    try:
        exp = pd.read_csv(expected)
        print(f"  expected artifact rows={len(exp)} ({expected.name})")
        if "drive_distance" in exp.columns:
            print(
                f"  expected total distance={exp['drive_distance'].sum()} "
                f"time={exp['drive_time'].sum()}"
            )
            print(
                f"  delta distance={act['drive_distance'].sum() - exp['drive_distance'].sum()} "
                f"time={act['drive_time'].sum() - exp['drive_time'].sum()}"
            )
    except Exception as exc:  # pragma: no cover
        print(f"  error reading expected: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dynamic-request metrics from metric_dynamic_requests.csv"
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Dynamic-requests CSV (default: <root>/metric/metric_dynamic_requests.csv)",
    )
    parser.add_argument(
        "--root",
        type=parse_cli_root,
        default=None,
        help="Simulation run root (default: <repo>/simulate; blank → default)",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=None,
        help="Horizon seconds for freeze occupancy fraction (optional)",
    )
    args = parser.parse_args(argv)

    paths = SimulationPaths.from_cli_root(args.root, _REPO)
    csv_path = Path(args.csv) if args.csv is not None else paths.metric_dir / _DEFAULT_CSV
    if not csv_path.is_file():
        print(f"error: CSV not found: {csv_path}", file=sys.stderr)
        return 1

    drive_actual = paths.metric_dir / "metric_drive_routes.csv"
    drive_expected = paths.metric_dir / "metric_drive_routes.csv"
    # Prefer pretrained expected vehicle states under model/ when present.
    expected_states = paths.metric_vehicle_states_expected()
    compute(
        csv_path,
        drive_actual=drive_actual if drive_actual.is_file() else None,
        drive_expected=expected_states if expected_states.is_file() else (
            drive_expected if drive_expected.is_file() else None
        ),
        horizon_seconds=args.horizon,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
