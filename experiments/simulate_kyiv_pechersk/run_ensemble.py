#!/usr/bin/env python3
"""Materialize, simulate, and score cheapest-detour vs next-stop on shared tapes."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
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
    summarize,
    write_panel,
)
from experiments.simulate_kyiv_pechersk.build_tapes import (
    LOADS,
    REPS,
    load_tape,
    tape_path,
    write_all_tapes,
)
from experiments.simulate_kyiv_pechersk.materialize import materialize_extras

POLICIES = {
    "cheapest_detour": "DefaultDynamicAlgorithm",
    "next_stop": "NextStopDynamicAlgorithm",
}

_CONFIG = '''"""Ensemble cell {policy} (generated)."""

from __future__ import annotations

from swmdcvrptw.algorithms import {algo}
from swmdcvrptw.mtdvrptw import NetConfig
from swmdcvrptw.simulation_paths import SimulationPaths

CLIENT_CAP_FULL = 990
CLIENT_CAP_OVERFLOW = 1_100
HORIZON_SECONDS = 7 * 86400
SENSOR_PERIOD = 86_400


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


def expected_cell_count() -> int:
    return len(LOADS) * REPS * len(POLICIES)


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


def collect_panel(results: Path) -> list[dict]:
    rows: list[dict] = []
    missing: list[str] = []
    planned = planned_week_metres()
    leave_ats = load_planned_leave_ats()
    for n in LOADS:
        for rep in range(REPS):
            tape = load_tape(tape_path(_HERE, n, rep))
            for policy in POLICIES:
                metric = results / f"n_{n}" / f"r{rep}" / policy / "metric"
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
            f"missing {len(missing)} result cell(s) (need {expected_cell_count()}): "
            + ", ".join(missing)
        )
    return rows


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
    args = parser.parse_args(argv)
    baseline = args.baseline.resolve()
    cells = args.cells.resolve()
    results = args.results.resolve()

    if not tape_path(_HERE, LOADS[0], 0).is_file():
        if args.archive_only:
            raise SystemExit(
                f"missing tapes under {_HERE / 'tapes'}; "
                "refuse to regenerate under --archive-only "
                "(would rescore archived metrics against a new tape)"
            )
        write_all_tapes(baseline, _HERE)

    simulate = not args.archive_only and not args.skip_sim and not args.dry_run
    rematerialize = args.dry_run or simulate
    if rematerialize:
        for n in LOADS:
            for rep in range(REPS):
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
                    print(f"Simulate n={n} r{rep} {policy}", flush=True)
                    _run(
                        [
                            args.python,
                            "run_sim_ocel.py",
                            "--root",
                            str(cell),
                            "--seed",
                            str(args.seed),
                        ]
                    )
                    _run([args.python, "-m", "metric.ocel_project", "--root", str(cell)])
                    dest = results / f"n_{n}" / f"r{rep}" / policy / "metric"
                    archive_metric(cell, dest)
    elif args.skip_sim:
        for n in LOADS:
            for rep in range(REPS):
                for policy in POLICIES:
                    cell = cell_dir(cells, n, rep, policy)
                    dest = results / f"n_{n}" / f"r{rep}" / policy / "metric"
                    if (cell / "metric" / "metric_client_served.csv").is_file():
                        archive_metric(cell, dest)

    if args.dry_run:
        return 0
    rows = collect_panel(results)
    write_panel(rows, _HERE / "panel.csv")
    means = summarize(rows)
    write_panel(means, _HERE / "panel_means.csv")
    deltas = paired_deltas(rows, include_mean=True)
    write_panel(deltas, _HERE / "panel_deltas.csv")
    print(f"Wrote {len(rows)} cell rows → {_HERE / 'panel.csv'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
