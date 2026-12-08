#!/usr/bin/env python3
"""Materialize, simulate, and score cheapest-detour vs next-stop on shared tapes."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from experiments.simulate_kyiv_pechersk.aggregate_panel import (
    cell_metrics,
    load_planned_leave_ats,
    paired_deltas,
    planned_week_metres,
    require_panel,
    summarize,
    write_panel,
)
from experiments.simulate_kyiv_pechersk.build_tapes import (
    LOADS,
    REPS,
    load_tape,
    parse_loads,
    tape_path,
    write_all_tapes,
)
from experiments.simulate_kyiv_pechersk.materialize import materialize_extras

POLICIES = {
    "cheapest_detour": "DefaultDynamicAlgorithm",
    "next_stop": "NextStopDynamicAlgorithm",
}

# 2 h ticks: still a discrete sensor, half the Measure events of hourly.
SENSOR_PERIOD = 7_200
_MAX_AUTO_WORKERS = 6

_CONFIG = '''"""Ensemble cell {policy} (generated)."""

from __future__ import annotations

from swmdcvrptw.algorithms import {algo}
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths

CLIENT_CAP_FULL = 990
CLIENT_CAP_OVERFLOW = 1_100
HORIZON_SECONDS = 7 * 86400
SENSOR_PERIOD = 7_200


def build_config(paths: SimulationPaths) -> NetConfig:
    return NetConfig.from_defaults(
        batch_routes_path=paths.batch_routes(),
        dynamic_enabled=True,
        dynamic_algorithm={algo}(),
        horizon_seconds=HORIZON_SECONDS,
        dynamic_enable_at=0,
        dynamic_disable_at=HORIZON_SECONDS,
        dynamic_handle_delay=120,
        sensor_measure_period=SENSOR_PERIOD,
        client_cap_full=CLIENT_CAP_FULL,
        client_cap_overflow=CLIENT_CAP_OVERFLOW,
    )
'''


def auto_workers(requested: int = 0) -> int:
    """How many cells to simulate at once. Default uses cpu-1, capped for RAM."""
    if requested > 0:
        return requested
    cpus = os.cpu_count() or 1
    return max(1, min(cpus - 1, _MAX_AUTO_WORKERS))


def _run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=_REPO, check=True)


def write_cell_config(cell_root: Path, policy: str) -> None:
    (cell_root / "config.py").write_text(
        _CONFIG.format(policy=policy, algo=POLICIES[policy]),
        encoding="utf-8",
    )


def cell_dir(cells: Path, n: int, rep: int, policy: str) -> Path:
    return cells / f"n_{n}_r{rep}_{policy}"


def expected_cell_count(loads: tuple[int, ...] | None = None) -> int:
    return len(loads or LOADS) * REPS * len(POLICIES)


def result_metric(results: Path, n: int, rep: int, policy: str) -> Path:
    return results / f"n_{n}" / f"r{rep}" / policy / "metric"


def archive_metric(src_root: Path, dest: Path) -> None:
    src = src_root / "metric"
    if not (src / "metric_client_served.csv").is_file():
        raise FileNotFoundError(f"missing projected metrics under {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(src, tmp)
    if dest.exists():
        shutil.rmtree(dest)
    tmp.replace(dest)
    print(f"Archived → {dest}", flush=True)


def rematerialize_pair(
    baseline: Path,
    cells: Path,
    events: list[dict[str, str]],
    n: int,
    rep: int,
) -> dict[str, Path]:
    built: dict[str, Path] = {}
    for policy in POLICIES:
        cell = cell_dir(cells, n, rep, policy)
        if cell.exists():
            shutil.rmtree(cell)
        materialize_extras(baseline, cell, events)
        write_cell_config(cell, policy)
        (cell / "metric").mkdir(exist_ok=True)
        built[policy] = cell
    return built


def collect_panel(results: Path, loads: tuple[int, ...] | None = None) -> list[dict]:
    rows: list[dict] = []
    missing: list[str] = []
    planned = planned_week_metres()
    leave_ats = load_planned_leave_ats()
    chosen = loads if loads is not None else LOADS
    for n in chosen:
        for rep in range(REPS):
            tape = load_tape(tape_path(_HERE, n, rep))
            for policy in POLICIES:
                metric = result_metric(results, n, rep, policy)
                if not metric.is_dir():
                    missing.append(f"n_{n}/r{rep}/{policy}")
                    continue
                row = cell_metrics(
                    metric,
                    tape_events=tape,
                    planned_km_m=planned,
                    planned_leave_ats=leave_ats,
                )
                row.update({"n": n, "rep": rep, "policy": policy})
                rows.append(row)
    if missing:
        raise SystemExit(
            f"missing {len(missing)} result cell(s) (need {expected_cell_count(chosen)}): "
            + ", ".join(missing)
        )
    return rows


def simulate_cell(
    python: str,
    cell: Path,
    dest: Path,
    seed: int,
    label: str,
) -> str:
    print(f"Simulate {label}", flush=True)
    _run(
        [
            python,
            "run_sim_ocel.py",
            "--root",
            str(cell),
            "--seed",
            str(seed),
        ]
    )
    _run([python, "-m", "metric.ocel_project", "--root", str(cell)])
    archive_metric(cell, dest)
    return label


def run_jobs_parallel(
    jobs: list[tuple[str, Path, Path, int, str]],
    workers: int,
) -> None:
    if not jobs:
        return
    workers = max(1, min(workers, len(jobs)))
    print(f"Simulate {len(jobs)} cell(s) with {workers} worker(s)", flush=True)
    if workers == 1:
        for python, cell, dest, seed, label in jobs:
            simulate_cell(python, cell, dest, seed, label)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(simulate_cell, python, cell, dest, seed, label)
            for python, cell, dest, seed, label in jobs
        ]
        for fut in as_completed(futures):
            print(f"Done {fut.result()}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=_HERE)
    parser.add_argument("--cells", type=Path, default=_HERE / "cells")
    parser.add_argument("--results", type=Path, default=_HERE / "results")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true", help="Materialize and write configs only")
    parser.add_argument("--archive-only", action="store_true")
    parser.add_argument("--skip-sim", action="store_true")
    parser.add_argument(
        "--loads",
        default=None,
        help=f"Comma-separated loads to rematerialize/simulate/score "
        f"(default: all {list(LOADS)}). Example: --loads 20,40",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip simulate/archive when results/.../metric already exists",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=0,
        help="Parallel cell simulations (0 = min(cpu-1, 6))",
    )
    args = parser.parse_args(argv)
    baseline = args.baseline.resolve()
    cells = args.cells.resolve()
    results = args.results.resolve()
    loads = parse_loads(args.loads)
    workers = auto_workers(args.workers)

    if not tape_path(_HERE, loads[0], 0).is_file():
        if args.archive_only:
            raise SystemExit(
                f"missing tapes under {_HERE / 'tapes'}; "
                "refuse to regenerate under --archive-only "
                "(would rescore archived metrics against a new tape)"
            )
        write_all_tapes(baseline, _HERE, loads=loads)

    simulate = not args.archive_only and not args.skip_sim and not args.dry_run
    rematerialize = args.dry_run or simulate
    jobs: list[tuple[str, Path, Path, int, str]] = []
    if rematerialize:
        for n in loads:
            for rep in range(REPS):
                if args.skip_existing and all(
                    result_metric(results, n, rep, policy).is_dir() for policy in POLICIES
                ):
                    print(f"Skip existing n={n} r{rep}", flush=True)
                    continue
                events = load_tape(tape_path(_HERE, n, rep))
                print(f"Materialize n={n} rep={rep} ({len(events)} extras)", flush=True)
                built = rematerialize_pair(baseline, cells, events, n, rep)
                cheap_events = (built["cheapest_detour"] / "new_client_events.csv").read_bytes()
                next_events = (built["next_stop"] / "new_client_events.csv").read_bytes()
                if cheap_events != next_events:
                    raise SystemExit(f"tape mismatch n={n} r{rep}")
                if args.dry_run:
                    continue
                for policy, cell in built.items():
                    dest = result_metric(results, n, rep, policy)
                    if args.skip_existing and dest.is_dir():
                        print(f"Skip existing n={n} r{rep} {policy}", flush=True)
                        continue
                    jobs.append(
                        (
                            args.python,
                            cell,
                            dest,
                            args.seed,
                            f"n={n} r{rep} {policy}",
                        )
                    )
        if simulate:
            run_jobs_parallel(jobs, workers)
    elif args.skip_sim:
        for n in loads:
            for rep in range(REPS):
                for policy in POLICIES:
                    cell = cell_dir(cells, n, rep, policy)
                    dest = result_metric(results, n, rep, policy)
                    if args.skip_existing and dest.is_dir():
                        continue
                    if (cell / "metric" / "metric_client_served.csv").is_file():
                        archive_metric(cell, dest)

    if args.dry_run:
        return 0
    new_rows = collect_panel(results, loads=loads)
    if args.loads is not None and (_HERE / "panel.csv").is_file():
        keep_n = set(loads)
        keep = [
            row
            for row in require_panel(_HERE / "panel.csv")
            if int(row["n"]) not in keep_n
        ]
        rows = keep + new_rows
        rows.sort(key=lambda row: (int(row["n"]), int(row["rep"]), str(row["policy"])))
    else:
        rows = new_rows
    write_panel(rows, _HERE / "panel.csv")
    means = summarize(rows)
    write_panel(means, _HERE / "panel_means.csv")
    deltas = paired_deltas(rows, include_mean=True)
    write_panel(deltas, _HERE / "panel_deltas.csv")
    print(f"Wrote {len(rows)} cell rows → {_HERE / 'panel.csv'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
